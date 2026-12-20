import argparse
from dataclasses import asdict
import json
import sys

from .chaos_proxy import FAULTS, ChaosProxy, ResilientClient, VirtualClock
from .quality_gate import Thresholds, evaluate, matrix, write_report


def main(argv=None):
    parser = argparse.ArgumentParser(prog="agent-qa-bench")
    commands = parser.add_subparsers(dest="command", required=True)
    gen = commands.add_parser("gen-tests", help="Generate pytest cases for an api_request fixture")
    gen.add_argument("spec")
    gen.add_argument("-o", "--output", required=True)
    chaos = commands.add_parser("run-chaos", help="Replay faults against the offline provider")
    chaos.add_argument("--faults", nargs="+", choices=FAULTS, default=["429", "truncated"])
    chaos.add_argument("--retry-after", type=int, default=1, help="Seconds")
    chaos.add_argument("--jitter-ms", type=int, default=150)
    gate = commands.add_parser("gate", help="Score the offline regression matrix")
    gate.add_argument("--repeat", type=int, default=3)
    gate.add_argument("--out", default="reports")
    gate.add_argument("--min-pass", type=float, default=1)
    gate.add_argument("--max-flake", type=float, default=0)
    gate.add_argument("--max-p95-ms", type=int, default=1200)
    gate.add_argument("--min-catch", type=float, default=1)
    for sub in [gate, chaos]:
        sub.add_argument("--attempts", type=int, default=3)
        sub.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)
    try:
        if args.command == "gen-tests":
            from .openapi_gen import generate
            count = generate(args.spec, args.output)
            print(f"Generated {count} cases in {args.output}")
            return 0
        if args.command == "run-chaos":
            proxy = ChaosProxy(args.faults, seed=args.seed, retry_after=args.retry_after,
                               jitter_ms=args.jitter_ms)
            result = ResilientClient(proxy, attempts=args.attempts, clock=VirtualClock()).call("probe")
            print(json.dumps(asdict(result)))
            return int(result.outcome != "ok")
        if args.repeat < 2:
            parser.error("--repeat must be at least 2")
        limits = Thresholds(args.min_pass, args.max_flake, args.max_p95_ms, args.min_catch)
        rows = (r for i in range(args.repeat) for r in matrix(args.seed + i, args.attempts))
        report = evaluate(rows, limits)
        report["config"] = vars(args)
        summary = write_report(report, args.out)
        sys.stdout.buffer.write(summary.encode("utf-8"))
        return int(report["status"] == "FAIL")
    except (ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))
