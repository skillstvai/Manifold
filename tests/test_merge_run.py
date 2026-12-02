import os
from datetime import datetime
from pathlib import Path

import pytest

import manifold_merge
from manifold_inbox import write_finding
from manifold_merge import merge_inbox
from manifold_pages import Page, parse_page, render_page, timeline_entry
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

SECRET_SAMPLE = "sk-" + "a1B2c3D4e5F6g7H8i9J0k1L2"   # shape only, not a real key
T1 = datetime(2026, 11, 24, 9, 15, 0, tzinfo=ET)
T2 = datetime(2026, 11, 24, 10, 30, 0, tzinfo=ET)
FABRIKAM = "customers/Fabrikam/customer.md"


@pytest.fixture
def root(brain_root):
    p = brain_root / FABRIKAM
    p.parent.mkdir(parents=True)
    p.write_text(render_page(Page(fm={"type": "customer", "status": "unverified", "customer": "Fabrikam"},
                                  title="Fabrikam", truth="- D365 account: Fabrikam Group",
                                  timeline=["- 2026-11-01 08:00: seeded (source: seed)"])), encoding="utf-8")
    return brain_root


def _page(root, rel=FABRIKAM):
    return parse_page((root / rel).read_text(encoding="utf-8"))


def _fabrikam(root, text="Fabrikam moved the start to January.", now=T1, **kw):
    return write_finding(root, text=text, source="call 2026-11-24", page=FABRIKAM, customer="Fabrikam", now=now, **kw)


def _snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_timeline_finding_appended_and_archived(root):
    f = _fabrikam(root)
    rep = merge_inbox(root)
    tl = _page(root).timeline
    assert tl[0] == timeline_entry(T1.replace(second=0), "Fabrikam moved the start to January.", "call 2026-11-24")
    assert len(tl) == 2
    assert not f.exists() and (root / "inbox" / "_archive" / f.name).exists()
    assert rep.merged == [f.name] and rep.archived == 1 and rep.held == []


def test_rerun_is_noop(root):
    _fabrikam(root)
    merge_inbox(root)
    before = _snapshot(root)
    rep = merge_inbox(root)
    assert _snapshot(root) == before
    assert rep.merged == []


def test_page_new_creates_note(root):
    f = write_finding(root, text="EOD always means 5 PM.\n\nNo exceptions.", source="chat 2026-11-24",
                      title="EOD always means 5 PM", now=T1)
    merge_inbox(root)
    note = root / "notes" / "_general" / "2026-11-24 EOD always means 5 PM.md"
    assert note.exists(), list(root.rglob("*.md"))
    pg = parse_page(note.read_text(encoding="utf-8"))
    assert pg.fm["type"] == "note" and pg.fm["status"] == "unverified" and pg.fm["customer"] == "_general"
    assert pg.fm["last_active"] == "2026-11-24 09:15 ET" and pg.fm["redactions"] == "0"
    assert pg.title == "EOD always means 5 PM"
    assert pg.truth == "EOD always means 5 PM.\n\nNo exceptions."
    assert len(pg.timeline) == 1 and "chat 2026-11-24" in pg.timeline[0] and pg.timeline[0].startswith("- 2026-11-24 09:15")
    assert (root / "inbox" / "_archive" / f.name).exists()


def test_page_new_known_customer_lands_in_customer_notes(root):
    write_finding(root, text="Fabrikam uses a portal.", source="s", customer="fabrikam", title="Fabrikam Portal", now=T1)
    merge_inbox(root)
    assert (root / "notes" / "Fabrikam" / "2026-11-24 Fabrikam Portal.md").exists()


def test_long_title_note_name_is_cut(root):
    title = "A very long title " * 8
    write_finding(root, text="x", source="s", title=title, now=T1)
    merge_inbox(root)
    (note,) = (root / "notes" / "_general").glob("*.md")
    assert len(note.stem) <= 70 and note.stem.startswith("2026-11-24 A very long title")


