import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from manifold_inbox import write_finding
from manifold_merge import load_undone, merge_inbox
from manifold_pages import Page, parse_page, render_page
from manifold_undo import UndoError, journals, undo

BIN = Path(__file__).resolve().parent.parent / "bin"
ET = ZoneInfo("America/New_York")
T1 = datetime(2026, 11, 24, 9, 15, 0, tzinfo=ET)
T2 = datetime(2026, 11, 24, 10, 30, 0, tzinfo=ET)
RUN = datetime(2026, 11, 25, 3, 30, 0, tzinfo=ET)
FABRIKAM = "customers/Fabrikam/customer.md"


@pytest.fixture
def root(brain_root):
    p = brain_root / FABRIKAM
    p.parent.mkdir(parents=True)
    p.write_text(render_page(Page(fm={"type": "customer", "status": "unverified", "customer": "Fabrikam"},
                                  title="Fabrikam", truth="- Start: January.",
                                  timeline=["- 2026-11-01 08:00: seeded (source: seed)"])), encoding="utf-8")
    return brain_root


@pytest.fixture
def state(tmp_path):
    return tmp_path / "state"


def _fabrikam(root, text="Fabrikam moved the start to January.", now=T1):
    return write_finding(root, text=text, source="call 2026-11-24", page=FABRIKAM, customer="Fabrikam", now=now)


def _timeline(root):
    return parse_page((root / FABRIKAM).read_text(encoding="utf-8")).timeline


def test_the_merge_keeps_the_page_as_it_was_and_a_journal(root, state):
    before = (root / FABRIKAM).read_text(encoding="utf-8")
    f = _fabrikam(root)
    rep = merge_inbox(root, state_dir=state, now=RUN)
    assert rep.run == "20261125-033000"
    run = state / "snapshots" / "20261125-033000"
    assert (run / "pages" / FABRIKAM).read_text(encoding="utf-8") == before
    (action,) = json.loads((run / "journal.json").read_text(encoding="utf-8"))["actions"]
    assert action["finding"] == f.name and action["page"] == FABRIKAM and action["kind"] == "timeline"
    assert action["entry"] == _timeline(root)[0] and action["archived_as"] == f.name
    assert [a.finding for a in rep.actions] == [f.name] and rep.new_pages == []


def test_undo_puts_the_file_back_and_takes_the_line_off(root, state):
    page_before = (root / FABRIKAM).read_text(encoding="utf-8")
    f = _fabrikam(root)
    raw = f.read_bytes()
    merge_inbox(root, state_dir=state, now=RUN)
    assert not f.exists() and len(_timeline(root)) == 2
    msg = undo(root, state, f.name)
    assert "undone" in msg
    assert f.read_bytes() == raw and (root / FABRIKAM).read_text(encoding="utf-8") == page_before
    assert not (root / "inbox" / "_archive" / f.name).exists()


def test_an_undone_file_is_held_until_it_is_edited(root, state):
    f = _fabrikam(root)
    merge_inbox(root, state_dir=state, now=RUN)
    undo(root, state, f.name)
    rep = merge_inbox(root, state_dir=state, now=RUN + timedelta(days=1))
    assert rep.merged == [] and rep.held[0].name == f.name and rep.held[0].reason.startswith("undone on ")
    assert f.name in (root / "inbox" / "_held.md").read_text(encoding="utf-8") and len(_timeline(root)) == 1
    f.write_text(f.read_text(encoding="utf-8").replace("January", "February"), encoding="utf-8")
    rep = merge_inbox(root, state_dir=state, now=RUN + timedelta(days=2))
    assert rep.merged == [f.name] and "February" in _timeline(root)[0]
    assert load_undone(state) == {}


def test_a_deleted_undone_file_is_forgotten(root, state):
    f = _fabrikam(root)
    merge_inbox(root, state_dir=state, now=RUN)
    undo(root, state, f.name)
    assert f.name in load_undone(state)
    f.unlink()
    merge_inbox(root, state_dir=state, now=RUN + timedelta(days=1))
    assert load_undone(state) == {}


