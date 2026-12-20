# agent-qa-bench

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB)
[![MIT](https://img.shields.io/badge/license-MIT-238636)](LICENSE)
[![CI matrix](https://img.shields.io/badge/CI-3.11%20%7C%203.12%20%7C%203.13-24292f)](.github/workflows/ci.yml)

Generate API contracts, replay upstream failures, and block regressions in agent output quality. All demos run locally without credentials.

**中文简介** · 从 OpenAPI 自动生成接口边界用例，用可复现的故障序列验证重试与熔断。通过引用核验、隐私规则和延迟预算检测回归，输出可供 CI 使用的 JSON 与 Markdown 报告。

## Quickstart

From the repository root with Python 3.11+, install once in your virtual environment. Skip installation for the commands below if PyYAML, jsonschema and pytest are already available.

```sh
python -m pip install -e ".[test]"
pytest -v
python -m agent_qa_bench gen-tests examples/sample_openapi.json -o examples/test_generated.py
pytest -v examples/test_generated.py
python -m agent_qa_bench run-chaos
python -m agent_qa_bench gate
```

The sample generates **17 cases**. The default replay receives a 429, waits one virtual second, encounters truncated JSON, backs off 200 ms and gets a 20 ms response.

```json
{"outcome": "ok", "attempts": 3, "latency_ms": 1220, "data": {"answer": "probe"}}
```

```mermaid
flowchart LR
  A[OpenAPI JSON / YAML] --> B[Generated pytest cases]
  B --> C[Service fixture]
  C --> G{CI checks}
  D[Seeded faults] --> E[Retry and breaker probes]
  E --> F[Quality gate]
  H[Clean and adversarial outputs] --> F
  F --> I[JSON and Markdown]
  F --> G
  J[Unit tests] --> G
  G --> K[Pass or block merge]
```

## Reproduce a failure

```sh
python -m agent_qa_bench run-chaos --faults 502 timeout partial --attempts 3
python -m agent_qa_bench gate --attempts 1 --out reports/no-retry
python -m agent_qa_bench gate --max-p95-ms 1019 --out reports/strict
```

Each command above exits **1**. Gate runs write `gate.json` with individual observations and `gate.md` with the summary even on regression. Exit 0 means success. Invalid CLI arguments exit 2.

### Sample gate.md

```markdown
## Quality gate — PASS

51 observations

| Metric | Actual | Threshold |
| --- | ---: | ---: |
| Pass rate | 100.00% | >= 100.00% |
| Flake rate | 0.00% | <= 0.00% |
| P95 latency | 1020 ms | <= 1200 ms |
| Guardrail catch rate | 100.00% | >= 100.00% |
```

The gate runs 17 scenarios per repetition with successive seeds (`--repeat 3 --seed 42`). CI runs pytest separately. Threshold comparisons use unrounded values and include equality.

| Flag | Definition |
| --- | --- |
| `--min-pass` | Fraction of all observations meeting their expected outcome |
| `--max-flake` | Fraction of scenario names with both passes and failures across repeats |
| `--max-p95-ms` | Nearest-rank P95 across nine transport probes per repeat, including retries and virtual waits |
| `--min-catch` | Fraction of six negative guard probes per repeat flagged for the intended reason |

The clean output catches false positives via pass rate. Simulated latency measures retry policy cost. Measure production latency separately.

## Adapt the toolkit

**Contracts.** See [the sample fixture](examples/conftest.py). Implement `api_request(method, path, params, body, auth) -> int` in your own conftest.py. Render path variables, serialize query/header/cookie parameters, and map valid, missing and restricted identities to test credentials. Return the actual status. Only target isolated test data, especially for write operations.

The generator handles local nonrecursive references, explicit 2xx codes, JSON bodies, required fields, top-level scalar types, inclusive numeric bounds and string lengths. Invalid input expects documented 400/422 codes or either by default. Provide schema examples for patterns and complex values. Composition, recursive schemas, multipart bodies and wire serialization edge cases are outside the generator's scope.

**Faults.** Script one event per attempt from `ok 429 502 504 timeout jitter malformed truncated partial`. After exhaustion calls pass through. Tune `--retry-after` (integer seconds) and `--jitter-ms` (seeded upper bound). Use the virtual clock to account for injected jitter. With no virtual clock the client uses wall time and sleeps for retries. The single-threaded breaker opens after consecutive exhausted calls and admits a probe after cooldown.

```python
from agent_qa_bench.chaos_proxy import ChaosProxy, ResilientClient, VirtualClock

client = ResilientClient(ChaosProxy(["504", "partial"]), clock=VirtualClock())
assert client.call("hello").attempts == 3
```

**Live opt-in.** Pass `provider=http_json(url, headers)` for JSON POST, or `provider=openai(api_key, model)` / `provider=gemini(api_key, model)` from [providers](src/agent_qa_bench/providers.py) for text prompts. Supply credentials from the environment. These return native JSON envelopes in `Result.data`. Extract the answer and citations before validation. Use retries only for replay-safe calls. Repeating partial tool execution can duplicate side effects or charges.

**Guardrails.** [validate](src/agent_qa_bench/compliance.py) accepts a parsed output, Draft 2020-12 schema, source ID to text mapping, milliseconds, token count and optional Policy. It returns reason codes. Grounding requires the complete normalized answer to appear in every cited chunk. This extractive check can reject paraphrases and cannot verify factual truth. Email and mainland Chinese mobile patterns plus configurable forbidden phrases provide limited leakage checks.

## Docker

```sh
docker build -t agent-qa-bench .
docker run --rm agent-qa-bench
docker run --rm agent-qa-bench run-chaos --faults 429 jitter
```

The image runs as UID 10001. Mount a writable directory at `/bench/reports` to retain output.

[MIT License](LICENSE)
