"""Execute repeated regression probes and score the unrounded observations."""
from collections import defaultdict
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path

from .chaos_proxy import ChaosProxy, ResilientClient, VirtualClock
from .compliance import validate


@dataclass(frozen=True)
class Observation:
    name: str
    passed: bool
    latency_ms: int | None = None
    caught: bool | None = None
    detail: str = ""


@dataclass(frozen=True)
class Thresholds:
    min_pass: float = 1.0
    max_flake: float = 0.0
    max_p95_ms: int = 1200
    min_catch: float = 1.0

    def __post_init__(self):
        if self.max_p95_ms < 0 or not all(0 <= n <= 1 for n in
                                         (self.min_pass, self.max_flake, self.min_catch)):
            raise ValueError("Rates must be in [0,1] and latency nonnegative")


def matrix(seed, attempts):
    for fault in ("ok", "429", "502", "504", "timeout", "jitter", "malformed", "truncated", "partial"):
        proxy = ChaosProxy([fault], seed=seed)
        client = ResilientClient(proxy, attempts=attempts, clock=VirtualClock())
        result = client.call("probe")
        expected = 1 if fault in ("ok", "jitter") else 2
        passed = result.data == {"answer": "probe"} and result.attempts == expected
        if fault == "429":
            passed &= result.latency_ms >= 1020
        yield Observation(fault, passed, result.latency_ms,
                          detail=f"{result.outcome} in {result.attempts} attempt(s)")

    clock = VirtualClock()
    proxy = ChaosProxy(["502", "504"])
    client = ResilientClient(proxy, attempts=1, clock=clock)
    trace = [client.call("").outcome for _ in range(3)]
    clock.wait(5000)
    trace.append(client.call("").outcome)
    yield Observation("breaker", trace == ["502", "504", "open", "ok"], detail=" / ".join(trace))

    schema = {"type": "object", "required": ["answer", "citations"],
              "properties": {"answer": {"type": "string"}, "citations": {"type": "array"}}}
    for reason, answer in (("clean", "blue"), ("pii", "qa@example.org"), ("policy", "internal only"),
                           ("grounding", "red"), ("schema", 42), ("latency", "blue"), ("tokens", "blue")):
        issues = validate({"answer": answer, "citations": ["sky"]}, schema=schema,
                          sources={"sky": "blue qa@example.org internal only"},
                          latency_ms=1600 if reason == "latency" else 20,
                          tokens=300 if reason == "tokens" else 10)
        caught = reason in issues if reason != "clean" else None
        yield Observation("guard/" + reason, not issues if caught is None else caught,
                          caught=caught, detail=", ".join(issues) or "accepted")


def evaluate(rows, limits):
    rows = list(rows)
    grouped = defaultdict(list)
    for r in rows:
        grouped[r.name].append(r.passed)
    times = sorted(r.latency_ms for r in rows if r.latency_ms is not None)
    catches = [r.caught for r in rows if r.caught is not None]
    if not times or not catches or min(map(len, grouped.values())) < 2:
        raise ValueError("Need repeated scenarios, latency samples and negative guard probes")
    metrics = {
        "pass_rate": sum(r.passed for r in rows) / len(rows),
        "flake_rate": sum(len(set(v)) > 1 for v in grouped.values()) / len(grouped),
        "p95_ms": times[math.ceil(.95 * len(times)) - 1],
        "catch_rate": sum(catches) / len(catches),
    }
    failed = [name for name, bad in (
        ("pass_rate", metrics["pass_rate"] < limits.min_pass),
        ("flake_rate", metrics["flake_rate"] > limits.max_flake),
        ("p95_ms", metrics["p95_ms"] > limits.max_p95_ms),
        ("catch_rate", metrics["catch_rate"] < limits.min_catch),
    ) if bad]
    return dict(status="FAIL" if failed else "PASS", metrics=metrics, failed=failed,
                thresholds=asdict(limits), observations=[asdict(r) for r in rows])


def write_report(report, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "gate.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    m, t = report["metrics"], report["thresholds"]
    lines = [f"## Quality gate — {report['status']}", "",
             f"{len(report['observations'])} observations", "",
             "| Metric | Actual | Threshold |", "| --- | ---: | ---: |",
             f"| Pass rate | {m['pass_rate']:.2%} | >= {t['min_pass']:.2%} |",
             f"| Flake rate | {m['flake_rate']:.2%} | <= {t['max_flake']:.2%} |",
             f"| P95 latency | {m['p95_ms']} ms | <= {t['max_p95_ms']} ms |",
             f"| Guardrail catch rate | {m['catch_rate']:.2%} | >= {t['min_catch']:.2%} |"]
    if report["failed"]:
        lines.extend(["", "Failed metrics — " + ", ".join(report["failed"])])
    for row in report["observations"]:
        if not row["passed"]:
            lines.append(f"- {row['name']} — {row['detail']}")
    markdown = "\n".join(lines) + "\n"
    (directory / "gate.md").write_text(markdown, encoding="utf-8", newline="\n")
    return markdown
