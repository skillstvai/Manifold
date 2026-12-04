"""Offering and problem, the two declarations that ship, run through the types stage like any other type."""
import json
from pathlib import Path

import openpyxl
import pytest

import manifold_config as mc
import manifold_declare
import manifold_types
from fixtures.make_catalog import make_catalog, write_engagement
from manifold_pages import load_config, parse_page

try:
    LIVE_CFG = load_config()
    LIVE = Path(LIVE_CFG["catalog_path"])
except Exception:
    LIVE_CFG = {}
    LIVE = Path("/nonexistent")


@pytest.fixture
def run(tmp_path, monkeypatch):
    """run(workbook, **config keys) -> {type name: its report}; pages go to tmp_path/brain."""
    def go(book, **extra):
        cfg = {"brain_dir": str(tmp_path / "brain"), "owner_name": "Avery Stone", "timezone": "America/Chicago",
               "state_dir": str(tmp_path / "state"), "catalog_path": str(book)}
        cfg.update(extra)
        path = tmp_path / "catalog config.json"
        path.write_text(json.dumps(cfg), encoding="utf-8")
        monkeypatch.setenv("MANIFOLD_CONFIG", str(path))
        return {r.name: r for r in manifold_types.run_types(tmp_path / "brain", mc.load_config())}
    return go


def text(tmp_path, rel="offerings/starter-review.md"):
    return (tmp_path / "brain" / rel).read_text(encoding="utf-8")


def test_the_catalog_gives_two_offering_pages_and_a_problem_page(tmp_path, run):
    reps = run(make_catalog(tmp_path))
    assert reps["offering"].written == ["offerings/starter-review.md", "offerings/planning-workshop.md"]
    assert reps["problem"].written == ["problems/pilots-stall.md"]
    assert not reps["offering"].warnings and not reps["problem"].warnings


def test_multiline_values_and_links(tmp_path, run):
    run(make_catalog(tmp_path))
    page = text(tmp_path)
    assert "**how_it_works:** \n- Assess\n- Align" in page
    assert "[planning-workshop](../offerings/planning-workshop.md)" in page
    assert "[pilots-stall](../problems/pilots-stall.md)" in page
    assert "**start_offer_ids:** [starter-review](../offerings/starter-review.md)" in text(tmp_path, "problems/pilots-stall.md")


def test_every_proof_statement_is_listed_under_one_label(tmp_path, run):
    run(make_catalog(tmp_path, proof=("p-ok", "p-two")))
    assert "**proof:**\n- p-ok statement\n- p-two statement\n" in text(tmp_path)
    assert "proof_ids" not in text(tmp_path)


def test_a_proof_id_with_no_row_says_so(tmp_path, run):
    book = make_catalog(tmp_path)
    wb = openpyxl.load_workbook(book)
    wb["Offers"]["J2"] = "p-ok; p-lost"
    wb.save(book)
    run(book)
    assert "**proof:**\n- p-ok statement\n- p-lost (row not found in Proof)" in text(tmp_path)


def test_generating_twice_writes_nothing_the_second_time(tmp_path, run):
    book = make_catalog(tmp_path)
    first, second = run(book), run(book)
    assert len(first["offering"].written) == 2 and second["offering"].written == [] and second["offering"].unchanged == 2
    assert second["problem"].written == [] and second["problem"].unchanged == 1


def test_an_offer_gone_from_the_catalog_is_retired(tmp_path, run):
    run(make_catalog(tmp_path))
    reps = run(make_catalog(tmp_path, drop_offer="starter-review"))
    assert reps["offering"].retired == ["offerings/starter-review.md"]
    assert "This page is no longer in Offer Catalog.xlsx" in text(tmp_path)
    assert parse_page(text(tmp_path)).fm["status"] == "retired"


