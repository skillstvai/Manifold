import json
import os

import pytest

import manifold_config as mc
import manifold_declare as md
from manifold_declare import declared

GUIDE = {"guide": {"kind": "xlsx-sheet", "path": "/data/Field Guide.xlsx"}}
KIT = {"source": "guide", "sheet": "Kits", "folder": "kits", "id": "kit_id", "title": "name"}


def why(d, name):
    """The reason one source or type was refused."""
    (line,) = [p for p in d.problems if p.split(": ", 1)[0].endswith(" " + name)]
    return line


def test_with_nothing_declared_the_two_defaults_are_there_and_off():
    d = declared({})
    assert list(d.types) == ["offering", "problem"] and d.sources == {}
    assert d.problems == [] and d.notices == [] and d.generated() == [] and d.curated() == []
    assert d.types["offering"]["folder"] == "offerings" and d.types["offering"]["active"] is False
    assert d.types["problem"]["title_from_id"] is True and d.types["problem"]["kind"] == "generated"


def test_a_source_named_catalog_turns_the_defaults_on():
    d = declared({"sources": {"catalog": {"kind": "xlsx-sheet", "path": "/data/Catalog.xlsx"}}})
    assert [n for n, _ in d.generated()] == ["offering", "problem"] and d.notices == [] and d.problems == []
    assert d.types["offering"]["tombstone"] is True


def test_the_three_source_kinds():
    d = declared({"sources": {**GUIDE, "orders": {"kind": "json-files", "folder": "/data/orders",
                                                  "pattern": "orders-*.json", "records": "value", "stale_days": 3},
                              "venues": {"kind": "csv", "path": "/data/venues.csv"}}})
    assert sorted(d.sources) == ["guide", "orders", "venues"] and d.problems == []


@pytest.mark.parametrize("conf, says", [
    ({"kind": "sql", "path": "x"}, "kind 'sql' is not one of xlsx-sheet, json-files, csv"),
    ({"kind": "xlsx-sheet"}, "a xlsx-sheet source needs path"),
    ({"kind": "json-files", "pattern": "*.json"}, "a json-files source needs folder"),
    ({"kind": "csv", "path": "x.csv", "sheet": "A"}, "unknown key(s) for a csv source: sheet"),
    ({"kind": "json-files", "folder": "x", "stale_days": "soon"}, "stale_days must be a whole number of days"),
    ("x.csv", "it is not an object"),
])
def test_a_bad_source_is_refused_with_its_reason(conf, says):
    d = declared({"sources": {"bad": conf}})
    assert d.sources == {} and why(d, "bad") == "source bad: " + says


def test_a_generated_type_and_the_two_curated_scopes():
    d = declared({"sources": GUIDE, "types": {"kit": KIT, "decision": {"folder": "decisions"},
                                              "risk": {"folder": "risks", "scope": "customer"}}})
    assert d.problems == []
    assert d.types["kit"]["kind"] == "generated" and d.types["kit"]["active"] is True
    assert d.types["decision"] == {"folder": "decisions", "scope": "general", "kind": "curated", "active": True}
    assert d.types["risk"]["scope"] == "customer"
    assert [n for n, _ in d.generated()] == ["kit"] and [n for n, _ in d.curated()] == ["decision", "risk"]


def test_tombstoning_defaults_to_on_for_files_and_off_for_snapshots():
    sources = {**GUIDE, "orders": {"kind": "json-files", "folder": "/data/orders"},
               "venues": {"kind": "csv", "path": "/data/venues.csv"}}
    types = {"kit": KIT, "order": {"source": "orders", "folder": "orders", "id": "order_id"},
             "venue": {"source": "venues", "folder": "venues", "id": "venue_id"},
             "kept": {"source": "venues", "folder": "kept", "id": "venue_id", "tombstone": "off"},
             "pruned": {"source": "orders", "folder": "pruned", "id": "order_id", "tombstone": "on"}}
    d = declared({"sources": sources, "types": types})
    assert d.problems == []
    assert {n: t["tombstone"] for n, t in d.generated() if n not in ("offering", "problem")} == {
        "kit": True, "order": False, "venue": True, "kept": False, "pruned": True}


