"""Findings for declared types: curated folders merge and grow new pages; generated pages only hold findings."""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from manifold_declare import declared
from manifold_inbox import write_finding
from manifold_merge import classify, curated_home, known_customers, merge_inbox
from manifold_pages import Page, parse_page, render_page
from manifold_undo import UndoError, undo

ET = ZoneInfo("America/New_York")
T1 = datetime(2026, 11, 24, 9, 15, tzinfo=ET)
T2 = datetime(2026, 11, 24, 10, 30, tzinfo=ET)
RUN = datetime(2026, 11, 25, 3, 30, tzinfo=ET)
TYPES = declared({"sources": {"venues": {"kind": "csv", "path": "/data/venues.csv"}},
                  "types": {"decision": {"folder": "decisions"}, "risk": {"folder": "risks", "scope": "customer"},
                            "venue": {"source": "venues", "folder": "venues", "id": "venue_id"}}}).types
DECISION = "decisions/move-the-cutover.md"
RISK = "customers/Fabrikam/risks/late-data.md"


@pytest.fixture
def root(brain_root):
    for rel, fm in (("customers/Fabrikam/customer.md", {"type": "customer", "customer": "Fabrikam"}),
                    (DECISION, {"type": "decision", "customer": "_general"}),
                    (RISK, {"type": "risk", "customer": "Fabrikam"}),
                    ("venues/hall-1.md", {"type": "venue", "customer": "_general", "generated": "true"})):
        p = brain_root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_page(Page(fm={"status": "unverified", **fm}, title=p.stem, truth="- as written by hand",
                                      timeline=["- 2026-11-01 08:00: created (source: by hand)"])), encoding="utf-8")
    return brain_root


def finding(root, page, text="Finance signs off first.", customer="_general", now=T1, **kw):
    return write_finding(root, text=text, source="call 2026-11-24", page=page, customer=customer, now=now, **kw)


def page(root, rel):
    return parse_page((root / rel).read_text(encoding="utf-8"))


def names(folder):
    """What is on disk, letter for letter. Path.exists() cannot tell Risks from risks on Windows or macOS, and a
    page id can, so the tests on letter case read the folder's own listing."""
    return sorted(p.name for p in folder.iterdir())


def test_curated_home_names_the_type_whose_folder_holds_the_page():
    assert curated_home("decisions/x.md", TYPES) == "decision" and curated_home("Decisions/x.md", TYPES) == "decision"
    assert curated_home("customers/Fabrikam/risks/x.md", TYPES) == "risk"
    for other in ("decisions/sub/x.md", "risks/x.md", "customers/Fabrikam/decisions/x.md", "venues/hall-1.md",
                  "customers/Fabrikam/risks/sub/x.md", "notes/_general/x.md"):
        assert curated_home(other, TYPES) is None, other
    assert curated_home("decisions/x.md", None) is None and curated_home("decisions/x.md", {}) is None


def test_a_finding_appends_to_an_existing_general_curated_page(root):
    f = finding(root, DECISION)
    rep = merge_inbox(root, types=TYPES)
    assert rep.merged == [f.name] and rep.held == [] and rep.new_pages == []
    got = page(root, DECISION)
    assert got.timeline[0] == "- 2026-11-24 09:15: Finance signs off first. (source: call 2026-11-24)" and len(got.timeline) == 2
    assert got.truth == "- as written by hand" and rep.actions[0].kind == "timeline"


def test_a_finding_appends_to_an_existing_customer_scoped_curated_page(root):
    f = finding(root, RISK, text="The export is two days late.", customer="Fabrikam")
    rep = merge_inbox(root, types=TYPES)
    assert rep.merged == [f.name] and "The export is two days late." in page(root, RISK).timeline[0]


