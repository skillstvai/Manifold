import json
import subprocess
import sys
from pathlib import Path

import openpyxl
import pytest

from fixtures.make_catalog import make_catalog
from manifold_catalog import DEFAULT_MAP, catalog_map, generate
from manifold_pages import parse_page

ROOT = Path(__file__).resolve().parent.parent


def _config(tmp_path, monkeypatch, **extra):
    cfg = {"brain_dir": str(tmp_path / "brain"), "owner_name": "Avery Stone", "timezone": "America/Chicago",
           "state_dir": str(tmp_path / "state")}
    cfg.update(extra)
    p = tmp_path / "catalog config.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setenv("MANIFOLD_CONFIG", str(p))


def test_the_example_catalog_generates_pages_with_the_default_map(tmp_path, monkeypatch):
    _config(tmp_path, monkeypatch)
    out = tmp_path / "Example Catalog.xlsx"
    r = subprocess.run([sys.executable, str(ROOT / "examples" / "make_catalog.py"), str(out)], capture_output=True,
                       text=True, timeout=120)
    assert r.returncode == 0 and out.exists(), r.stdout + r.stderr
    rep = generate(tmp_path / "brain", out)
    assert sorted(rep.written) == ["offerings/planning-workshop.md", "offerings/starter-review.md",
                                   "problems/pilots-stall.md"]
    assert not [w for w in rep.warnings if "visibility" in w or "missing" in w]
    starter = parse_page((tmp_path / "brain" / "offerings" / "starter-review.md").read_text(encoding="utf-8"))
    workshop = parse_page((tmp_path / "brain" / "offerings" / "planning-workshop.md").read_text(encoding="utf-8"))
    assert starter.fm["status"] == "verified" and starter.fm["group"] == "Advisory" and "sensitivity" not in starter.fm
    assert workshop.fm["sensitivity"] == "restricted"


def test_catalog_map_renames_a_sheet_and_a_column_and_the_tag(tmp_path, monkeypatch):
    x = make_catalog(tmp_path, restricted_rows=["starter-review"])
    wb = openpyxl.load_workbook(x)
    wb["Restricted"].title = "Terms"
    for c in wb["Offers"][1]:
        if c.value == "group":
            c.value = "team"
    wb.save(x)
    _config(tmp_path, monkeypatch, catalog_map={"sheets": {"restricted": "Terms"}, "columns": {"group": "team"},
                                                "restricted_tag": "partner-only"})
    generate(tmp_path / "brain", x)
    fm = parse_page((tmp_path / "brain" / "offerings" / "starter-review.md").read_text(encoding="utf-8")).fm
    assert fm["team"] == "Advisory" and "group" not in fm and fm["sensitivity"] == "partner-only"


def test_catalog_map_defaults_and_unknown_names():
    assert catalog_map({}) == DEFAULT_MAP and catalog_map({"catalog_map": {}}) is not DEFAULT_MAP
    assert catalog_map({"catalog_map": {"sheets": {"offers": "Services"}}})["sheets"]["offers"] == "Services"
    with pytest.raises(ValueError, match="unknown key"):
        catalog_map({"catalog_map": {"sheet": {}}})
    with pytest.raises(ValueError, match="unknown name"):
        catalog_map({"catalog_map": {"columns": {"offer": "x"}}})