@pytest.mark.parametrize("name", md.BUILTIN_TYPES)
def test_a_built_in_type_name_is_refused(name):
    d = declared({"types": {name: {"folder": "somewhere"}}})
    assert name not in d.types and why(d, name) == "type %s: %s is a built-in type" % (name, name)


@pytest.mark.parametrize("folder", list(md.BUILTIN_FOLDERS) + ["People", "NOTES"])
def test_a_built_in_folder_is_refused(folder):
    d = declared({"types": {"thing": {"folder": folder}}})
    assert "thing" not in d.types and "thing" in d.problems[0]


@pytest.mark.parametrize("folder", ["a/b", "../x", "", ".hidden", "_draft", None, "documents ", "kits ", "nul", "CON"])
def test_a_folder_must_be_one_plain_folder_name(folder):
    d = declared({"types": {"thing": {"folder": folder}}})
    assert "thing" not in d.types and "folder must be one folder name" in why(d, "thing")


def test_two_types_that_share_a_folder_are_both_refused():
    d = declared({"sources": GUIDE, "types": {"kit": KIT, "bundle": {"folder": "Kits"}}})
    assert "kit" not in d.types and "bundle" not in d.types
    assert why(d, "kit") == "type kit: folder kits is also the folder of bundle"
    assert why(d, "bundle") == "type bundle: folder Kits is also the folder of kit"


def test_a_declared_type_may_not_take_a_default_types_folder():
    d = declared({"types": {"service": {"folder": "offerings"}}})
    assert list(d.types) == ["problem"] and len(d.problems) == 2
    assert why(d, "service") == "type service: folder offerings is also the folder of offering"
    assert "offering" not in d.types["problem"]["links"].values()     # a default drops a link to a type that is gone


def test_a_link_must_name_a_declared_type_that_has_one_page_per_id():
    types = {"kit": {**KIT, "links": {"tool_ids": "tool"}}, "risk": {"folder": "risks", "scope": "customer"},
             "pack": {**KIT, "folder": "packs", "links": {"risks": "risk"}}}
    d = declared({"sources": GUIDE, "types": types})
    assert why(d, "kit") == "type kit: links.tool_ids names tool, which is not a declared type"
    assert "customer-scoped" in why(d, "pack") and sorted(d.types) == ["offering", "problem", "risk"]


def test_a_refused_type_takes_the_types_that_link_to_it_with_it():
    types = {"tool": {"source": "guide", "sheet": "Tools", "folder": "people", "id": "tool_id"},
             "kit": {**KIT, "links": {"tool_ids": "tool"}}}
    d = declared({"sources": GUIDE, "types": types})
    assert "tool" not in d.types and "kit" not in d.types and len(d.problems) == 2


@pytest.mark.parametrize("extra, says", [
    ({"colour": "blue"}, "unknown key(s) for a generated type: colour"),
    ({"id": ""}, "a generated type needs id"),
    ({"id": "status"}, "id status is a front-matter key Manifold writes itself"),
    ({"sheet": ""}, "source guide is a workbook, so the type needs a sheet"),
    ({"aliases": "name"}, "aliases must be a list of names"),
    ({"tombstone": "maybe"}, "tombstone must be on or off"),
    ({"front_matter": {"status": "state"}}, "front_matter may not use the key(s) status"),
    ({"verified_when": {"field": "state"}}, "verified_when must be an object with field and value"),
    ({"embed": {"part_ids": {"id": "part_id", "show": "name"}}}, "embed.part_ids reads a workbook, so it needs a sheet"),
    ({"embed": {"part_ids": {"sheet": "Parts", "id": "part_id", "show": "name", "source": "nowhere"}}},
     "embed.part_ids: source nowhere is not declared"),
    ({"source": "nowhere"}, "source nowhere is not declared"),
])
def test_a_bad_generated_declaration_is_refused_with_its_reason(extra, says):
    d = declared({"sources": GUIDE, "types": {"kit": {**KIT, **extra}}})
    assert "kit" not in d.types and says in why(d, "kit")


def test_a_curated_type_takes_only_folder_and_scope():
    d = declared({"types": {"decision": {"folder": "decisions", "title": "name"}, "risk": {"folder": "risks", "scope": "team"}}})
    assert "unknown key(s) for a curated type: title" in why(d, "decision")
    assert why(d, "risk") == "type risk: scope must be general or customer"