def test_undo_takes_only_its_own_line(root, state):
    a = _fabrikam(root, text="First fact.", now=T1)
    _fabrikam(root, text="Second fact.", now=T2)
    merge_inbox(root, state_dir=state, now=RUN)
    undo(root, state, a.name)
    tl = _timeline(root)
    assert len(tl) == 2 and "Second fact." in tl[0] and "seeded" in tl[1]


def test_undo_removes_the_note_a_finding_created(root, state):
    f = write_finding(root, text="A general fact.", source="s", title="General fact", now=T1)
    rep = merge_inbox(root, state_dir=state, now=RUN)
    note = root / "notes" / "_general" / "2026-11-24 General fact.md"
    assert note.exists() and rep.new_pages == ["notes/_general/2026-11-24 General fact.md"]
    assert rep.actions[0].kind == "note" and rep.actions[0].created is True
    undo(root, state, f.name)
    assert not note.exists() and f.exists()


def test_undo_refuses_a_note_someone_changed(root, state):
    f = write_finding(root, text="A general fact.", source="s", title="General fact", now=T1)
    merge_inbox(root, state_dir=state, now=RUN)
    note = root / "notes" / "_general" / "2026-11-24 General fact.md"
    page = parse_page(note.read_text(encoding="utf-8"))
    page.truth = "A general fact, corrected by hand."
    note.write_text(render_page(page), encoding="utf-8")
    with pytest.raises(UndoError, match="has changed since the merge created it"):
        undo(root, state, f.name)
    assert note.exists() and not f.exists() and (root / "inbox" / "_archive" / f.name).exists()


def test_undo_changes_nothing_when_the_line_was_edited_and_names_the_snapshot(root, state):
    f = _fabrikam(root)
    merge_inbox(root, state_dir=state, now=RUN)
    target = root / FABRIKAM
    target.write_text(target.read_text(encoding="utf-8").replace("moved the start", "MOVED the start"), encoding="utf-8")
    edited = target.read_bytes()
    with pytest.raises(UndoError) as e:
        undo(root, state, f.name)
    assert "no longer on" in str(e.value) and str(Path("snapshots") / "20261125-033000" / "pages") in str(e.value)
    assert target.read_bytes() == edited and not f.exists()


def test_undo_twice_and_undo_of_an_unknown_file_are_refused(root, state):
    f = _fabrikam(root)
    merge_inbox(root, state_dir=state, now=RUN)
    undo(root, state, f.name)
    with pytest.raises(UndoError, match="already undone"):
        undo(root, state, f.name)
    with pytest.raises(UndoError, match="no merge of"):
        undo(root, state, "2026-01-01-000000-chat-nothing.md")


def test_snapshots_are_kept_for_snapshot_days(root, state):
    _fabrikam(root)
    merge_inbox(root, state_dir=state, now=RUN)
    first = state / "snapshots" / "20261125-033000"
    merge_inbox(root, state_dir=state, snapshot_days=14, now=RUN + timedelta(days=14))
    assert first.is_dir()
    merge_inbox(root, state_dir=state, snapshot_days=14, now=RUN + timedelta(days=15))
    assert not first.exists()
    assert journals(state) == []


def test_a_dry_run_and_a_merge_with_no_state_folder_keep_nothing(root, state):
    _fabrikam(root)
    merge_inbox(root, state_dir=state, dry_run=True, now=RUN)
    assert not state.exists()
    rep = merge_inbox(root)
    assert len(rep.merged) == 1 and len(rep.actions) == 1 and not state.exists()


def _cli(tmp_path, root, state, *args):
    cfg = tmp_path / "undo config.json"
    cfg.write_text(json.dumps({"brain_dir": str(root), "owner_name": "Avery Stone", "timezone": "America/New_York",
                               "state_dir": str(state)}), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "MANIFOLD_CONFIG"}
    return subprocess.run([sys.executable, str(BIN / "manifold_undo.py"), "--config", str(cfg), *args],
                          capture_output=True, text=True, timeout=120, env=env)


