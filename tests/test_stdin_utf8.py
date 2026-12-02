"""Claude Code writes UTF-8 JSON to a hook's and to the MCP server's stdin. On native Windows, without
PYTHONUTF8, Python decodes a pipe with the ANSI code page; PYTHONIOENCODING=cp1252 reproduces that anywhere.
Each entry point must still read the bytes as UTF-8."""
import json
import os
import subprocess
import sys
from pathlib import Path

from manifold_pages import Page, render_page

BIN = Path(__file__).resolve().parent.parent / "bin"
WORDS = "Café Łódź"                      # "Ł" is C5 81 in UTF-8; 0x81 has no meaning in cp1252


def ansi_env():
    env = dict(os.environ)
    env.pop("PYTHONUTF8", None)
    env.pop("MANIFOLD_CONFIG", None)
    env["PYTHONIOENCODING"] = "cp1252"
    return env


def raw(obj):
    return (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")


def config(tmp_path, **extra):
    cfg = {"brain_dir": str(tmp_path / "lib"), "owner_name": "Avery Stone", "timezone": "America/Chicago",
           "state_dir": str(tmp_path / "state dir")}
    cfg.update(extra)
    p = tmp_path / "cfg.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    return p


def transcript(folder):
    folder.mkdir(parents=True)
    tp = folder / "abc-123.jsonl"
    tp.write_text('{"type":"user"}\n', encoding="utf-8")
    return tp


def test_hook_reads_utf8_stdin_under_an_ansi_code_page(tmp_path):
    cfg = config(tmp_path)
    tp = transcript(tmp_path / ("José " + WORDS))
    r = subprocess.run([sys.executable, str(BIN / "brain-hook.py"), "--config", str(cfg), "stop"],
                       input=raw({"session_id": "s1", "hook_event_name": "Stop", "transcript_path": str(tp)}),
                       capture_output=True, timeout=60, env=ansi_env())
    assert r.returncode == 0, r.stderr
    log = tmp_path / "state dir" / "logs" / "hook-test.log"
    assert log.exists(), r.stderr.decode("utf-8", "replace")
    (row,) = [json.loads(ln) for ln in log.read_text(encoding="utf-8").splitlines()]
    assert row["transcript_path"] == str(tp)
    assert row["transcript_readable"] is True and row["transcript_bytes"] == tp.stat().st_size


def test_capture_reads_utf8_stdin_under_an_ansi_code_page(tmp_path):
    store = tmp_path / "projects"
    cfg = config(tmp_path, capture_scope=[str(store)])
    tp = transcript(store / ("proj " + WORDS))
    r = subprocess.run([sys.executable, str(BIN / "brain-capture.py"), "--config", str(cfg), "sessionend"],
                       input=raw({"session_id": "abc-123", "transcript_path": str(tp), "cwd": "", "reason": "exit"}),
                       capture_output=True, timeout=60, env=ansi_env())
    assert r.returncode == 0, r.stderr
    log = tmp_path / "state dir" / "logs" / "capture.log"
    actions = [json.loads(ln)["action"] for ln in log.read_text(encoding="utf-8").splitlines()]
    assert actions == ["copied"]
    assert len(list((tmp_path / "state dir" / "capture" / "abc-123").glob("*.jsonl.gz"))) == 1


def test_mcp_server_reads_utf8_requests_and_writes_utf8_under_an_ansi_code_page(tmp_path):
    cfg = config(tmp_path)
    page = tmp_path / "lib" / "customers" / "Contoso Ltd" / "customer.md"
    page.parent.mkdir(parents=True)
    page.write_text(render_page(Page(fm={"type": "customer", "status": "unverified", "customer": "Contoso Ltd"},
                                     title=WORDS + " kickoff", truth="- Kickoff at the " + WORDS + " office")),
                    encoding="utf-8")
    server = [sys.executable, str(BIN / "brain-mcp.py"), "--config", str(cfg)]
    req = {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
           "params": {"name": "search", "arguments": {"query": WORDS}}}
    r = subprocess.run(server, input=raw(req), capture_output=True, timeout=120, env=ansi_env())
    assert r.returncode == 0, r.stderr
    (reply,) = [json.loads(ln) for ln in r.stdout.decode("utf-8").splitlines() if ln.strip()]
    assert reply["id"] == 7 and reply["result"]["isError"] is False
    assert "id: customers/Contoso Ltd/customer.md" in reply["result"]["content"][0]["text"]
    r = subprocess.run(server + ["--search", WORDS], capture_output=True, timeout=120, env=ansi_env())
    assert r.returncode == 0, r.stderr
    assert "1. " + WORDS + " kickoff" in r.stdout.decode("utf-8")
