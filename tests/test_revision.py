import importlib.util
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from manifold_inbox import read_finding, write_finding
from manifold_merge import merge_inbox
from manifold_pages import Page, add_timeline, parse_page, render_page, revision

ET = ZoneInfo("America/New_York")
T1 = datetime(2026, 11, 24, 9, 15, 0, tzinfo=ET)
T2 = datetime(2026, 11, 24, 10, 30, 0, tzinfo=ET)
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
def mcp(root, tmp_path):
    spec = importlib.util.spec_from_file_location(
        "brain_mcp_revision_test", str(Path(__file__).resolve().parent.parent / "bin" / "brain-mcp.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.DB = tmp_path / "index.db"
    return mod


def _page(root):
    return parse_page((root / FABRIKAM).read_text(encoding="utf-8"))


def _rev(root):
    return revision(_page(root))


def _set_truth(root, truth):
    page = _page(root)
    page.truth = truth
    (root / FABRIKAM).write_text(render_page(page), encoding="utf-8")


def _held(root):
    p = root / "inbox" / "_held.md"
    return p.read_text(encoding="utf-8") if p.exists() else ""


def test_revision_is_the_truth_and_ignores_the_timeline(root):
    page = _page(root)
    rev = revision(page)
    assert len(rev) == 12 and all(c in "0123456789abcdef" for c in rev)
    assert revision(add_timeline(page, "- 2026-11-24 09:15: a new line (source: s)")) == rev
    page.truth = "- Start: February."
    assert revision(page) != rev


def test_get_shows_the_revision(mcp, root):
    assert mcp.tool_get({"id": FABRIKAM}).split("\n")[2] == "revision: %s" % _rev(root)


def test_a_finding_based_on_the_current_revision_merges(root):
    write_finding(root, text="Kickoff booked.", source="call", page=FABRIKAM, customer="Fabrikam", now=T1,
                  based_on=_rev(root))
    rep = merge_inbox(root)
    assert len(rep.merged) == 1 and rep.held == [] and "Kickoff booked." in _page(root).timeline[0]


def test_a_finding_based_on_an_old_revision_is_held_with_the_reason(root):
    old = _rev(root)
    f = write_finding(root, text="Kickoff booked.", source="call", page=FABRIKAM, customer="Fabrikam", now=T1,
                      based_on=old)
    _set_truth(root, "- Start: February.")
    rep = merge_inbox(root)
    assert rep.merged == [] and f.exists()
    assert "page changed since revision %s" % old in rep.held[0].reason and _rev(root) in rep.held[0].reason
    assert "page changed since revision" in _held(root)


def test_a_timeline_only_change_does_not_hold_the_next_finding(root):
    rev = _rev(root)
    write_finding(root, text="First.", source="s", page=FABRIKAM, customer="Fabrikam", now=T1, based_on=rev)
    merge_inbox(root)
    write_finding(root, text="Second.", source="s", page=FABRIKAM, customer="Fabrikam", now=T2, based_on=rev)
    rep = merge_inbox(root)
    assert len(rep.merged) == 1 and rep.held == []


def test_a_finding_with_no_revision_is_never_held_for_it(root):
    write_finding(root, text="Kickoff booked.", source="call", page=FABRIKAM, customer="Fabrikam", now=T1)
    _set_truth(root, "- Start: February.")
    assert len(merge_inbox(root).merged) == 1


def test_customer_mismatch_is_still_held(root):
    write_finding(root, text="An Adatum fact.", source="s", page=FABRIKAM, customer="Adatum", now=T1)
    rep = merge_inbox(root)
    assert rep.merged == [] and "customer mismatch: finding Adatum, page Fabrikam" in rep.held[0].reason


def test_a_deliberate_cross_customer_finding_is_accepted(root):
    f = write_finding(root, text="Adatum used the same plan.", source="s", page=FABRIKAM, customer="Adatum", now=T1,
                      cross_customer=True)
    assert "cross_customer: deliberate" in f.read_text(encoding="utf-8")
    rep = merge_inbox(root)
    assert rep.merged == [f.name] and rep.held == [] and "Adatum used the same plan." in _page(root).timeline[0]


def test_the_flag_does_not_excuse_a_page_filed_in_the_wrong_folder(root):
    page = _page(root)
    page.fm["customer"] = "_general"                              # frontmatter disagrees with the folder
    (root / FABRIKAM).write_text(render_page(page), encoding="utf-8")
    write_finding(root, text="x", source="s", page=FABRIKAM, customer="Adatum", now=T1, cross_customer=True)
    rep = merge_inbox(root)
    assert rep.merged == [] and "customer mismatch: page folder" in rep.held[0].reason


def test_an_external_lead_keeps_its_level_through_the_merge(root):
    write_finding(root, text="Fabrikam may move the start.", source="Work IQ answer", page=FABRIKAM,
                  customer="Fabrikam", now=T1, level="external lead")
    n = write_finding(root, text="A lead about budgets.", source="Work IQ answer", title="Budget lead", now=T2,
                      level="external lead")
    assert read_finding(n, root).status == "external lead"
    merge_inbox(root)
    assert _page(root).timeline[0].endswith("(source: external lead, Work IQ answer)")
    note = parse_page((root / "notes" / "_general" / "2026-11-24 Budget lead.md").read_text(encoding="utf-8"))
    assert note.fm["status"] == "external lead" and "external lead, Work IQ answer" in note.timeline[0]


def test_a_finding_cannot_declare_itself_verified(root):
    f = write_finding(root, text="x", source="s", now=T1, level="verified")
    assert "status: unverified" in f.read_text(encoding="utf-8") and read_finding(f, root).status == "unverified"


def test_remember_passes_the_level_the_revision_and_the_flag(mcp, root):
    out = mcp.tool_remember({"text": "Adatum used the same plan.", "customer": "Adatum", "page": FABRIKAM,
                             "level": "external lead", "based_on": "abc123abc123", "cross_customer": True})
    assert "level: external lead" in out
    f = read_finding(next((root / "inbox").glob("*.md")), root)
    assert (f.status, f.based_on, f.cross_customer) == ("external lead", "abc123abc123", True)


def test_append_timeline_passes_the_revision(mcp, root):
    mcp.tool_append_timeline({"id": FABRIKAM, "entry": "Signed contract", "based_on": _rev(root)})
    f = read_finding(next((root / "inbox").glob("*.md")), root)
    assert f.based_on == _rev(root) and f.cross_customer is False


def test_the_tool_schemas_name_the_new_arguments(mcp):
    remember = mcp.TOOLS["remember"][1]["inputSchema"]["properties"]
    assert {"level", "based_on", "cross_customer"} <= set(remember)
    assert remember["level"]["enum"] == ["unverified", "external lead"]
    assert "based_on" in mcp.TOOLS["append_timeline"][1]["inputSchema"]["properties"]


def test_get_revision_covers_a_page_longer_than_the_read_cut(mcp, root):
    _set_truth(root, "- Start: January.\n" + "- filler line.\n" * 6000 + "- Tail fact.")
    assert (root / FABRIKAM).stat().st_size > 60000
    assert mcp.tool_get({"id": FABRIKAM}).split("\n")[2] == "revision: %s" % _rev(root)


def test_get_reads_a_page_that_is_not_utf8_the_way_the_merge_does(mcp, root):
    page = _page(root)
    page.truth = "- Start: January, at the café – confirmed."
    (root / FABRIKAM).write_bytes(render_page(page).encode("cp1252"))   # a page saved by an older Windows editor
    rev = mcp.tool_get({"id": FABRIKAM}).split("\n")[2][len("revision: "):]
    assert rev == revision(page)
    write_finding(root, text="Kickoff booked.", source="call", page=FABRIKAM, customer="Fabrikam", now=T1, based_on=rev)
    rep = merge_inbox(root)
    assert len(rep.merged) == 1 and rep.held == []


def test_get_shows_a_page_saved_with_windows_line_endings_without_carriage_returns(mcp, root):
    text = (root / FABRIKAM).read_text(encoding="utf-8")
    (root / FABRIKAM).write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
    out = mcp.tool_get({"id": FABRIKAM})
    assert "\r" not in out and "- Start: January." in out.split("\n")
    assert out.split("\n")[2] == "revision: %s" % _rev(root)
