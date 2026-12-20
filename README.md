# agent-qa-bench

写服务端接口测试和 LLM 应用回归时整理出来的一套测试小工具，主要覆盖三个日常场景：

- **OpenAPI 自动生成 Pytest 用例**：读一份 OpenAPI JSON/YAML，批量生成正常路径、缺必填项、数值/长度边界和 401/403 鉴权测试用例，省得手写重复的接口表驱动脚本；
- **上游故障注入与重试验证**：在本地按序列注入 `429 (Retry-After)`、`502`、`504`、`timeout`、`jitter`、`malformed` / `truncated JSON`、`partial` 等异常，配合虚拟时钟测重试退避和熔断器逻辑，不用等真实接口抽风；
- **LLM 输出校验与 CI 质量门禁**：按 JSON Schema、隐私信息正则（手机号/邮箱/禁用词）、引用溯源和延迟/Token 阈值跑回归，产出 `gate.json` / `gate.md`，不达标直接返回退出码 `1` 拦住合并。

## 安装与跑起来

```bash
pip install -e ".[test]"

# 跑核心单测
pytest -v

# 用自带的 sample_openapi.json 生成 17 条接口边界测试并直接执行
python -m agent_qa_bench gen-tests examples/sample_openapi.json -o examples/test_generated.py
pytest -v examples/test_generated.py

# 跑一次故障注入（默认序列：429 -> 截断 JSON -> 正常返回）
python -m agent_qa_bench run-chaos

# 跑完整 CI 质量门禁并在 reports/ 下生成 gate.md 与 gate.json
python -m agent_qa_bench gate
```

想看门禁拦住回归的效果，可以把阈值收紧或关掉重试（以下两条都会返回非 0 退出码并写出失败报告）：

```bash
python -m agent_qa_bench gate --attempts 1 --out reports/no-retry
python -m agent_qa_bench gate --max-p95-ms 1019 --out reports/strict
```

## 质量门禁输出样例 (`reports/gate.md`)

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

几个常用阈值参数：
- `--min-pass`：总通过率下限
- `--max-flake`：多次重复运行下的抖动率上限（默认 `--repeat 3`）
- `--max-p95-ms`：含重试等待的 P95 延迟上限
- `--min-catch`：负向合规/越权用例的拦截率下限

## 在自己项目里复用

### 1. 接入 OpenAPI 生成的测试
参考 [examples/conftest.py](examples/conftest.py)，在测试目录里实现一个 `api_request(method, path, params, body, auth) -> int` fixture，把请求转发到你的 FastAPI `TestClient` 或测试环境即可。

### 2. 代码里直接用故障注入代理
```python
from agent_qa_bench.chaos_proxy import ChaosProxy, ResilientClient, VirtualClock

# 模拟前两次分别 504 和半截失败，第 3 次放行成功
client = ResilientClient(ChaosProxy(["504", "partial"]), clock=VirtualClock())
res = client.call("hello")
assert res.outcome == "ok" and res.attempts == 3
```

如果要接真实 HTTP / OpenAI / Gemini 接口，从 `agent_qa_bench.providers` 引入 `http_json`、`openai` 或 `gemini` 传给 `provider=` 即可。

## 代码结构

```text
src/agent_qa_bench/
├── openapi_gen.py    # OpenAPI 3.x 解析与 Pytest 用例生成
├── chaos_proxy.py    # 可编排故障注入、虚拟时钟、退避重试与熔断器
├── compliance.py     # JSON Schema / 敏感信息 / 引用核验 / 延迟与 Token 校验
├── quality_gate.py   # 多次重复回归汇总、门禁判定与报告生成
├── providers.py      # HTTP / OpenAI / Gemini 调用封装
└── cli.py            # CLI 入口
examples/             # 示例 OpenAPI 规范与本地 conftest
tests/                # 单元测试
```

## Docker

```bash
docker build -t agent-qa-bench .
docker run --rm -v "$(pwd)/reports:/bench/reports" agent-qa-bench
```

License: [MIT](LICENSE)
