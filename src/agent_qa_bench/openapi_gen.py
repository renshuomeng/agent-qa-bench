"""Generate black-box status checks. The consuming suite owns api_request."""
from copy import deepcopy
import json
from pathlib import Path
from pprint import pformat

from jsonschema import Draft202012Validator
import yaml


def load_spec(path):
    source = Path(path)
    raw = source.read_text(encoding="utf-8")
    doc = json.loads(raw) if source.suffix == ".json" else yaml.safe_load(raw)
    if not str(doc.get("openapi")).startswith("3.") or not doc.get("paths"):
        raise ValueError("Expected an OpenAPI 3.x document with paths")

    def resolve(node, seen=()):
        if isinstance(node, list):
            return [resolve(item, seen) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            ref = node["$ref"]
            if not ref.startswith("#/") or ref in seen:
                raise ValueError(f"Unsupported external or recursive reference {ref}")
            target = doc
            for key in ref[2:].split("/"):
                target = target[key.replace("~1", "/").replace("~0", "~")]
            return resolve({**target, **{k: v for k, v in node.items() if k != "$ref"}}, seen + (ref,))
        return {k: resolve(v, seen) for k, v in node.items()}

    return resolve(doc)


def example(schema):
    for key in ("example", "default", "const"):
        if key in schema:
            return schema[key]
    if "enum" in schema:
        return schema["enum"][0]
    match schema.get("type", "object"):
        case "object":
            return {k: example(v) for k, v in schema.get("properties", {}).items()
                    if not v.get("readOnly")}
        case "array":
            return [example(schema["items"]) for _ in range(schema.get("minItems", 0))]
        case "integer" | "number":
            return max(schema.get("minimum", float("-inf")), min(1, schema.get("maximum", 1)))
        case "boolean":
            return True
        case "string":
            return "x" * schema.get("minLength", min(3, schema.get("maxLength", 3)))
        case _:
            raise ValueError("Supply a schema example for this type")


def boundaries(schema):
    kind = schema.get("type")
    if kind is None:
        return
    yield "wrong-type", [] if kind != "array" else {}
    if kind in ("integer", "number"):
        for key, delta in (("minimum", -1), ("maximum", 1)):
            if key in schema:
                yield key, schema[key]
                yield "outside-" + key, schema[key] + delta
    if kind == "string":
        for key, delta in (("minLength", -1), ("maxLength", 1)):
            if key in schema:
                n = schema[key]
                yield key, "x" * n
                if n + delta >= 0:
                    yield "outside-" + key, "x" * (n + delta)


def operation_cases(doc, path, method, item, op):
    responses = {int(k) for k in op["responses"] if str(k).isdigit()}
    ok = sorted(s for s in responses if 200 <= s < 300)
    if not ok:
        raise ValueError(f"{method} {path} needs an explicit success status")
    invalid = sorted(responses & {400, 422}) or [400, 422]
    params = {loc: {} for loc in ("path", "query", "header", "cookie")}
    fields = {}
    for p in item.get("parameters", []) + op.get("parameters", []):
        loc, name = p["in"], p["name"]
        params[loc][name] = example(p["schema"])
        fields[loc, name] = p["schema"], p.get("required", loc == "path")
    request = op.get("requestBody")
    body = None
    if request:
        schema = request["content"]["application/json"]["schema"]
        body = example(schema)
        Draft202012Validator(schema).validate(body)
        for name, field in schema.get("properties", {}).items():
            if name in body:
                fields["body", name] = field, name in schema.get("required", [])

    base = dict(method=method.upper(), path=path, params=params, body=body, auth="valid")
    prefix = f"{method.upper()} {path}"

    def case(label, expected, **changes):
        return (f"{prefix} {label}", {**base, **changes}, expected)

    yield case("happy", ok)
    if request and request.get("required"):
        yield case("missing-body", invalid, body=None)
    for (loc, name), (field, required) in fields.items():
        validator = Draft202012Validator(field)
        original = body if loc == "body" else params[loc]
        validator.validate(original[name])
        variants = list(boundaries(field))
        if required and loc != "path":
            variants.append(("missing", None))
        for label, value in variants:
            data = deepcopy(base)
            container = data["body"] if loc == "body" else data["params"][loc]
            if label == "missing":
                del container[name]
            else:
                container[name] = value
            valid = label != "missing" and validator.is_valid(value)
            yield case(f"{loc}.{name}-{label}", ok if valid else invalid, **data)

    security = op.get("security", doc.get("security"))
    if security != [] and {} not in (security or []):
        statuses = responses & {401, 403}
        if statuses or security:
            yield case("unauthorized", [401] if 401 in statuses else sorted(statuses) or [401, 403],
                       auth="missing")
        if 403 in statuses:
            yield case("forbidden", [403], auth="restricted")


def generate(spec, output):
    doc = load_spec(spec)
    cases = [case for path, item in doc["paths"].items()
             for method, op in item.items()
             if method in ("get", "post", "put", "patch", "delete", "options", "head", "trace")
             for case in operation_cases(doc, path, method, item, op)]
    if not cases:
        raise ValueError("No operations found")
    target = Path(output)
    target.parent.mkdir(exist_ok=True, parents=True)
    target.write_text(
        "import pytest\n\nCASES = " + pformat(cases, width=96) + "\n\n"
        '@pytest.mark.parametrize("label,request_data,expected", CASES, ids=[c[0] for c in CASES])\n'
        "def test_contract(api_request, label, request_data, expected):\n"
        "    assert api_request(**request_data) in expected, label\n", encoding="utf-8")
    return len(cases)