def test_the_command_lists_and_undoes(tmp_path, root, state):
    f = _fabrikam(root)
    merge_inbox(root, state_dir=state, now=RUN)
    r = _cli(tmp_path, root, state, "--list")
    assert r.returncode == 0 and f.name in r.stdout and FABRIKAM in r.stdout and "timeline line" in r.stdout
    r = _cli(tmp_path, root, state, f.name)
    assert r.returncode == 0 and "undone" in r.stdout and f.exists(), r.stdout + r.stderr
    r = _cli(tmp_path, root, state, f.name)
    assert r.returncode == 1 and "NOT UNDONE" in r.stderr
    assert "nothing to undo" in _cli(tmp_path, root, state, "--list").stdout


def test_two_merges_in_one_second_keep_separate_journals(root, state):
    _fabrikam(root, "First finding.", now=T1)
    merge_inbox(root, state_dir=state, now=RUN)
    _fabrikam(root, "Second finding.", now=T2)
    merge_inbox(root, state_dir=state, now=RUN)
    assert len([x for _, j in journals(state) for x in j["actions"]]) == 2


def test_a_duplicate_finding_is_journaled_as_a_duplicate_and_its_undo_leaves_the_line(root, state):
    a = _fabrikam(root)
    b = _fabrikam(root)                    # a second copy of the same finding: same text, minute and source
    assert a.name != b.name
    rep = merge_inbox(root, state_dir=state, now=RUN)
    assert sorted(x.kind for x in rep.actions) == ["duplicate", "timeline"]
    (dup,) = [root / "inbox" / x.finding for x in rep.actions if x.kind == "duplicate"]
    (orig,) = [root / "inbox" / x.finding for x in rep.actions if x.kind == "timeline"]
    assert {dup.name, orig.name} == {a.name, b.name}
    line = _timeline(root)[0]
    msg = undo(root, state, dup.name)
    assert "already on" in msg and dup.exists() and not orig.exists()
    assert _timeline(root)[0] == line and len(_timeline(root)) == 2
    rep = merge_inbox(root, state_dir=state, now=RUN + timedelta(days=1))
    assert rep.merged == [] and rep.held[0].name == dup.name and len(_timeline(root)) == 2


def test_a_finding_already_on_the_page_from_an_earlier_run_is_a_duplicate(root, state):
    _fabrikam(root)
    merge_inbox(root, state_dir=state, now=RUN)
    b = _fabrikam(root)
    rep = merge_inbox(root, state_dir=state, now=RUN + timedelta(days=1))
    assert [(x.finding, x.kind) for x in rep.actions] == [(b.name, "duplicate")]
    undo(root, state, b.name)
    assert len(_timeline(root)) == 2 and b.exists()


def test_undo_of_a_timeline_line_removes_one_copy_only(root, state):
    f = _fabrikam(root)
    merge_inbox(root, state_dir=state, now=RUN)
    target = root / FABRIKAM
    page = parse_page(target.read_text(encoding="utf-8"))
    page.timeline = [page.timeline[0]] + page.timeline   # the same line twice, as a hand edit could leave it
    target.write_text(render_page(page), encoding="utf-8")
    undo(root, state, f.name)
    tl = _timeline(root)
    assert len(tl) == 2 and tl[0] == page.timeline[0] and "seeded" in tl[1]


def test_the_list_names_a_duplicate(tmp_path, root, state):
    _fabrikam(root)
    _fabrikam(root)
    rep = merge_inbox(root, state_dir=state, now=RUN)
    (dup,) = [x.finding for x in rep.actions if x.kind == "duplicate"]
    r = _cli(tmp_path, root, state, "--list")
    assert r.returncode == 0 and any(dup + " ->" in ln and "already on the page" in ln for ln in r.stdout.splitlines()), r.stdout
