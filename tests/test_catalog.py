from pathlib import Path

import pytest

from fixtures.make_catalog import make_catalog, write_engagement
from manifold_catalog import generate, load_catalog, render_offer, render_problem
from manifold_pages import load_config, parse_page

try:
    LIVE = Path(load_config()["catalog_path"])
except Exception:
    LIVE = Path("/nonexistent")


def test_visibility_from_fill(tmp_path):
    cat = load_catalog(make_catalog(tmp_path))
    assert cat.vis["Offers"]["offer_id"] == "I" and cat.vis["Offers"]["name"] == "C"
    assert cat.vis["Offers"]["price"] == "I" and cat.vis["Offers"]["proof_ids"] == "C/I"


def test_unknown_fill_is_internal_and_warned(tmp_path):
    cat = load_catalog(make_catalog(tmp_path, extra_column=("new_field", "FF0000")))
    assert cat.vis["Offers"]["new_field"] == "I"
    assert any("new_field" in w for w in cat.warnings)


def test_price_only_in_internal(tmp_path):
    cat = load_catalog(make_catalog(tmp_path))
    text = render_offer(cat.offers[0], cat, [])
    safe, internal = text.split("### Internal only")
    assert "$25K fixed" not in safe and "$25K fixed" in internal


def test_uncleared_proof_goes_internal(tmp_path):
    cat = load_catalog(make_catalog(tmp_path, proof=[("p-ok", "yes", "no"), ("p-no", "no", "no"), ("p-old", "yes", "yes")]))
    safe, internal = render_offer(cat.offers[0], cat, []).split("### Internal only")
    assert "p-ok statement" in safe
    assert "p-no statement" in internal and "p-old statement" in internal
    assert "p-no statement" not in safe and "p-old statement" not in safe


def test_multiline_and_links(tmp_path):
    cat = load_catalog(make_catalog(tmp_path))
    text = render_offer(cat.offers[0], cat, [])
    assert "- Assess\n- Align" in text
    assert "[planning-workshop](../offerings/planning-workshop.md)" in text
    assert "[pilots-stall](../problems/pilots-stall.md)" in text


def test_generate_idempotent(tmp_path):
    root = tmp_path / "brain"
    xlsx = make_catalog(tmp_path)
    first = generate(root, xlsx)
    second = generate(root, xlsx)
    assert first.written and second.written == [] and second.unchanged == len(first.written)


def test_tombstone_removed_offer(tmp_path):
    root = tmp_path / "brain"
    generate(root, make_catalog(tmp_path))
    rep = generate(root, make_catalog(tmp_path, drop_offer="starter-review"))
    assert rep.tombstoned == ["offerings/starter-review.md"]
    assert "no longer in the catalog" in (root / "offerings/starter-review.md").read_text()


def test_engagement_hours_listed(tmp_path):
    root = tmp_path / "brain"
    write_engagement(root, "Fabrikam", "portal-discovery", offers=["starter-review"], hours="120")
    generate(root, make_catalog(tmp_path))
    assert "(Fabrikam, 120 hours)" in (root / "offerings/starter-review.md").read_text()


def test_row_without_id_skipped(tmp_path):
    rep = generate(tmp_path / "brain", make_catalog(tmp_path, blank_id_row=True))
    assert any("offer_id" in w for w in rep.warnings)


def test_reviewed_row_is_verified(tmp_path):
    root = tmp_path / "brain"
    generate(root, make_catalog(tmp_path, status="Reviewed"))
    p = parse_page((root / "offerings/starter-review.md").read_text())
    assert p.fm["status"] == "verified" and p.fm["generated"] == "true" and p.fm["offer_id"] == "starter-review"


@pytest.mark.skipif(not LIVE.exists(), reason="live catalog not synced")
def test_live_catalog_smoke(tmp_path):
    rep = generate(tmp_path, LIVE)
    assert [p for p in rep.written if p.startswith("offerings/")]
    assert not [w for w in rep.warnings if "visibility" in w]


def test_missing_offers_sheet_does_not_retire_pages(tmp_path):
    import openpyxl
    root = tmp_path / "brain"
    generate(root, make_catalog(tmp_path))
    x = make_catalog(tmp_path)
    wb = openpyxl.load_workbook(x)
    del wb["Offers"]
    wb.save(x)
    rep = generate(root, x)
    assert rep.tombstoned == [] and any("Offers" in w for w in rep.warnings)
    assert parse_page((root / "offerings/starter-review.md").read_text()).fm["status"] != "retired"


def test_mass_tombstone_is_refused(tmp_path):
    import openpyxl
    root = tmp_path / "brain"
    for i in range(10):
        p = root / "offerings" / f"o{i}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("---\ntype: offering\nstatus: unverified\ncustomer: _general\ngenerated: true\noffer_id: o%d\n---\n\n# O\n\n## Current truth\nx\n\n<!-- timeline -->\n## Timeline\nAppend-only. Newest entry on top.\n" % i)
    rep = generate(root, make_catalog(tmp_path))
    assert rep.tombstoned == [] and any("tombstone" in w for w in rep.warnings)


def test_problem_page_keeps_proof_ids_out_of_customer_safe(tmp_path):
    from manifold_catalog import render_problem
    cat = load_catalog(make_catalog(tmp_path, proof=[("p-no", "no", "no")]))
    cat.problems[0]["proof_ids"] = "p-no"
    safe, internal = render_problem(cat.problems[0], cat).split("### Internal only")
    assert "p-no" not in safe and "p-no statement" in internal


def _fm_of(tmp_path, **kw):
    cat = load_catalog(make_catalog(tmp_path, **kw))
    return parse_page(render_offer(cat.offers[0], cat, [])).fm, cat


def test_restricted_cell_tags_offer(tmp_path):
    fm, _ = _fm_of(tmp_path, restricted={"starter-review": "partner terms up to X"})
    assert fm["sensitivity"] == "restricted"


def test_restricted_rows_row_tags_offer(tmp_path):
    fm, cat = _fm_of(tmp_path, restricted_rows=["starter-review"])
    assert fm["sensitivity"] == "restricted"
    assert cat.restricted_offer_ids == {"starter-review"}


def test_unrestricted_offer_has_no_tag(tmp_path):
    fm, _ = _fm_of(tmp_path)
    assert "sensitivity" not in fm


def test_problem_never_tagged(tmp_path):
    cat = load_catalog(make_catalog(tmp_path, restricted={"starter-review": "partner terms"}, restricted_rows=["starter-review"]))
    assert "sensitivity" not in parse_page(render_problem(cat.problems[0], cat)).fm


def test_tag_drops_when_restricted_removed(tmp_path):
    root = tmp_path / "brain"
    generate(root, make_catalog(tmp_path, restricted={"starter-review": "partner terms"}))
    page = root / "offerings" / "starter-review.md"
    assert parse_page(page.read_text(encoding="utf-8")).fm["sensitivity"] == "restricted"
    generate(root, make_catalog(tmp_path))
    assert "sensitivity" not in parse_page(page.read_text(encoding="utf-8")).fm


def test_missing_restricted_rows_sheet_warns_not_crashes(tmp_path):
    cat = load_catalog(make_catalog(tmp_path, restricted_rows=None))
    assert any("Restricted" in w for w in cat.warnings)
    assert len(cat.offers) == 2
    assert "sensitivity" not in parse_page(render_offer(cat.offers[0], cat, [])).fm