def test_a_finding_for_a_page_that_is_not_there_creates_it_titled_from_the_finding(root):
    f = finding(root, "decisions/keep-the-old-portal.md", text="Keep the old portal until March.\nThe new one is not ready.",
                title="Keep the old portal")
    rep = merge_inbox(root, types=TYPES)
    assert rep.merged == [f.name] and rep.new_pages == ["decisions/keep-the-old-portal.md"] and rep.errors == []
    got = page(root, "decisions/keep-the-old-portal.md")
    assert got.title == "Keep the old portal" and got.fm["type"] == "decision" and got.fm["customer"] == "_general"
    assert got.fm["status"] == "unverified" and got.fm["last_active"] == "2026-11-24 09:15 ET"
    assert got.truth == "Keep the old portal until March.\nThe new one is not ready."
    assert got.timeline == ["- 2026-11-24 09:15: created (source: call 2026-11-24)"]
    (action,) = rep.actions
    assert (action.kind, action.created, action.page) == ("page", True, "decisions/keep-the-old-portal.md")
    assert not f.exists() and (root / "inbox" / "_archive" / f.name).exists()


def test_a_customer_scoped_page_is_created_under_a_known_customer(root):
    f = finding(root, "customers/fabrikam/Risks/no-sponsor.md", text="No sponsor is named yet.", customer="fabrikam",
                level="external lead")
    rep = merge_inbox(root, types=TYPES)
    assert rep.merged == [f.name] and rep.new_pages == ["customers/Fabrikam/risks/no-sponsor.md"]
    assert rep.actions[0].page == "customers/Fabrikam/risks/no-sponsor.md"
    got = page(root, "customers/Fabrikam/risks/no-sponsor.md")
    assert got.fm["type"] == "risk" and got.fm["customer"] == "Fabrikam" and got.fm["status"] == "external lead"
    assert got.title == "No sponsor is named yet."
    assert names(root / "customers") == ["Fabrikam"]                     # no second customer beside the first
    assert names(root / "customers" / "Fabrikam") == ["customer.md", "risks"]
    assert names(root / "customers" / "Fabrikam" / "risks") == ["late-data.md", "no-sponsor.md"]


def test_a_new_page_goes_in_the_folder_as_declared_whatever_case_the_finding_used(root):
    f = finding(root, "Decisions/new.md", text="Start in March.")
    rep = merge_inbox(root, types=TYPES)
    assert rep.merged == [f.name] and rep.new_pages == ["decisions/new.md"] and rep.actions[0].page == "decisions/new.md"
    assert [n for n in names(root) if n.casefold() == "decisions"] == ["decisions"]      # no second folder
    assert names(root / "decisions") == ["move-the-cutover.md", "new.md"]


def test_the_first_page_of_a_type_makes_the_folder_as_declared(brain_root):
    f = finding(brain_root, "DECISIONS/first.md", text="Start in March.")
    rep = merge_inbox(brain_root, types=TYPES)
    assert rep.merged == [f.name] and rep.new_pages == ["decisions/first.md"]
    assert "decisions" in names(brain_root) and "DECISIONS" not in names(brain_root)


def test_a_customer_known_only_by_the_map_gets_the_spelling_the_map_uses(root, tmp_path):
    mp = tmp_path / "customer-map.json"
    mp.write_text(json.dumps({"customers": {"Northwind Traders": {}}}), encoding="utf-8")
    f = finding(root, "customers/northwind traders/risks/late-invoice.md", text="The invoice is late.",
                customer="northwind traders")
    rep = merge_inbox(root, map_path=mp, types=TYPES)
    assert rep.merged == [f.name] and rep.new_pages == ["customers/Northwind Traders/risks/late-invoice.md"]
    assert page(root, "customers/Northwind Traders/risks/late-invoice.md").fm["customer"] == "Northwind Traders"
    assert names(root / "customers") == ["Fabrikam", "Northwind Traders"]