def test_sheet_is_refused_on_a_source_that_is_not_a_workbook():
    d = declared({"sources": {"venues": {"kind": "csv", "path": "/data/venues.csv"}},
                  "types": {"venue": {"source": "venues", "sheet": "Venues", "folder": "venues", "id": "venue_id"}}})
    assert why(d, "venue") == "type venue: sheet is only for a workbook source; venues is csv"


def test_front_matter_as_a_list_keeps_the_field_names():
    d = declared({"sources": GUIDE, "types": {"kit": {**KIT, "front_matter": ["size"]}}})
    assert d.types["kit"]["front_matter"] == {"size": "size"}


def test_an_instance_can_override_a_default_or_remove_it():
    sources = {"catalog": {"kind": "xlsx-sheet", "path": "/data/Catalog.xlsx"}}
    mine = {"source": "catalog", "sheet": "Services", "folder": "offerings", "id": "service_id"}
    d = declared({"sources": sources, "types": {"offering": mine, "problem": None}})
    assert list(d.types) == ["offering"] and d.problems == []
    assert d.types["offering"]["sheet"] == "Services" and "embed" not in d.types["offering"]
    assert declared({"types": {"offering": None, "problem": None}}).types == {}
    alone = declared({"sources": sources, "types": {"problem": None}})
    assert list(alone.types) == ["offering"] and alone.problems == []
    assert alone.types["offering"]["links"] == {"starts_with": "offering", "leads_to": "offering", "pairs_with": "offering",
                                                "components": "offering", "start_offer_ids": "offering",
                                                "scale_offer_ids": "offering"}


def test_the_defaults_are_not_changed_by_a_load():
    before = json.dumps(md.DEFAULT_TYPES, sort_keys=True)
    declared({"catalog_path": "/data/c.xlsx", "catalog_map": {"sheets": {"offers": "Services"}}}).types["offering"]["links"]["x"] = "y"
    assert json.dumps(md.DEFAULT_TYPES, sort_keys=True) == before


def test_catalog_path_is_read_as_the_source_named_catalog():
    d = declared({"catalog_path": "/data/Offer Catalog.xlsx"})
    assert d.sources == {"catalog": {"kind": "xlsx-sheet", "path": "/data/Offer Catalog.xlsx"}}
    assert [n for n, _ in d.generated()] == ["offering", "problem"] and d.problems == []
    assert d.notices == [md.LEGACY_NOTICE] and "removed in v1.3.0" in md.LEGACY_NOTICE


def test_catalog_map_is_laid_over_the_two_defaults():
    cmap = {"sheets": {"offers": "Services", "proof": "Evidence"},
            "columns": {"offer_id": "service_id", "name": "label", "group": "team", "status": "state",
                        "proof_ids": "evidence_ids", "statement": "claim"},
            "offer_links": ["goes_with"], "problem_links": ["pains"], "review_fields": ["state", "checked_by"]}
    d = declared({"catalog_path": "/data/c.xlsx", "catalog_map": cmap})
    o, p = d.types["offering"], d.types["problem"]
    assert d.problems == [] and d.notices == [md.LEGACY_NOTICE]
    assert (o["sheet"], o["id"], o["title"], o["aliases"]) == ("Services", "service_id", "label", ["label", "short_name"])
    assert o["links"] == {"goes_with": "offering", "pains": "problem"} == p["links"]
    assert o["embed"] == {"evidence_ids": {"sheet": "Evidence", "id": "proof_id", "show": "claim", "label": "proof"}}
    assert o["front_matter"] == {"team": "team", "review_status": "state"}
    assert o["verified_when"] == {"field": "state", "value": "reviewed"} and o["review_fields"] == ["state", "checked_by"]
    assert (p["sheet"], p["id"], p["aliases"], p["title_from_id"]) == ("Problems", "problem_id", ["problem_id"], True)


