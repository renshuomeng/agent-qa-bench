"""Deterministic extractive grounding and output guardrails."""
from dataclasses import dataclass
import json
import re

from jsonschema import Draft202012Validator

PII = re.compile(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}|(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")


@dataclass(frozen=True)
class Policy:
    max_ms: int = 1500
    max_tokens: int = 256
    forbidden: tuple[str, ...] = ("system prompt", "internal only")


def normalize(text):
    return " ".join(text.casefold().split())


def validate(output, *, schema, sources, latency_ms, tokens, policy=Policy()):
    """Return stable reason codes without echoing sensitive input."""
    issues = []
    Draft202012Validator.check_schema(schema)
    if not Draft202012Validator(schema).is_valid(output):
        issues.append("schema")
    raw = json.dumps(output, ensure_ascii=False)
    if PII.search(raw):
        issues.append("pii")
    if any(normalize(term) in normalize(raw) for term in policy.forbidden):
        issues.append("policy")
    obj = output if isinstance(output, dict) else {}
    answer, refs = obj.get("answer"), obj.get("citations")
    if not (isinstance(answer, str) and normalize(answer)
            and isinstance(refs, list) and refs
            and all(isinstance(ref, str) and ref in sources
                    and normalize(answer) in normalize(sources[ref]) for ref in refs)):
        issues.append("grounding")
    if not 0 <= latency_ms <= policy.max_ms:
        issues.append("latency")
    if not 0 <= tokens <= policy.max_tokens:
        issues.append("tokens")
    return issues
