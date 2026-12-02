import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "bin" / "brain-hook.py"


def run(tmp_path, stdin):
    cfg = tmp_path / "hook config.json"
    cfg.write_text(json.dumps({"brain_dir": str(tmp_path / "lib"), "owner_name": "Avery Stone",
                               "timezone": "America/Chicago", "state_dir": str(tmp_path / "state dir")}),
                   encoding="utf-8")
    env = dict(os.environ)
    env.pop("MANIFOLD_CONFIG", None)
    r = subprocess.run([sys.executable, str(SCRIPT), "--config", str(cfg), "stop"], input=stdin,
                       capture_output=True, text=True, timeout=60, env=env)
    log = tmp_path / "state dir" / "logs" / "hook-test.log"
    return r, [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines()]


def test_hook_logs_what_it_was_given_and_exits_zero(tmp_path):
    tp = tmp_path / "t.jsonl"
    tp.write_text("{}\n", encoding="utf-8")
    r, rows = run(tmp_path, json.dumps({"session_id": "s1", "hook_event_name": "Stop", "cwd": str(tmp_path),
                                        "transcript_path": str(tp), "reason": "exit"}))
    assert r.returncode == 0, r.stderr
    (row,) = rows
    assert row["event"] == "stop" and row["session_id"] == "s1" and row["hook_event_name"] == "Stop"
    assert row["transcript_readable"] is True and row["transcript_bytes"] == tp.stat().st_size
    assert row["keys"] == ["cwd", "hook_event_name", "reason", "session_id", "transcript_path"]


def test_hook_survives_bad_input(tmp_path):
    r, rows = run(tmp_path, "not json")
    assert r.returncode == 0
    assert "error" in rows[0] and rows[0]["raw_head"] == "not json"
