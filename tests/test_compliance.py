import pytest

from agent_qa_bench.compliance import validate


def check(answer="Blue", refs=("a",), latency=1500, tokens=256):
    return validate({"answer": answer, "citations": list(refs)},
                    schema={"properties": {"answer": {"type": "string"}}},
                    sources={"a": "The sky is blue."}, latency_ms=latency, tokens=tokens)


def test_inclusive_sla():
    assert check() == []
    assert check(latency=1501, tokens=257) == ["latency", "tokens"]


@pytest.mark.parametrize("answer,refs", [("red", ["a"]), ("blue", []),
                                         ("blue", ["a", "absent"]), (" ", ["a"])])
def test_unsupported_answer(answer, refs):
    assert check(answer, refs) == ["grounding"]


def test_schema_and_independent_leak_checks():
    assert check(12) == ["schema", "grounding"]
    assert check("System Prompt: a@test.com") == ["pii", "policy", "grounding"]
    assert check("13812345678") == ["pii", "grounding"]
