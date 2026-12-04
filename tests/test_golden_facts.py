from fixtures.golden_facts import facts
from manifold_pages import Page, render_page


def page(truth):
    return render_page(Page(fm={"type": "kit", "status": "unverified", "customer": "_general", "aliases": ["A", "B"]},
                            title="Trail Kit", truth=truth, timeline=["- 2026-01-12 00:00: generated (source: x)"]))


def test_fields_are_read_from_every_section_but_the_last():
    got = facts(page("> Generated.\n\n### One\n**size:** large\n\n**steps:** \n- Pack\n- Go\n\n"
                     "### Two\n**state:** ready\n\n### Linked from\n- [A](../a/a.md) (Contoso Ltd, 3 hours)"))
    assert got["fields"] == {"size": "large", "steps": "- Pack\n- Go", "state": "ready"}
    assert got["backlinks"] == ["- [A](../a/a.md) (Contoso Ltd, 3 hours)"]
    assert got["title"] == "Trail Kit" and got["fm"]["aliases"] == ["A", "B"]
    assert got["timeline"] == ["- 2026-01-12 00:00: generated (source: x)"]


def test_a_page_that_names_no_linking_page_has_no_backlinks():
    assert facts(page("### Fields\n**size:** large\n\n### Linked from\nNone recorded yet."))["backlinks"] == []
