from pathlib import Path
import runpy
import shutil
import subprocess
import sys

import pytest
from agent_qa_bench.openapi_gen import generate, load_spec

SPEC = Path("examples/sample_openapi.json")


def test_generated_suite_detects_broken_service(tmp_path):
    target = tmp_path / "test_contract.py"
    shutil.copy("examples/conftest.py", tmp_path)
    assert generate(SPEC, target) == 17
    command = [sys.executable, "-m", "pytest", "-q", str(target)]
    subprocess.run(command, check=True)
    fixture = tmp_path / "conftest.py"
    fixture.write_text(fixture.read_text().replace("401 if", "200 if"))
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 1
    assert "unauthorized" in result.stdout


def test_yaml_path_override_and_public_operation(tmp_path):
    spec = tmp_path / "api.yaml"
    spec.write_text("""
openapi: 3.0.3
security: [{key: []}]
paths:
  /items/{id}:
    parameters: [{in: path, name: id, required: true, schema: {type: integer}}]
    get:
      security: []
      parameters: [{in: path, name: id, required: true, schema: {type: integer, minimum: 4}}]
      responses: {200: {description: ok}}
""")
    target = tmp_path / "cases.py"
    assert generate(spec, target) == 4
    cases = runpy.run_path(str(target))["CASES"]
    assert cases[0][1]["params"]["path"]["id"] == 4
    assert cases[-1][-1] == [400, 422]


def test_reference_resolution():
    schema = load_spec(SPEC)["paths"]["/answers"]["post"]["requestBody"]
    assert schema["content"]["application/json"]["schema"]["required"] == ["prompt"]


@pytest.mark.parametrize("raw", ["openapi: 2.0", "openapi: 3.0.0\npaths: {x: {$ref: 'https://example.org'}}"])
def test_invalid_spec(tmp_path, raw):
    spec = tmp_path / "bad.yml"
    spec.write_text(raw)
    with pytest.raises(ValueError):
        load_spec(spec)
