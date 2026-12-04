"""The morning note: what the nightly job changed, in ops/morning/<date>.md.

One file per day, one block per run, so a second run on the same day adds to the note and erases nothing.
It lists the findings merged, the findings held, the new pages, the links that name no page, and the index
count. Page ids are written plain, never as [[links]], so the note itself links nowhere.
"""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from manifold_pages import redact_text, tz_suffix

HEAD = ("---\ntype: morning-note\nstatus: unverified\ncustomer: _general\n---\n\n# Morning note, %s\n\n"
        "What the nightly job changed. To take a merge back, run "
        "`python bin/manifold_undo.py --config <config> <finding file>`; `--list` shows what can still be undone.\n")


def note_path(root: Path, day) -> Path:
    return Path(root) / "ops" / "morning" / ("%s.md" % day.isoformat())


def _section(title: str, lines: list) -> str:
    return "### %s (%d)\n%s\n" % (title, len(lines), "\n".join(lines) if lines else "None.")


def _merged_line(a) -> str:
    if a.kind == "timeline":
        what = "timeline line"
    elif a.kind == "duplicate":
        what = "already on the page"
    elif a.kind == "page":
        what = "new page"
    else:
        what = "new note" if a.created else "already there"
    return "- `%s` to %s (%s)" % (a.finding, a.page, what)


def write_morning_note(root: Path, now: datetime, *, actions: list, held: list, new_pages: list, unresolved: list,
                       index_before: int, index_after: int) -> Path:
    block = "\n".join([
        "## Run at %s%s\n" % (now.strftime("%H:%M"), tz_suffix()),
        "Index count: %d (before %d).\n" % (index_after, index_before),
        _section("Findings merged", [_merged_line(a) for a in actions]),
        _section("Findings held", ["- `%s`: %s" % (h.name, " ".join(str(h.reason).split())) for h in held]),
        _section("New pages", ["- %s" % p for p in new_pages]),
        _section("Unresolved links", ["- %s links to %s, which is not a page" % (src, target) for src, target in unresolved]),
    ])
    path = note_path(root, now.date())
    if path.exists():
        text = path.read_text(encoding="utf-8").rstrip("\n") + "\n\n" + block
    else:
        text = HEAD % now.date().isoformat() + "\n" + block
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(redact_text(text).encode("utf-8"))
    os.replace(tmp, path)
    return path
