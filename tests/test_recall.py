import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import recall_check as recall  # noqa: E402

EXAMPLE = ROOT / "examples" / "recall"
QUESTIONS = recall.load_questions(EXAMPLE / "questions.json")


@pytest.fixture
def mcp(tmp_path, monkeypatch):
    cfg = tmp_path / "recall config.json"
    cfg.write_text(json.dumps({"brain_dir": str(EXAMPLE / "brain"), "owner_name": "Avery Stone",
                               "timezone": "America/Chicago", "state_dir": str(tmp_path / "state")}), encoding="utf-8")
    monkeypatch.setenv("MANIFOLD_CONFIG", str(cfg))
    spec = importlib.util.spec_from_file_location("brain_mcp_recall_test", str(ROOT / "bin" / "brain-mcp.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_example_is_twenty_pairs_ten_of_each_kind_on_real_pages():
    assert len(QUESTIONS) == 20 and len({q["id"] for q in QUESTIONS}) == 20
    assert [q["kind"] for q in QUESTIONS].count("keyword") == 10 == [q["kind"] for q in QUESTIONS].count("paraphrase")
    for q in QUESTIONS:
        assert (EXAMPLE / "brain" / q["page"]).is_file(), q["page"]
    assert len(list((EXAMPLE / "brain").rglob("*.md"))) == 10


@pytest.mark.parametrize("q", [q for q in QUESTIONS if q["kind"] == "paraphrase"], ids=lambda q: q["id"])
def test_a_paraphrase_shares_no_keyword_with_its_page(mcp, q):
    assert q["page"] not in [r["id"] for r in mcp.do_search(q["question"], limit=50)]


def test_keyword_search_finds_every_keyword_question_and_no_paraphrase(mcp):
    hits = recall.keyword_hits(mcp, QUESTIONS)
    got = recall.summarize(QUESTIONS, hits)
    assert got == {"keyword": [10, 10], "paraphrase": [0, 10], "all": [10, 20]}


def test_the_example_command_prints_recall_at_5():
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "recall_check.py"), "--example"], capture_output=True,
                       text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "keyword recall at 5: keyword 10/10, paraphrase 0/10, all 10/20" in r.stdout


def test_the_guided_walk_records_pass_fail_and_ask_calls():
    three = QUESTIONS[:3]
    answers = iter(["y", "1", "n", "2", "s"])
    said = []
    rows = recall.guided(three, {q["id"]: True for q in three}, ask=lambda prompt: next(answers), say=said.append)
    assert [(r["workiq_pass"], r["ask_calls"]) for r in rows] == [(True, 1), (False, 2), (None, 0)]
    assert any(three[0]["question"] in line for line in said) and any(three[0]["page"] in line for line in said)
    assert recall.guided_summary(rows) == "with Work IQ: passed 1 of 2 asked (1 skipped), 3 ask calls, 1.5 per question"


def test_an_answer_that_is_not_a_number_is_asked_again():
    answers = iter(["y", "two", "2"])
    rows = recall.guided(QUESTIONS[:1], {}, ask=lambda prompt: next(answers), say=lambda line: None)
    assert rows[0]["ask_calls"] == 2 and rows[0]["workiq_pass"] is True and rows[0]["keyword_hit"] is False


def test_the_guided_command_writes_its_record_to_the_state_folder(tmp_path, monkeypatch, mcp):
    monkeypatch.setattr("builtins.input", lambda prompt="": "s")
    code = recall.main(["--config", str(tmp_path / "recall config.json"), "--questions",
                        str(EXAMPLE / "questions.json"), "--guided"])
    assert code == 0
    (record,) = (tmp_path / "state" / "logs").glob("recall-*.json")
    data = json.loads(record.read_text(encoding="utf-8"))
    assert len(data["questions"]) == 20 and data["keyword"] == {"keyword": [10, 10], "paraphrase": [0, 10], "all": [10, 20]}
    assert data["with_workiq"] == "with Work IQ: passed 0 of 0 asked (20 skipped), 0 ask calls, 0.0 per question"


def test_a_question_file_with_a_missing_field_is_refused(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"questions": [{"id": "a", "question": "x"}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="needs id, kind, question and page"):
        recall.load_questions(bad)
