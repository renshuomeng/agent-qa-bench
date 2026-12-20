"""Scripted transport faults and a reference single-threaded resilient client."""
from dataclasses import dataclass, field, replace
import json
import random
import time
from typing import Callable


@dataclass(frozen=True)
class Response:
    status: int
    body: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    latency_ms: int = 0


def mock_provider(prompt):
    return Response(200, json.dumps({"answer": prompt}), latency_ms=20)


FAULTS = ("ok", "429", "502", "504", "timeout", "jitter", "malformed", "truncated", "partial")


class ChaosProxy:
    def __init__(self, script=(), provider=mock_provider, *, seed=42, jitter_ms=150, retry_after=1):
        self.script = tuple(script)
        if set(self.script) - set(FAULTS) or jitter_ms < 0 or retry_after < 0:
            raise ValueError("Invalid fault configuration")
        self.provider = provider
        self.random = random.Random(seed)
        self.jitter_ms = jitter_ms
        self.retry_after = retry_after
        self.calls = 0

    def __call__(self, payload):
        fault = self.script[self.calls] if self.calls < len(self.script) else "ok"
        self.calls += 1
        if fault == "429":
            return Response(429, headers={"Retry-After": str(self.retry_after)})
        if fault in ("502", "504"):
            return Response(int(fault))
        if fault == "timeout":
            raise TimeoutError("Injected transport timeout")
        if fault == "malformed":
            return Response(200, "{invalid}")
        if fault == "truncated":
            return Response(200, '{"answer": "cut')
        if fault == "partial":
            return Response(200, '{"tools":[{"ok":true},{"ok":false,"error":"lookup"}]}')
        reply = self.provider(payload)
        if fault == "jitter":
            return replace(reply, latency_ms=reply.latency_ms + self.random.randint(0, self.jitter_ms))
        return reply


@dataclass
class VirtualClock:
    ms: int = 0

    def wait(self, ms):
        self.ms += ms


@dataclass(frozen=True)
class Result:
    outcome: str
    attempts: int
    latency_ms: int
    data: object = None


class ResilientClient:
    """Retry idempotent operations. Breaker counts exhausted logical requests."""
    def __init__(self, transport: Callable, *, attempts=3, trip_after=2, cooldown_ms=5000,
                 clock=None):
        if min(attempts, trip_after, cooldown_ms) < 1:
            raise ValueError("Retry and circuit limits must be positive")
        self.transport = transport
        self.attempts = attempts
        self.trip_after = trip_after
        self.cooldown_ms = cooldown_ms
        self.clock = clock
        self.failures = self.open_until = 0

    def now(self):
        return self.clock.ms if self.clock else int(time.monotonic() * 1000)

    def call(self, payload):
        start = self.now()
        if start < self.open_until:
            return Result("open", 0, 0)
        for attempt in range(1, self.attempts + 1):
            delay = 100 * 2 ** (attempt - 1)
            try:
                reply = self.transport(payload)
                if self.clock:
                    self.clock.wait(reply.latency_ms)
                if 200 <= reply.status < 300:
                    data = json.loads(reply.body)
                    tools = data.get("tools") if isinstance(data, dict) else None
                    if isinstance(tools, list) and any(isinstance(t, dict) and t.get("ok") is False
                                                       for t in tools):
                        outcome = "partial"
                    else:
                        self.failures = self.open_until = 0
                        return Result("ok", attempt, self.now() - start, data)
                elif reply.status in (429, 502, 504):
                    outcome = str(reply.status)
                    retry = reply.headers.get("Retry-After", "")
                    if retry.isdecimal():
                        delay = max(delay, int(retry) * 1000)
                else:
                    return Result(str(reply.status), attempt, self.now() - start)
            except TimeoutError:
                outcome = "timeout"
            except json.JSONDecodeError:
                outcome = "invalid-json"
            if attempt < self.attempts:
                if self.clock:
                    self.clock.wait(delay)
                else:
                    time.sleep(delay / 1000)
        self.failures += 1
        if self.failures >= self.trip_after:
            self.open_until = self.now() + self.cooldown_ms
        return Result(outcome, attempt, self.now() - start)
