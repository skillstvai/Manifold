from datetime import datetime
from zoneinfo import ZoneInfo

from manifold_merge import Held, MergeAction
from manifold_morning import note_path, write_morning_note

ET = ZoneInfo("America/New_York")
NIGHT = datetime(2026, 11, 25, 3, 30, 0, tzinfo=ET)
LATER = datetime(2026, 11, 25, 14, 5, 0, tzinfo=ET)

ACTIONS = [MergeAction(finding="2026-11-24-091500-chat-start.md", page="customers/Fabrikam/customer.md", kind="timeline"),
           MergeAction(finding="2026-11-24-103000-chat-fact.md", page="notes/_general/2026-11-24 General fact.md",
                       kind="note", created=True)]


def write(root, now=NIGHT, **kw):
    args = dict(actions=ACTIONS, held=[Held("2026-11-24-110000-chat-bad.md", "customer mismatch: finding Adatum, page Fabrikam")],
                new_pages=["notes/_general/2026-11-24 General fact.md"],
                unresolved=[("customers/Fabrikam/customer.md", "people/sam-doe.md")], index_before=39, index_after=41)
    args.update(kw)
    return write_morning_note(root, now, **args)


def test_the_note_is_at_ops_morning_by_date(brain_root):
    path = write(brain_root)
    assert path == note_path(brain_root, NIGHT.date()) == brain_root / "ops" / "morning" / "2026-11-25.md"


def test_the_note_lists_the_five_things(brain_root):
    text = write(brain_root).read_text(encoding="utf-8")
    assert text.startswith("---\ntype: morning-note\nstatus: unverified\ncustomer: _general\n---\n\n# Morning note, 2026-11-25\n")
    assert "## Run at 03:30 ET" in text and "Index count: 41 (before 39)." in text
    assert "### Findings merged (2)\n- `2026-11-24-091500-chat-start.md` to customers/Fabrikam/customer.md (timeline line)\n" in text
    assert "- `2026-11-24-103000-chat-fact.md` to notes/_general/2026-11-24 General fact.md (new note)" in text
    assert "### Findings held (1)\n- `2026-11-24-110000-chat-bad.md`: customer mismatch: finding Adatum, page Fabrikam" in text
    assert "### New pages (1)\n- notes/_general/2026-11-24 General fact.md" in text
    assert "### Unresolved links (1)\n- customers/Fabrikam/customer.md links to people/sam-doe.md, which is not a page" in text
    assert "manifold_undo.py" in text and "[[" not in text


def test_a_quiet_night_says_none(brain_root):
    text = write(brain_root, actions=[], held=[], new_pages=[], unresolved=[], index_before=41, index_after=41).read_text(encoding="utf-8")
    for heading in ("Findings merged (0)", "Findings held (0)", "New pages (0)", "Unresolved links (0)"):
        assert "### %s\nNone." % heading in text
    assert "Index count: 41 (before 41)." in text


def test_a_second_run_the_same_day_adds_a_block_and_keeps_the_first(brain_root):
    write(brain_root)
    text = write(brain_root, now=LATER, actions=[], held=[], new_pages=[], unresolved=[]).read_text(encoding="utf-8")
    assert text.count("# Morning note, 2026-11-25") == 1 and text.count("type: morning-note") == 1
    assert text.index("## Run at 03:30 ET") < text.index("## Run at 14:05 ET")
    assert "### Findings merged (2)" in text and "### Findings merged (0)" in text


def test_a_note_merged_into_an_existing_page_is_not_called_new(brain_root):
    again = [MergeAction(finding="b.md", page="notes/_general/2026-11-24 General fact.md", kind="note", created=False)]
    text = write(brain_root, actions=again, new_pages=[]).read_text(encoding="utf-8")
    assert "- `b.md` to notes/_general/2026-11-24 General fact.md (already there)" in text


def test_a_duplicate_finding_is_called_already_on_the_page(brain_root):
    dup = [MergeAction(finding="c.md", page="customers/Fabrikam/customer.md", kind="duplicate", entry="- x")]
    text = write(brain_root, actions=dup, new_pages=[]).read_text(encoding="utf-8")
    assert "- `c.md` to customers/Fabrikam/customer.md (already on the page)" in text


def test_a_page_the_merge_created_is_listed_as_a_new_page(brain_root):
    act = MergeAction(finding="2026-11-24-091500-chat-pilot.md", page="decisions/pilot-first.md", kind="page", created=True)
    note = write(brain_root, actions=[act], new_pages=["decisions/pilot-first.md"]).read_text(encoding="utf-8")
    assert "- `2026-11-24-091500-chat-pilot.md` to decisions/pilot-first.md (new page)" in note
    assert "### New pages (1)\n- decisions/pilot-first.md" in note
