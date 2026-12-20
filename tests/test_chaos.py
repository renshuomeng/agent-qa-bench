import json
from io import BytesIO

import pytest

from agent_qa_bench import providers
from agent_qa_bench.chaos_proxy import ChaosProxy, ResilientClient, Response, VirtualClock


@pytest.mark.parametrize("fault,reason", [
    ("502", "502"), ("504", "504"), ("timeout", "timeout"),
    ("partial", "partial"), ("malformed", "invalid-json"), ("truncated", "invalid-json"),
])
def test_fault_detection_and_recovery(fault, reason):
    proxy = ChaosProxy([fault] * 3)
    client = ResilientClient(proxy, attempts=2, clock=VirtualClock())
    failed = client.call("x")
    assert (failed.outcome, failed.attempts, failed.latency_ms) == (reason, 2, 100)
    recovered = client.call("x")
    assert recovered.data == {"answer": "x"}
    assert recovered.latency_ms == 120


def test_retry_after_and_exponential_backoff():
    proxy = ChaosProxy(["429", "502"], retry_after=2)
    result = ResilientClient(proxy, clock=VirtualClock()).call("test")
    assert (result.attempts, result.latency_ms) == (3, 2220)


def test_circuit_opens_rejects_then_probes():
    proxy = ChaosProxy(["502"] * 3)
    clock = VirtualClock()
    client = ResilientClient(proxy, attempts=1, clock=clock)
    assert [client.call("").outcome for _ in range(3)] == ["502", "502", "open"]
    assert proxy.calls == 2
    clock.wait(5000)
    assert client.call("").outcome == "502"
    assert client.call("").outcome == "open"
    clock.wait(5000)
    assert client.call("").outcome == "ok"
    assert client.failures == 0


def test_jitter_repeatable():
    def trace(seed):
        proxy = ChaosProxy(["jitter"] * 4, seed=seed, jitter_ms=80)
        return [proxy("").latency_ms for _ in range(4)]
    assert trace(1) == trace(1) != trace(2)
    assert all(20 <= ms <= 100 for ms in trace(1))


def test_no_retry_on_auth_error():
    proxy = ChaosProxy(provider=lambda _: Response(401))
    assert ResilientClient(proxy).call("").outcome == "401"
    assert proxy.calls == 1


@pytest.mark.parametrize("provider", ["openai", "gemini"])
def test_http_request_format(monkeypatch, provider):
    def fake(req, timeout):
        assert req.get_method() == "POST" and timeout == 15
        data = json.loads(req.data)
        headers = {k.lower(): v for k, v in req.header_items()}
        if provider == "openai":
            assert headers["authorization"] == "Bearer secret"
            assert data == {"model": "demo", "messages": [{"role": "user", "content": "hello"}]}
            assert req.full_url.endswith("/chat/completions")
        else:
            assert headers["x-goog-api-key"] == "secret"
            assert data["contents"][0]["parts"] == [{"text": "hello"}]
            assert req.full_url.endswith("/demo:generateContent")
        stream = BytesIO(b'{"ok": true}')
        stream.status, stream.headers = 200, {}
        return stream

    monkeypatch.setattr(providers, "urlopen", fake)
    transport = getattr(providers, provider)("secret", "demo")
    assert ResilientClient(transport).call("hello").data == {"ok": True}
