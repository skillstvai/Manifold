#!/usr/bin/env python3
"""brain-capture: cheap, safe copy of a Claude Code transcript at PreCompact and SessionEnd.

Off until the config's capture_scope lists at least one transcript folder; only transcripts under a
folder in capture_scope are ever copied. Skips the summarizer's own runs (a transcript or cwd under
<state_dir>/work, or a path holding a fragment from exclude_projects_containing).
Never blocks, always exits 0.
Layout: <state_dir>/capture/<session_id>/<event>-<UTC stamp>.jsonl.gz, plus <state_dir>/logs/capture.log.
brain-sync.py still decides when a session is done and writes the page; this is a safety copy
and an event log that records how each session ended.

Hook command: python brain-capture.py [--config PATH] precompact|sessionend
"""
import gzip, json, os, shutil, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import manifold_config  # noqa: E402

LOG = None


def log(row):
    try:
        row["t"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        if LOG is None:
            print(json.dumps(row), file=sys.stderr)
            return
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except Exception:
        pass


def _norm(p):
    return os.path.normcase(os.path.realpath(str(p)))


def _under(child, parent):
    c, p = _norm(child), _norm(parent).rstrip("\\/")
    return c == p or c.startswith(p + os.sep)


def main(argv):
    global LOG
    argv = manifold_config.apply_cli_config(list(argv))
    ev = (argv[0] if argv else "unknown").lower()
    cfg = manifold_config.load_config()
    state = manifold_config.state_dir(cfg)
    LOG = state / "logs" / "capture.log"
    work = state / "work"
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")   # Claude Code writes UTF-8; Windows pipes default to ANSI
    try:
        d = json.load(sys.stdin)
    except Exception as e:
        return log({"event": ev, "action": "bad-input", "error": repr(e)})
    sid = str(d.get("session_id") or "")
    tp = d.get("transcript_path") or ""
    cwd = d.get("cwd") or ""
    row = {"event": ev, "session_id": sid, "reason": d.get("reason"), "trigger": d.get("trigger"), "cwd": cwd}
    scope = [manifold_config.expand(s) for s in (cfg.get("capture_scope") or [])]
    if not scope:
        return log({**row, "action": "skip-capture-off"})
    real = os.path.realpath(tp) if tp else ""
    if not sid or not tp or not os.path.isfile(real):
        return log({**row, "action": "skip-no-transcript"})
    if not any(_under(real, s) for s in scope):
        return log({**row, "action": "skip-outside-capture-scope"})
    excludes = manifold_config.summarizer_excludes(cfg)
    if _under(real, work) or any(x in real for x in excludes) or (cwd and _under(cwd, work)):
        return log({**row, "action": "skip-summarizer-run"})
    if not all(c.isalnum() or c in "-_" for c in sid):
        return log({**row, "action": "skip-odd-session-id"})
    out_dir = state / "capture" / sid
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out = str(out_dir / f"{ev}-{stamp}.jsonl.gz")
    tmp = out + ".part"
    with open(real, "rb") as src, gzip.open(tmp, "wb", compresslevel=6) as dst:
        shutil.copyfileobj(src, dst)
    os.replace(tmp, out)
    log({**row, "action": "copied", "src_bytes": os.path.getsize(real), "gz_bytes": os.path.getsize(out)})


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as e:
        log({"action": "error", "error": repr(e)})
        if LOG is None:
            print("brain-capture: %s" % e, file=sys.stderr)
    sys.exit(0)