def test_a_finding_that_spells_an_existing_page_in_another_case_appends_to_that_page(root):
    a = finding(root, "Decisions/Move-The-Cutover.md", text="Finance signs off first.", now=T1)
    b = finding(root, "customers/FABRIKAM/Risks/Late-Data.md", text="The export is two days late.", customer="Fabrikam",
                now=T2)
    rep = merge_inbox(root, types=TYPES)
    assert rep.merged == sorted([a.name, b.name]) and rep.new_pages == [] and rep.held == []
    assert {x.finding: (x.page, x.kind) for x in rep.actions} == {a.name: (DECISION, "timeline"), b.name: (RISK, "timeline")}
    assert "Finance signs off first." in page(root, DECISION).timeline[0]
    assert "The export is two days late." in page(root, RISK).timeline[0]
    assert names(root / "decisions") == ["move-the-cutover.md"]          # no second page beside the first
    assert names(root / "customers" / "Fabrikam" / "risks") == ["late-data.md"]


def test_two_spellings_of_one_new_page_in_one_run_make_one_page(root):
    a = finding(root, "decisions/Pilot-First.md", text="Pilot with one team first.", title="Pilot first", now=T1)
    b = finding(root, "Decisions/pilot-first.md", text="The pilot team is finance.", now=T2)
    rep = merge_inbox(root, types=TYPES)
    assert rep.merged == sorted([a.name, b.name]) and rep.new_pages == ["decisions/Pilot-First.md"] and rep.errors == []
    assert {x.finding: (x.page, x.kind) for x in rep.actions} == {a.name: ("decisions/Pilot-First.md", "page"),
                                                                  b.name: ("decisions/Pilot-First.md", "timeline")}
    assert names(root / "decisions") == ["Pilot-First.md", "move-the-cutover.md"]
    assert len(page(root, "decisions/Pilot-First.md").timeline) == 2


def test_the_customer_checks_still_hold_for_a_new_curated_page(root):
    held = {}
    for name, (pg, cust, kw) in {
            "unknown": ("customers/Adatum/risks/x.md", "Adatum", {}),
            "mismatch": ("customers/Fabrikam/risks/y.md", "Contoso Ltd", {}),
            "general": ("decisions/z.md", "Fabrikam", {}),
            "based_on": ("decisions/w.md", "_general", {"based_on": "abcdef123456"}),
            "bad name": ("decisions/what: now?.md", "_general", {})}.items():
        held[name] = finding(root, pg, customer=cust, title=name, **kw).name
    rep = merge_inbox(root, types=TYPES)
    why = {h.name: h.reason for h in rep.held}
    assert rep.merged == [] and rep.new_pages == []
    assert why[held["unknown"]] == "unknown customer: Adatum"
    assert why[held["mismatch"]] == "customer mismatch: finding Contoso Ltd, page Fabrikam"
    assert why[held["general"]] == "customer mismatch: finding Fabrikam, page _general"
    assert why[held["based_on"]].startswith("target page does not exist: decisions/w.md")
    assert why[held["bad name"]].startswith("malformed: bad page name")
    assert not (root / "customers" / "Adatum").exists() and not (root / "decisions" / "z.md").exists()


def test_a_deliberate_cross_customer_finding_may_create_the_page(root):
    f = finding(root, "customers/Fabrikam/risks/shared-vendor.md", customer="_general", cross_customer=True)
    rep = merge_inbox(root, types=TYPES)
    assert rep.merged == [f.name] and page(root, "customers/Fabrikam/risks/shared-vendor.md").fm["customer"] == "Fabrikam"


def test_two_findings_for_one_new_page_make_the_page_then_a_timeline_line(root):
    a = finding(root, "decisions/pilot-first.md", text="Pilot with one team first.", title="Pilot first", now=T1)
    b = finding(root, "decisions/pilot-first.md", text="The pilot team is finance.", now=T2)
    rep = merge_inbox(root, types=TYPES)
    got = page(root, "decisions/pilot-first.md")
    assert rep.merged == sorted([a.name, b.name]) and rep.new_pages == ["decisions/pilot-first.md"]
    assert got.title == "Pilot first" and got.truth == "Pilot with one team first."
    assert got.timeline == ["- 2026-11-24 10:30: The pilot team is finance. (source: call 2026-11-24)",
                            "- 2026-11-24 09:15: created (source: call 2026-11-24)"]
    assert sorted((x.finding, x.kind) for x in rep.actions) == sorted([(a.name, "page"), (b.name, "timeline")])