def test_an_engagement_that_names_an_offer_is_listed_with_its_customer_and_hours(tmp_path, run):
    write_engagement(tmp_path / "brain", "Fabrikam", "portal-discovery", offers=["starter-review"], hours="120")
    write_engagement(tmp_path / "brain", "Contoso Ltd", "intranet", offers=["starter-review"])
    run(make_catalog(tmp_path))
    listed = text(tmp_path).split("### Linked from\n")[1]
    assert listed.startswith("- [Contoso Ltd intranet](../customers/Contoso Ltd/engagements/intranet.md) (Contoso Ltd)\n"
                             "- [Fabrikam portal-discovery](../customers/Fabrikam/engagements/portal-discovery.md) "
                             "(Fabrikam, 120 hours)\n")


def test_a_row_without_an_id_is_skipped_with_a_warning(tmp_path, run):
    reps = run(make_catalog(tmp_path, blank_id_row=True))
    assert reps["offering"].warnings == ["1 row(s) with no offer_id were skipped"] and len(reps["offering"].written) == 2


def test_a_reviewed_row_gives_a_verified_page(tmp_path, run):
    run(make_catalog(tmp_path, status="Reviewed"))
    fm = parse_page(text(tmp_path)).fm
    assert fm["status"] == "verified" and fm["generated"] == "true" and fm["offer_id"] == "starter-review"
    assert fm["review_status"] == "Reviewed" and fm["group"] == "Advisory" and fm["aliases"] == ["Starter Review", "Starter"]
    assert parse_page(text(tmp_path, "offerings/planning-workshop.md")).fm["status"] == "unverified"


def test_a_problem_page_is_titled_from_its_id(tmp_path, run):
    run(make_catalog(tmp_path))
    page = parse_page(text(tmp_path, "problems/pilots-stall.md"))
    assert page.title == "Pilots stall" and page.fm["aliases"] == ["Pilots stall", "pilots-stall"]
    assert page.fm["type"] == "problem" and "**problem_id:** pilots-stall" in page.truth


@pytest.mark.skipif(not LIVE.exists(), reason="live catalog not synced")
def test_live_catalog_smoke(tmp_path):
    reps = {r.name: r for r in manifold_types.run_types(tmp_path, LIVE_CFG)}
    assert [p for p in reps["offering"].written if p.startswith("offerings/")] and not reps["offering"].skipped


def test_a_missing_offers_sheet_retires_nothing(tmp_path, run):
    run(make_catalog(tmp_path))
    book = make_catalog(tmp_path)
    wb = openpyxl.load_workbook(book)
    del wb["Offers"]
    wb.save(book)
    reps = run(book)
    assert reps["offering"].skipped == "SourceError: sheet Offers is missing from Offer Catalog.xlsx"
    assert reps["offering"].retired == [] and parse_page(text(tmp_path)).fm["status"] != "retired"
    assert reps["problem"].skipped == "" and reps["problem"].unchanged == 1


def test_retiring_most_of_the_offerings_at_once_is_refused(tmp_path, run):
    root = tmp_path / "brain"
    for i in range(10):
        p = root / "offerings" / f"o{i}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("---\ntype: offering\nstatus: unverified\ncustomer: _general\ngenerated: true\noffer_id: o%d\n---\n\n"
                     "# O\n\n## Current truth\nx\n\n<!-- timeline -->\n## Timeline\nAppend-only. Newest entry on top.\n" % i)
    reps = run(make_catalog(tmp_path))
    assert reps["offering"].retired == []
    assert reps["offering"].warnings == ["refused to retire 10 of 12 pages in one run; check Offer Catalog.xlsx"]


