import importlib.util
from pathlib import Path

import pytest

import manifold_links as links
from manifold_pages import Page, render_page


@pytest.fixture
def mcp(brain_root, tmp_path):
    spec = importlib.util.spec_from_file_location(
        "brain_mcp_links_test", str(Path(__file__).resolve().parent.parent / "bin" / "brain-mcp.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.DB = tmp_path / "index.db"
    return mod


def page(root, rel, title, truth, customer="_general", timeline=()):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(render_page(Page(fm={"type": "note", "status": "unverified", "customer": customer}, title=title,
                                  truth=truth, timeline=list(timeline))), encoding="utf-8")
    return p


FAB = "customers/Fabrikam Inc/customer.md"
PATTERN = "patterns/phased-rollout.md"
NOTE = "notes/Contoso Ltd/2026-01-12 Finance cutover.md"


def test_targets_are_page_ids_whatever_the_spelling():
    body = ("See [[people/jordan-lee]] and [[customers/Contoso Ltd/customer.md|the customer]] "
            "and [[brain\\patterns\\Phased-Rollout]].")
    assert links.extract_links(body) == ["people/jordan-lee.md", "customers/contoso ltd/customer.md",
                                         "patterns/phased-rollout.md"]


def test_links_inside_code_are_not_links():
    assert links.extract_links("`[[not/a/link]]`\n```\n[[also/not]]\n```\n[[real/one]]") == ["real/one.md"]


def test_bad_and_repeated_targets_are_dropped():
    assert links.extract_links("[[../outside]] [[ ]] [[a/b]] [[a/b]]") == ["a/b.md"]


def test_get_lists_the_pages_that_link_here(mcp, brain_root):
    page(brain_root, PATTERN, "Phased rollout", "- Move one department first.")
    page(brain_root, FAB, "Fabrikam Inc", "- Approach: [[patterns/phased-rollout]].", customer="Fabrikam Inc")
    out = mcp.tool_get({"id": PATTERN})
    assert "## Linked from\n- Fabrikam Inc (customers/Fabrikam Inc/customer.md)" in out
    assert "## Linked from" not in mcp.tool_get({"id": FAB})


def test_links_cross_customers_with_no_hold(mcp, brain_root):
    page(brain_root, NOTE, "Finance cutover", "- Finance cutover follows quarter close.", customer="Contoso Ltd")
    page(brain_root, FAB, "Fabrikam Inc", "- Same plan as [[notes/Contoso Ltd/2026-01-12 Finance cutover]].",
         customer="Fabrikam Inc")
    mcp.reindex()
    assert mcp.linked_from(NOTE) == [(FAB, "Fabrikam Inc")]
    assert mcp.unresolved_links() == []


def test_a_link_in_a_timeline_line_counts(mcp, brain_root):
    page(brain_root, PATTERN, "Phased rollout", "- Move one department first.")
    page(brain_root, "documents/fabrikam-plan-ab12cd.md", "Fabrikam plan", "- Kind: document", customer="Fabrikam Inc",
         timeline=["- 2026-01-20 09:00: built from [[patterns/phased-rollout]] (source: the owner)"])
    mcp.reindex()
    assert mcp.linked_from(PATTERN) == [("documents/fabrikam-plan-ab12cd.md", "Fabrikam plan")]


def test_an_unresolved_link_is_listed_and_resolves_once_its_page_exists(mcp, brain_root):
    page(brain_root, FAB, "Fabrikam Inc", "- Sponsor: [[people/sam-doe]].", customer="Fabrikam Inc")
    mcp.reindex()
    assert mcp.unresolved_links() == [(FAB, "people/sam-doe.md")]
    page(brain_root, "people/sam-doe.md", "Sam Doe", "- Role: sponsor.")
    assert mcp.linked_from("people/sam-doe.md") == []            # not indexed yet
    mcp.reindex()
    assert mcp.unresolved_links() == [] and mcp.linked_from("people/sam-doe.md") == [(FAB, "Fabrikam Inc")]


def test_links_are_not_collected_from_the_inbox_or_run_reports(mcp, brain_root):
    for rel in ("inbox/2026-01-12-100000-chat-x.md", "ops/morning/2026-01-12.md"):
        page(brain_root, rel, "X", "- See [[people/nobody]].")
    mcp.reindex()
    assert mcp.unresolved_links() == []


def test_removing_a_page_removes_its_links(mcp, brain_root):
    page(brain_root, PATTERN, "Phased rollout", "- Move one department first.")
    src = page(brain_root, FAB, "Fabrikam Inc", "- Approach: [[patterns/phased-rollout]].", customer="Fabrikam Inc")
    mcp.reindex()
    assert mcp.linked_from(PATTERN)
    src.unlink()
    mcp.reindex()
    assert mcp.linked_from(PATTERN) == []


def test_an_index_from_before_links_is_read_again_once(mcp, brain_root):
    page(brain_root, PATTERN, "Phased rollout", "- Move one department first.")
    page(brain_root, FAB, "Fabrikam Inc", "- Approach: [[patterns/phased-rollout]].", customer="Fabrikam Inc")
    mcp.reindex()
    c = mcp.db()
    c.execute("DELETE FROM links")
    c.execute("DELETE FROM meta")
    c.commit()
    c.close()
    assert mcp.linked_from(PATTERN) == []
    assert mcp.reindex() == 2                                    # nothing changed on disk, yet both pages are read
    assert mcp.linked_from(PATTERN) == [(FAB, "Fabrikam Inc")]
    assert mcp.reindex() == 0