def test_failed_archive_then_rerun_does_not_duplicate(root, monkeypatch):
    f = _fabrikam(root)
    n = write_finding(root, text="A general fact.", source="s", title="General fact", now=T2)
    real = manifold_merge._archive
    monkeypatch.setattr(manifold_merge, "_archive", lambda r, p: (_ for _ in ()).throw(OSError("busy")))
    rep1 = merge_inbox(root)
    assert f.exists() and n.exists()
    assert len(_page(root).timeline) == 2
    assert rep1.archived == 0
    pages_before = _snapshot(root)
    monkeypatch.setattr(manifold_merge, "_archive", real)
    merge_inbox(root)
    after = _snapshot(root)
    assert {k: v for k, v in after.items() if not k.startswith("inbox/")} == \
           {k: v for k, v in pages_before.items() if not k.startswith("inbox/")}
    assert len(list((root / "notes" / "_general").glob("*.md"))) == 1
    assert not f.exists() and not n.exists()


def test_two_findings_one_page_one_write(root, monkeypatch):
    _fabrikam(root, text="Second fact.", now=T2)
    _fabrikam(root, text="First fact.", now=T1)
    calls = []
    real = os.replace

    def spy(a, b):
        calls.append(Path(b).as_posix())     # the same text on every platform
        return real(a, b)

    monkeypatch.setattr(manifold_merge.os, "replace", spy)
    merge_inbox(root)
    assert sum(1 for c in calls if c.endswith(FABRIKAM)) == 1
    tl = _page(root).timeline
    assert "Second fact." in tl[0] and "First fact." in tl[1]


def test_archive_name_collision(root):
    f = _fabrikam(root)
    arch = root / "inbox" / "_archive"
    arch.mkdir(parents=True)
    (arch / f.name).write_bytes(b"older archived copy")
    merge_inbox(root)
    assert (arch / f.name).read_bytes() == b"older archived copy"
    assert (arch / (f.stem + " (2).md")).exists()


def test_held_findings_untouched_and_listed(root):
    bad = write_finding(root, text="Adatum fact.", source="s", page=FABRIKAM, customer="Adatum", now=T1)
    raw = bad.read_bytes()
    merge_inbox(root)
    assert bad.read_bytes() == raw
    held = (root / "inbox" / "_held.md").read_text(encoding="utf-8")
    assert bad.name in held and "customer mismatch" in held and "|" in held
    (root / "inbox" / "README.md").write_text("# Manifold inbox\n")
    rep = merge_inbox(root)
    assert [h.name for h in rep.held] == [bad.name]
    bad.unlink()
    merge_inbox(root)
    assert not (root / "inbox" / "_held.md").exists()


def test_dry_run_writes_nothing(root):
    _fabrikam(root)
    write_finding(root, text="Bad.", source="s", page=FABRIKAM, customer="Adatum", now=T2)
    write_finding(root, text="New note.", source="s", now=T2)
    before = _snapshot(root)
    dry = merge_inbox(root, dry_run=True)
    assert _snapshot(root) == before
    real = merge_inbox(root)
    assert dry.merged == real.merged and [h.name for h in dry.held] == [h.name for h in real.held]


def test_secret_in_finding_is_redacted_in_page(root):
    (root / "inbox").mkdir(exist_ok=True)
    raw = ("---\ntype: inbox-finding\npage: customers/Fabrikam/customer.md\ncustomer: Fabrikam\nsource: s\n"
           "created: 2026-11-24 09:15 ET\n---\n\n# Key\n\nThe key is " + SECRET_SAMPLE + "\n")
    (root / "inbox" / "2026-11-24-091500-chat-key.md").write_text(raw)
    (root / "inbox" / "2026-11-24-091600-chat-key2.md").write_text(raw.replace("page: customers/Fabrikam/customer.md", "page: new"))
    merge_inbox(root)
    for p in root.rglob("*.md"):
        if "inbox" not in p.parts:
            assert SECRET_SAMPLE not in p.read_text(encoding="utf-8"), p
    before = _snapshot(root)
    merge_inbox(root)
    assert _snapshot(root) == before


def test_one_bad_target_does_not_stop_others(root):
    write_finding(root, text="Bad.", source="s", page="customers/Nope/customer.md", customer="Nope", now=T1)
    good = _fabrikam(root, now=T2)
    rep = merge_inbox(root)
    assert rep.merged == [good.name] and len(rep.held) == 1


def test_identical_findings_in_one_run_make_one_note(root):
    a = write_finding(root, text="Same fact.", source="s", title="Same fact", now=T1)
    b = write_finding(root, text="Same fact.", source="s", title="Same fact", now=T1)
    rep = merge_inbox(root)
    assert [p.name for p in (root / "notes" / "_general").glob("*.md")] == ["2026-11-24 Same fact.md"]
    assert sorted(rep.merged) == sorted([a.name, b.name])
