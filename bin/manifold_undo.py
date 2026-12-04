#!/usr/bin/env python3
"""manifold-undo: take one merged finding back.

  python bin/manifold_undo.py --config <config> --list
  python bin/manifold_undo.py --config <config> <finding file name>

Puts the inbox file back, byte for byte, and takes its line off the page's timeline (or removes the note the
finding created, if nobody has changed it since). A finding whose line was already on the page added nothing, so
its undo leaves the page as it is. The restored file is then held by the nightly merge for as
long as it is unchanged: edit it to fix it and it merges again, delete it and it is gone.
The merge keeps a copy of each page as it was before it touched it, in <state_dir>/snapshots/<run>/pages/, for
snapshot_days days. When the line is no longer on the page as merged, undo changes nothing and names that copy.
Exit codes: 0 done, 1 it could not be undone (the message says why), 2 the config could not be read.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import manifold_config  # noqa: E402
import manifold_lock  # noqa: E402
from manifold_inbox import _decode  # noqa: E402
from manifold_merge import _atomic_write, load_undone, save_undone  # noqa: E402
from manifold_pages import load_config, parse_page, render_page, revision, tz  # noqa: E402


KIND_SHOWN = {"timeline": "timeline line", "duplicate": "already on the page", "page": "new page"}


class UndoError(Exception):
    """The merge could not be taken back. Nothing was changed."""


def journals(state_dir) -> list:
    """[(run folder, journal)] for every run still on record, newest first."""
    base = Path(state_dir) / "snapshots"
    out = []
    if base.is_dir():
        for d in sorted(base.iterdir(), reverse=True):
            j = d / "journal.json"
            if j.is_file():
                try:
                    out.append((d, json.loads(j.read_text(encoding="utf-8"))))
                except ValueError:
                    continue
    return out


def _find(state_dir, name):
    for folder, j in journals(state_dir):
        for i, a in enumerate(j.get("actions", [])):
            if name in (a.get("finding"), a.get("archived_as")):
                return folder, j, i
    return None


def undo(root, state_dir, name: str, today=None) -> str:
    root = Path(root)
    hit = _find(state_dir, name)
    if hit is None:
        raise UndoError("no merge of %s is on record (merges stay on record for snapshot_days days)" % name)
    folder, journal, i = hit
    a = journal["actions"][i]
    if a.get("undone"):
        raise UndoError("%s was already undone" % a["finding"])
    archived = root / "inbox" / "_archive" / (a.get("archived_as") or a["finding"])
    back = root / "inbox" / a["finding"]
    if not archived.is_file():
        raise UndoError("the archived finding is gone: inbox/_archive/%s" % archived.name)
    if back.exists():
        raise UndoError("inbox/%s already exists" % a["finding"])
    target = root / a["page"]
    if a["kind"] == "timeline":
        if not target.is_file():
            raise UndoError("the page is gone: %s" % a["page"])
        page = parse_page(_decode(target.read_bytes()))
        if a["entry"] not in page.timeline:
            raise UndoError("the timeline line is no longer on %s as it was merged, so nothing was changed. "
                            "The page as it was before the merge is at %s" % (a["page"], folder / "pages" / a["page"]))
        timeline = list(page.timeline)
        timeline.remove(a["entry"])       # one copy: the one this merge added
        _atomic_write(target, render_page(replace(page, timeline=timeline)))
        what = "took the line off %s" % a["page"]
    elif a["kind"] == "duplicate":
        what = "left %s as it is (the line was already on the page when this finding merged)" % a["page"]
    elif a.get("created"):
        made = "page" if a["kind"] == "page" else "note"
        if target.is_file():
            page = parse_page(_decode(target.read_bytes()))
            if revision(page) != a.get("revision") or len(page.timeline) != 1:
                raise UndoError("the %s %s has changed since the merge created it, so nothing was changed" % (made, a["page"]))
            target.unlink()
        what = "removed the %s %s" % (made, a["page"])
    else:
        what = "left %s as it is (an earlier finding had already created it)" % a["page"]
    os.rename(archived, back)
    undone = load_undone(state_dir)
    undone[a["finding"]] = {"sha": hashlib.sha256(back.read_bytes()).hexdigest(),
                            "on": (today or datetime.now(tz()).date()).isoformat()}
    save_undone(state_dir, undone)
    a["undone"] = True
    _atomic_write(folder / "journal.json", json.dumps(journal, indent=1) + "\n")
    return "undone: %s; inbox/%s is back and is held until you edit or delete it" % (what, a["finding"])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Take one merged finding back.")
    ap.add_argument("finding", nargs="?", help="the inbox file's name, as the morning note shows it")
    ap.add_argument("--list", action="store_true", help="list the merges that can still be taken back")
    ap.add_argument("--lock-wait-seconds", type=float, default=60)
    a = ap.parse_args(manifold_config.apply_cli_config(list(sys.argv[1:] if argv is None else argv)))
    try:
        cfg = load_config()
    except manifold_config.ConfigError as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 2
    state = manifold_config.state_dir(cfg)
    if a.list or not a.finding:
        rows = [(folder.name, x) for folder, j in journals(state) for x in j.get("actions", []) if not x.get("undone")]
        for run, x in rows:
            print("%s  %s -> %s (%s)" % (run, x["finding"], x["page"],
                                         KIND_SHOWN.get(x["kind"], "note")))
        if not rows:
            print("nothing to undo (merges stay on record for %s days)" % cfg.get("snapshot_days", 14))
        return 0
    lock = manifold_lock.acquire(state / "state.lock", a.lock_wait_seconds)
    if lock is None:
        print("NOT UNDONE: another Manifold job is running; try again in a minute", file=sys.stderr)
        return 1
    try:
        print(undo(Path(cfg["brain_dir"]), state, a.finding))
        return 0
    except UndoError as e:
        print("NOT UNDONE: %s" % e, file=sys.stderr)
        return 1
    finally:
        manifold_lock.release(lock)


if __name__ == "__main__":
    sys.exit(main())
