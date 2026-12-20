"""Source checkout entry point for python -m agent_qa_bench."""
from pathlib import Path

__path__ = [str(Path(__file__).resolve().parents[1] / "src" / __name__)]
