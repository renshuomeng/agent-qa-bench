import json
import subprocess
import sys

import pytest

from agent_qa_bench.quality_gate import Observation, Thresholds, evaluate


def test_nearest_rank_and_inclusive_limits():
    rows = [Observation("a", i != 20, i, i > 1) for i in range(1, 21)]
    rows.extend([Observation("b", True)] * 2)
    report = evaluate(rows, Thresholds(21 / 22, .5, 19, .95))
    assert report["status"] == "PASS"
    assert report["metrics"] == dict(pass_rate=21/22, flake_rate=.5, p95_ms=19, catch_rate=.95)
    assert evaluate(rows, Thresholds(max_p95_ms=18))["failed"] == list(report["metrics"])


def test_missing_evidence_fails_closed():
    for rows in ([], [Observation("a", True, 1, True)], [Observation("x", True, 1)] * 2):
        with pytest.raises(ValueError):
            evaluate(rows, Thresholds())


def cli(*args):
    return subprocess.run([sys.executable, "-m", "agent_qa_bench", *args],
                          capture_output=True, encoding="utf-8")


@pytest.mark.parametrize("options,failed", [
    ([], []), (["--max-p95-ms", "1019"], ["p95_ms"]), (["--attempts", "1"], ["pass_rate"])
])
def test_reports_and_exit_status(tmp_path, options, failed):
    result = cli("gate", "--out", str(tmp_path), *options)
    assert result.returncode == int(bool(failed)), result.stderr
    report = json.loads((tmp_path / "gate.json").read_text())
    assert report["failed"] == failed
    assert len(report["observations"]) == 51
    assert result.stdout == (tmp_path / "gate.md").read_text(encoding="utf-8")
    assert report["status"] in result.stdout


def test_cli_replay_and_invalid_threshold():
    assert cli("gate", "--min-pass", "nan").returncode == 2
    result = cli("run-chaos", "--faults", "504", "partial", "--attempts", "2")
    assert result.returncode == 1
    assert json.loads(result.stdout)["outcome"] == "partial"