def test_catalog_map_keys_that_are_no_longer_read_are_ignored_with_a_notice():
    cmap = {"sheets": {"restricted": "Terms"}, "columns": {"approved": "ok", "retired": "old", "restricted": "terms"},
            "restricted_tag": "partner-only", "colour": "blue"}
    d = declared({"catalog_path": "/data/c.xlsx", "catalog_map": cmap})
    assert d.problems == [] and d.types["offering"] == declared({"catalog_path": "/data/c.xlsx"}).types["offering"]
    assert d.notices == [md.LEGACY_NOTICE,
                         "catalog_map.sheets.restricted is not read in v1.2 and is ignored",
                         "catalog_map.columns.approved is not read in v1.2 and is ignored",
                         "catalog_map.columns.retired is not read in v1.2 and is ignored",
                         "catalog_map.columns.restricted is not read in v1.2 and is ignored",
                         "catalog_map.restricted_tag is not read in v1.2 and is ignored",
                         "catalog_map.colour is not read in v1.2 and is ignored"]


def test_a_declared_catalog_source_wins_over_catalog_path():
    mine = {"kind": "xlsx-sheet", "path": "/data/New.xlsx"}
    d = declared({"catalog_path": "/data/Old.xlsx", "sources": {"catalog": mine}})
    assert d.sources == {"catalog": mine}
    assert d.notices == [md.LEGACY_NOTICE, "catalog_path is ignored: a source named catalog is declared"]


def test_a_type_declared_by_the_instance_is_not_touched_by_catalog_map():
    mine = {"source": "catalog", "sheet": "Mine", "folder": "offerings", "id": "my_id"}
    d = declared({"catalog_path": "/data/c.xlsx", "catalog_map": {"sheets": {"offers": "Services"}},
                  "types": {"offering": mine}})
    assert d.types["offering"]["sheet"] == "Mine"


@pytest.mark.parametrize("cfg", [{"sources": ["x"]}, {"types": "kit"}, {"types": {"kit": "x"}},
                                 {"types": {"Kit Type": {"folder": "kits"}}}, {"catalog_map": ["x"]},
                                 {"sources": {"s": {"kind": ["csv"]}}},
                                 {"sources": {"s": {"kind": "csv", "path": "a.csv"}},
                                  "types": {"kit": {"source": ["s"], "folder": "kits", "id": "i"}}},
                                 {"sources": {"s": {"kind": "csv", "path": "a.csv"}},
                                  "types": {"kit": {"source": "s", "folder": "kits", "id": "i",
                                                    "embed": {"p": {"source": {"x": 1}, "id": "a", "show": "b"}}}}}])
def test_a_badly_shaped_config_gives_reasons_and_never_raises(cfg):
    d = declared(cfg)
    assert d.problems or d.notices


def test_page_types_lists_the_built_in_types_then_the_declared_ones():
    assert md.page_types({}) == ["customer", "engagement", "person", "pattern", "document", "note", "offering", "problem"]
    assert md.page_types({"types": {"offering": None, "problem": None, "decision": {"folder": "decisions"}}})[-2:] == ["note", "decision"]


def test_load_config_keeps_the_new_keys_off_by_default_and_expands_source_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("MANIFOLD_TEST_DATA", str(tmp_path / "data"))
    p = tmp_path / "cfg.json"
    base = {"brain_dir": str(tmp_path / "brain"), "owner_name": "Avery Stone", "timezone": "America/Chicago"}
    p.write_text(json.dumps(base), encoding="utf-8")
    assert mc.load_config(p)["sources"] == {} and mc.load_config(p)["types"] == {}
    var = "%MANIFOLD_TEST_DATA%" if os.name == "nt" else "$MANIFOLD_TEST_DATA"
    base["sources"] = {"guide": {"kind": "xlsx-sheet", "path": var + "/Field Guide.xlsx"},
                       "orders": {"kind": "json-files", "folder": "~/orders"}, "odd": "not an object"}
    p.write_text(json.dumps(base), encoding="utf-8")
    cfg = mc.load_config(p)
    assert cfg["sources"]["guide"]["path"] == str(tmp_path / "data") + "/Field Guide.xlsx"
    assert cfg["sources"]["orders"]["folder"] == os.path.expanduser("~/orders")
    assert cfg["sources"]["odd"] == "not an object"


def test_page_types_fill_the_texts_that_ask_for_them(tmp_path):
    cfg = {"owner_name": "Avery Stone", "types": {"decision": {"folder": "decisions"}},
           "texts": {"mcp_search": "Pages: {page_types}. Owner: {owner_name}."}}
    assert mc.text(cfg, "mcp_search") == ("Pages: customer, engagement, person, pattern, document, note, offering, "
                                          "problem and decision. Owner: Avery Stone.")