def test_a_catalog_from_before_v1_2_still_reads_and_nothing_is_classified(tmp_path, run):
    """The owner's own workbook keeps its old sheet and columns for a while. They are data like any other now."""
    from openpyxl.styles import PatternFill
    book = make_catalog(tmp_path)
    wb = openpyxl.load_workbook(book)
    offers = wb["Offers"]
    for c in offers[1]:
        c.fill = PatternFill("solid", fgColor="00595959")              # a header fill means nothing
    offers.cell(row=1, column=13, value="restricted")
    offers.cell(row=2, column=13, value="partner terms")
    wb["Proof"].cell(row=1, column=3, value="approved_for_customer")
    wb["Proof"].cell(row=2, column=3, value="no")
    wb.create_sheet("Restricted").append(["offer_id", "note"])
    wb["Restricted"].append(["planning-workshop", "partner terms"])
    wb.save(book)
    reps = run(book, catalog_map={"restricted_tag": "partner-only"})
    assert not reps["offering"].warnings and not reps["offering"].skipped
    for rel in ("offerings/starter-review.md", "offerings/planning-workshop.md"):
        page = parse_page(text(tmp_path, rel))
        assert "sensitivity" not in page.fm, rel
        assert [ln for ln in page.truth.split("\n") if ln.startswith("### ")] == ["### Fields", "### Review status",
                                                                                 "### Linked from"], rel
    page = text(tmp_path)
    assert "**restricted:** partner terms" in page                      # a column like any other
    assert "**proof:**\n- p-ok statement\n" in page and "cleared" not in page


def test_catalog_map_still_renames_a_sheet_and_a_column(tmp_path, run):
    book = make_catalog(tmp_path)
    wb = openpyxl.load_workbook(book)
    wb["Offers"].title = "Services"
    for c in wb["Services"][1]:
        if c.value == "group":
            c.value = "team"
    wb.save(book)
    reps = run(book, catalog_map={"sheets": {"offers": "Services"}, "columns": {"group": "team"}})
    assert len(reps["offering"].written) == 2
    fm = parse_page(text(tmp_path)).fm
    assert fm["team"] == "Advisory" and "group" not in fm


def test_declared_as_a_source_the_catalog_gives_the_same_pages_as_catalog_path(tmp_path, monkeypatch, run):
    book = make_catalog(tmp_path)
    run(book)
    old = {p.name: p.read_bytes() for p in (tmp_path / "brain").rglob("*.md")}
    new_root = tmp_path / "declared"
    cfg = {"brain_dir": str(new_root), "owner_name": "Avery Stone", "timezone": "America/Chicago",
           "state_dir": str(tmp_path / "state"), "sources": {"catalog": {"kind": "xlsx-sheet", "path": str(book)}}}
    path = tmp_path / "declared config.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setenv("MANIFOLD_CONFIG", str(path))
    loaded = mc.load_config()
    assert manifold_declare.declared(loaded).notices == []
    manifold_types.run_types(new_root, loaded)
    assert {p.name: p.read_bytes() for p in new_root.rglob("*.md")} == old and len(old) == 3


def test_the_example_catalog_reads_with_no_warning(tmp_path, run):
    import subprocess
    import sys
    out = tmp_path / "Example Catalog.xlsx"
    r = subprocess.run([sys.executable, str(Path(__file__).resolve().parent.parent / "examples" / "make_catalog.py"),
                        str(out)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and out.exists(), r.stdout + r.stderr
    reps = run(out)
    assert sorted(reps["offering"].written + reps["problem"].written) == [
        "offerings/planning-workshop.md", "offerings/starter-review.md", "problems/pilots-stall.md"]
    assert not reps["offering"].warnings and not reps["problem"].warnings
    assert sorted(openpyxl.load_workbook(out).sheetnames) == ["Offers", "Problems", "Proof", "Read Me"]


REMOVED = ("VIS_BY_FILL", "Customer-safe", "Internal only", "not cleared for customer use", "restricted_tag",
           "sensitivity", "approved_for_customer")


def test_no_code_and_no_example_sorts_anything_by_audience():
    """The header-fill reading, the two audience sections, the proof split and the tag are gone, not renamed."""
    root = Path(__file__).resolve().parent.parent
    assert not (root / "bin" / "manifold_catalog.py").exists()
    files = sorted((root / "bin").glob("*.py")) + sorted((root / "examples").rglob("*.py")) + \
        sorted((root / "examples").rglob("*.json")) + sorted((root / "tools").glob("*.py"))
    assert len(files) > 25
    for path in files:
        body = path.read_text(encoding="utf-8")
        for word in REMOVED:
            assert word not in body, (path.name, word)
