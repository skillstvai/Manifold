"""Offering and problem pages hold what v1.1.3 wrote for the example catalog, in the v1.2.0 layout.

tests/fixtures/golden_v113.json was written by build/make_golden.py, which ran the v1.1.3 tag's own catalog
adapter on that release's example catalog. This test runs today's code on today's example catalog, through
catalog_path (so through the translated config), and compares the facts. Only the layout may differ.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import manifold_config as mc
import manifold_declare
import manifold_types
from fixtures.golden_facts import ENGAGEMENT, ENGAGEMENT_PAGE, WORKBOOK_TIME, facts
from manifold_pages import parse_page

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = json.loads((ROOT / "tests" / "fixtures" / "golden_v113.json").read_text(encoding="utf-8"))


def build(tmp_path, monkeypatch):
    book, brain = tmp_path / "Example Catalog.xlsx", tmp_path / "brain"
    r = subprocess.run([sys.executable, str(ROOT / "examples" / "make_catalog.py"), str(book)], capture_output=True,
                       text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    os.utime(book, (WORKBOOK_TIME, WORKBOOK_TIME))
    (brain / ENGAGEMENT_PAGE).parent.mkdir(parents=True)
    (brain / ENGAGEMENT_PAGE).write_text(ENGAGEMENT, encoding="utf-8")
    cfg = tmp_path / "golden config.json"
    cfg.write_text(json.dumps({"brain_dir": str(brain), "owner_name": "Avery Stone", "timezone": "America/Chicago",
                               "state_dir": str(tmp_path / "state"), "catalog_path": str(book)}), encoding="utf-8")
    monkeypatch.setenv("MANIFOLD_CONFIG", str(cfg))
    loaded = mc.load_config()
    assert manifold_declare.declared(loaded).notices == [manifold_declare.LEGACY_NOTICE]      # the translated config
    reports = manifold_types.run_types(brain, loaded)
    return brain, reports


def test_the_golden_file_holds_the_three_pages_v113_wrote():
    assert sorted(GOLDEN) == ["offerings/planning-workshop.md", "offerings/starter-review.md", "problems/pilots-stall.md"]
    assert GOLDEN["offerings/starter-review.md"]["backlinks"] == [
        "- [Contoso Ltd intranet refresh](../customers/Contoso Ltd/engagements/intranet-refresh.md) (Contoso Ltd, 120 hours)"]


def test_the_default_types_write_the_facts_v113_wrote(tmp_path, monkeypatch):
    brain, reports = build(tmp_path, monkeypatch)
    assert sorted(rel for r in reports for rel in r.written) == sorted(GOLDEN)
    assert not [r for r in reports if r.skipped or r.warnings]
    for rel, want in GOLDEN.items():
        got = facts((brain / rel).read_text(encoding="utf-8"))
        assert got["title"] == want["title"], rel
        assert got["fm"] == want["fm"], rel                      # the same front matter, key for key
        assert got["fields"] == want["fields"], rel              # the same fields, values and links
        assert got["timeline"] == want["timeline"], rel          # the same timeline entry
        from_curated = [ln for ln in got["backlinks"] if not ln.endswith(("(offering)", "(problem)"))]
        assert from_curated == want["backlinks"], rel            # the same engagement backlinks


def test_only_the_layout_differs(tmp_path, monkeypatch):
    brain, _ = build(tmp_path, monkeypatch)
    for rel in GOLDEN:
        truth = parse_page((brain / rel).read_text(encoding="utf-8")).truth
        assert re.findall(r"(?m)^### (.*)$", truth) == ["Fields", "Review status", "Linked from"], rel
        assert truth.startswith("> Generated from your organization's offer catalog."), rel
    listed = parse_page((brain / "offerings/planning-workshop.md").read_text(encoding="utf-8")).truth
    assert listed.endswith("### Linked from\n- [Starter Review](../offerings/starter-review.md) (offering)")
