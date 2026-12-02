#!/usr/bin/env python3
"""brain-hook: log what Claude Code passes to a hook (Stop, PreCompact, SessionEnd). Logging only.

Never blocks, always exits 0. Appends one JSON row per call to <state_dir>/logs/hook-test.log.
Hook command: python brain-hook.py [--config PATH] <event>
"""
import json, os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import manifold_config  # noqa: E402


def main(argv):
    argv = manifold_config.apply_cli_config(list(argv))
    ev = argv[0] if argv else "unknown"
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")   # Claude Code writes UTF-8; Windows pipes default to ANSI
    raw = sys.stdin.read()
    row = {"t": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "event": ev}
    try:
        d = json.loads(raw)
        tp = d.get("transcript_path")
        row.update({
            "session_id": d.get("session_id"),
            "hook_event_name": d.get("hook_event_name"),
            "cwd": d.get("cwd"),
            "reason": d.get("reason"),
            "source": d.get("source"),
            "trigger": d.get("trigger"),
            "transcript_path": tp,
            "transcript_readable": bool(tp) and os.access(tp, os.R_OK),
            "transcript_bytes": os.path.getsize(tp) if tp and os.path.exists(tp) else None,
            "keys": sorted(d.keys()),
        })
    except Exception as e:
        row["error"] = repr(e)
        row["raw_head"] = raw[:200]
    log = manifold_config.state_dir(manifold_config.load_config()) / "logs" / "hook-test.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as e:
        print("brain-hook: %s" % e, file=sys.stderr)
    sys.exit(0)