def test_a_dry_run_creates_nothing(root):
    f = finding(root, "decisions/later.md")
    rep = merge_inbox(root, types=TYPES, dry_run=True)
    assert rep.merged == [f.name] and f.exists() and not (root / "decisions" / "later.md").exists()


def test_without_the_declared_types_the_folder_is_not_mergeable(root):
    f = finding(root, DECISION)
    rep = merge_inbox(root)
    assert rep.merged == [] and rep.held[0].reason == "not a mergeable area: " + DECISION and f.exists()


def test_a_finding_for_a_generated_page_is_held_and_stays_in_the_inbox(root):
    before = (root / "venues" / "hall-1.md").read_bytes()
    f = finding(root, "venues/hall-1.md", text="The hall is closed in August.")
    g = finding(root, "venues/new-hall.md", text="There is a new hall.")
    rep = merge_inbox(root, types=TYPES)
    assert rep.merged == [] and f.exists() and g.exists()
    assert {h.name: h.reason for h in rep.held} == {f.name: "not a mergeable area: venues/hall-1.md",
                                                    g.name: "not a mergeable area: venues/new-hall.md"}
    assert (root / "venues" / "hall-1.md").read_bytes() == before and not (root / "venues" / "new-hall.md").exists()


def test_classify_passes_the_type_a_new_page_becomes(root):
    known = known_customers(root, None)
    made = classify(finding(root, "decisions/fresh.md"), root, known, TYPES)
    there = classify(finding(root, DECISION, now=T2), root, known, TYPES)
    assert made.creates == "decision" and there.creates == ""
    respelled = classify(finding(root, "customers/fabrikam/Risks/x.md", customer="Fabrikam", now=RUN), root, known, TYPES)
    assert (respelled.page, respelled.creates) == ("customers/Fabrikam/risks/x.md", "risk")


def test_undo_removes_a_page_the_merge_created(root, tmp_path):
    state = tmp_path / "state"
    f = finding(root, "decisions/pilot-first.md", text="Pilot with one team first.", title="Pilot first")
    merge_inbox(root, types=TYPES, state_dir=state, now=RUN)
    assert (root / "decisions" / "pilot-first.md").exists()
    msg = undo(root, state, f.name)
    assert "removed the page decisions/pilot-first.md" in msg
    assert not (root / "decisions" / "pilot-first.md").exists() and f.exists()


def test_undo_leaves_a_created_page_that_has_changed_since(root, tmp_path):
    state = tmp_path / "state"
    f = finding(root, "decisions/pilot-first.md", text="Pilot with one team first.")
    merge_inbox(root, types=TYPES, state_dir=state, now=RUN)
    p = root / "decisions" / "pilot-first.md"
    p.write_text(p.read_text(encoding="utf-8").replace("one team", "two teams"), encoding="utf-8")
    with pytest.raises(UndoError, match="the page decisions/pilot-first.md has changed since the merge created it"):
        undo(root, state, f.name)
    assert p.exists()


def test_a_curated_page_that_vanishes_after_classify_is_not_recreated_and_the_finding_stays(root, monkeypatch):
    import manifold_merge
    real = manifold_merge.classify

    def classify_then_lose_the_page(f, *a, **kw):
        got = real(f, *a, **kw)
        (root / DECISION).unlink()
        return got

    monkeypatch.setattr(manifold_merge, "classify", classify_then_lose_the_page)
    f = finding(root, DECISION)
    rep = merge_inbox(root, types=TYPES)
    assert rep.merged == [] and rep.new_pages == [] and f.exists()
    assert [e.split(":")[0] for e in rep.errors] == [DECISION] and "FileNotFoundError" in rep.errors[0]
    assert "move-the-cutover.md" not in names(root / "decisions")
