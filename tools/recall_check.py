#!/usr/bin/env python3
"""recall-check: how often does search find the page that answers a question?

A question set is a JSON file:
  {"questions": [{"id": "q01", "kind": "keyword" or "paraphrase", "question": "...", "page": "<page id>"}]}
A keyword question uses words from its page. A paraphrase asks the same thing in words the page does not use.

  python tools/recall_check.py --example
      keyword recall at 5 on the bundled example (examples/recall): 10 invented pages, 20 questions
  python tools/recall_check.py --config <config> --questions <questions.json>
      keyword recall at 5 on your own library, with your own questions
  python tools/recall_check.py --config <config> --questions <questions.json> --guided
      the same, then it walks you through asking each question in Claude Code with Work IQ connected, and
      records whether the answer led to the page and how many Work IQ ask calls it took

It measures and decides nothing. Recall at 5 means the page was among the first five results. The guided record
is written to <state_dir>/logs/recall-<time>.json. This tool never calls Work IQ; you do, in Claude Code.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BIN = REPO / "bin"
EXAMPLE = REPO / "examples" / "recall"
KINDS = ("keyword", "paraphrase")


def load_questions(path) -> list:
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    questions = data.get("questions") if isinstance(data, dict) else None
    if not isinstance(questions, list) or not questions:
        raise ValueError("%s holds no questions list" % path)
    for q in questions:
        if not isinstance(q, dict) or not all(str(q.get(k) or "").strip() for k in ("id", "kind", "question", "page")):
            raise ValueError("every question needs id, kind, question and page: %r" % (q,))
        if q["kind"] not in KINDS:
            raise ValueError("question %s: kind must be keyword or paraphrase, got %r" % (q["id"], q["kind"]))
    return questions


def load_mcp():
    """The MCP server's own module, so the check searches exactly as Claude Code's search tool does."""
    spec = importlib.util.spec_from_file_location("brain_mcp_recall", str(BIN / "brain-mcp.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def keyword_hits(mcp, questions, k: int = 5) -> dict:
    """{question id: True when its page is among the first k results of a keyword search for the question}."""
    return {q["id"]: q["page"] in [r["id"] for r in mcp.do_search(q["question"], limit=k)] for q in questions}


def summarize(questions, hits) -> dict:
    out = {kind: [0, 0] for kind in KINDS}
    for q in questions:
        out[q["kind"]][1] += 1
        out[q["kind"]][0] += 1 if hits.get(q["id"]) else 0
    out["all"] = [sum(v[0] for v in out.values()), sum(v[1] for v in out.values())]
    return out


def summary_line(s: dict) -> str:
    return "keyword recall at 5: keyword %d/%d, paraphrase %d/%d, all %d/%d" % (*s["keyword"], *s["paraphrase"], *s["all"])


def guided(questions, hits, ask=None, say=print) -> list:
    """Walk the owner through the questions. One row per question: keyword_hit, workiq_pass (None when skipped)
    and ask_calls. `ask` is the function that puts a prompt to the owner and returns the answer; default input."""
    ask = ask or input
    rows = []
    for i, q in enumerate(questions, 1):
        say("")
        say("[%d/%d] %s (%s)" % (i, len(questions), q["id"], q["kind"]))
        say("  Question: %s" % q["question"])
        say("  Expected page: %s" % q["page"])
        say("  Keyword search alone: %s" % ("found it in the first five" if hits.get(q["id"]) else "did not find it in the first five"))
        say("  Ask this question in Claude Code now, with Work IQ connected, then answer here.")
        while True:
            a = str(ask("  Did the answer lead to that page? [y, n, or s to skip]: ")).strip().lower()[:1]
            if a in ("y", "n", "s"):
                break
        calls = 0
        if a != "s":
            while True:
                raw = str(ask("  How many Work IQ ask calls did it make? [a number]: ")).strip()
                if raw.isdigit():
                    calls = int(raw)
                    break
        rows.append({"id": q["id"], "kind": q["kind"], "page": q["page"], "keyword_hit": bool(hits.get(q["id"])),
                     "workiq_pass": None if a == "s" else a == "y", "ask_calls": calls})
    return rows


def guided_summary(rows) -> str:
    asked = [r for r in rows if r["workiq_pass"] is not None]
    calls = sum(r["ask_calls"] for r in asked)
    return "with Work IQ: passed %d of %d asked (%d skipped), %d ask calls, %.1f per question" % (
        sum(1 for r in asked if r["workiq_pass"]), len(asked), len(rows) - len(asked), calls,
        calls / len(asked) if asked else 0.0)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Measure how often search finds the page that answers a question.")
    ap.add_argument("--example", action="store_true", help="run on the bundled example library and question set")
    ap.add_argument("--config", help="your config file (or set MANIFOLD_CONFIG)")
    ap.add_argument("--questions", help="your question set, a JSON file")
    ap.add_argument("--guided", action="store_true", help="then walk through each question with Work IQ and record the result")
    a = ap.parse_args(list(sys.argv[1:] if argv is None else argv))
    temp = None
    try:
        if a.example:
            temp = Path(tempfile.mkdtemp(prefix="manifold-recall-"))
            cfg = temp / "config.json"
            cfg.write_text(json.dumps({"brain_dir": str(EXAMPLE / "brain"), "owner_name": "Avery Stone",
                                       "timezone": "America/Chicago", "state_dir": str(temp / "state")}), encoding="utf-8")
            os.environ["MANIFOLD_CONFIG"] = str(cfg)
            questions_path = EXAMPLE / "questions.json"
        else:
            if a.config:
                os.environ["MANIFOLD_CONFIG"] = a.config
            if not a.questions:
                print("recall-check: name a question set with --questions, or use --example", file=sys.stderr)
                return 2
            questions_path = Path(a.questions)
        try:
            questions = load_questions(questions_path)
        except (OSError, ValueError) as e:
            print("recall-check: %s" % e, file=sys.stderr)
            return 2
        mcp = load_mcp()
        hits = keyword_hits(mcp, questions)
        summary = summarize(questions, hits)
        for q in questions:
            print("%s  %-10s %s  %s" % ("hit " if hits[q["id"]] else "miss", q["kind"], q["id"], q["question"]))
        print(summary_line(summary))
        if a.guided and not a.example:
            rows = guided(questions, hits)
            line = guided_summary(rows)
            print("")
            print(summary_line(summary))
            print(line)
            logs = Path(mcp.STATE) / "logs"
            logs.mkdir(parents=True, exist_ok=True)
            record = logs / ("recall-%s.json" % datetime.now(mcp.TZ).strftime("%Y%m%d-%H%M%S"))
            record.write_text(json.dumps({"questions": rows, "keyword": summary, "with_workiq": line}, indent=1) + "\n",
                              encoding="utf-8")
            print("recorded in %s" % record)
        return 0
    finally:
        if temp is not None:
            shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
