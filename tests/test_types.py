import json
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

import manifold_config as mc
import manifold_types as mt
from fixtures.make_sources import KITS, ORDERS, TOOLS, declarations, make_all, make_csv, make_snapshot, make_workbook
from manifold_pages import Page, parse_page, render_page

TZ = ZoneInfo("America/Chicago")
NOW = datetime(2026, 12, 1, 3, 30, tzinfo=TZ)
BOOK_TIME = datetime(2026, 11, 20, 12, 0, tzinfo=TZ).timestamp()


class Lib:
    """A library, its config and the invented source files, under one tmp folder."""

    def __init__(self, tmp_path, monkeypatch, **extra):
        self.tmp, self.root, self.data = tmp_path, tmp_path / "brain", tmp_path / "data"
        self.root.mkdir()
        self.keys = make_all(self.data)
        self.age_files()
        self.monkeypatch = monkeypatch
        self.extra = {"types": {"offering": None, "problem": None}}
        self.set(**extra)

    def age_files(self):
        for name in ("Field Guide.xlsx", "venues.csv"):
            os.utime(self.data / name, (BOOK_TIME, BOOK_TIME))

    def set(self, **extra):
        """Write the config again with these keys laid over the declared sources and types."""
        cfg = {"brain_dir": str(self.root), "owner_name": "Avery Stone", "timezone": "America/Chicago",
               "state_dir": str(self.tmp / "state"), "sources": dict(self.keys["sources"]),
               "types": {**self.keys["types"], **self.extra["types"]}}
        for k, v in extra.items():
            if k in ("sources", "types"):
                cfg[k].update(v)
            else:
                cfg[k] = v
        path = self.tmp / "types-config.json"
        path.write_text(json.dumps(cfg), encoding="utf-8")
        self.monkeypatch.setenv("MANIFOLD_CONFIG", str(path))
        self.cfg = mc.load_config()
        return self

    def run(self, now=NOW):
        return {r.name: r for r in mt.run_types(self.root, self.cfg, now=now)}

    def page(self, rel):
        return parse_page((self.root / rel).read_text(encoding="utf-8"))

    def text(self, rel):
        return (self.root / rel).read_text(encoding="utf-8")

    def tree(self, folder=""):
        base = self.root / folder
        return {p.relative_to(self.root).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(base.rglob("*.md"))}

    def customer(self, name):
        p = self.root / "customers" / name / "customer.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_page(Page(fm={"type": "customer", "status": "unverified", "customer": name}, title=name,
                                      truth="- a customer")), encoding="utf-8")


@pytest.fixture
def lib(tmp_path, monkeypatch):
    return Lib(tmp_path, monkeypatch)


def test_each_type_writes_one_page_per_row_in_its_own_folder(lib):
    reps = lib.run()
    assert sorted(lib.tree()) == ["kits/camp-kit.md", "kits/trail-kit.md", "orders/ord-1.md", "orders/ord-2.md",
                                  "tools/compass.md", "tools/map-case.md", "venues/hall-1.md", "venues/yard-2.md"]
    assert {n: (len(r.written), r.unchanged, r.retired, r.skipped) for n, r in reps.items()} == {
        "kit": (2, 0, [], ""), "tool": (2, 0, [], ""), "order": (2, 0, [], ""), "venue": (2, 0, [], "")}
    assert list(reps) == ["kit", "tool", "order", "venue"]


def test_a_generated_page_holds_its_parts_in_order(lib):
    lib.run()
    text = lib.text("kits/trail-kit.md")
    order = ["---\ntype: kit\nstatus: unverified\ncustomer: _general\ngenerated: true\nkit_id: trail-kit\n",
             "# Trail Kit\n", "> Generated from a data source by the nightly job. Do not edit this page; change the source.",
             "### Fields\n", "**kit_id:** trail-kit", "**summary:** Everything for a day walk.", "**tool_ids:** ",
             "**steps:** \n- Pack\n- Check", "**size:** small", "### Linked from\n", "<!-- timeline -->",
             "- 2026-11-20 00:00: generated from guide row trail-kit (source: Field Guide.xlsx, modified 2026-11-20)"]
    at = [text.index(part) for part in order]
    assert at == sorted(at), text
    assert "**name:**" not in text and "### Review status" not in text          # the title is not repeated as a field
    page = lib.page("kits/trail-kit.md")
    assert page.fm["aliases"] == ["Trail Kit"] and page.fm["updated"] == "2026-11-20"
    assert page.fm["last_active"] == "2026-11-20 00:00" and "source_as_of" not in page.fm and len(page.timeline) == 1


def test_link_fields_are_relative_links_and_each_target_lists_what_links_to_it(lib):
    lib.run()
    kit, tool = lib.text("kits/trail-kit.md"), lib.text("tools/compass.md")
    assert "**tool_ids:** [compass](../tools/compass.md), [map-case](../tools/map-case.md)" in kit
    assert "**kit_ids:** [trail-kit](../kits/trail-kit.md), [camp-kit](../kits/camp-kit.md)" in tool
    assert "**kit:** [trail-kit](../kits/trail-kit.md)" in lib.text("orders/ord-1.md")
    assert kit.split("### Linked from\n")[1].split("\n\n")[0].split("\n") == [
        "- [Compass](../tools/compass.md) (tool)", "- [Map case](../tools/map-case.md) (tool)",
        "- [Trail kits for the spring walk](../orders/ord-1.md) (order)"]
    assert tool.split("### Linked from\n")[1].split("\n\n")[0].split("\n") == [
        "- [Camp Kit](../kits/camp-kit.md) (kit)", "- [Trail Kit](../kits/trail-kit.md) (kit)"]
    assert "### Linked from\nNone recorded yet." in lib.text("venues/hall-1.md")


def test_a_curated_page_whose_front_matter_names_a_generated_page_is_listed_on_it(lib):
    for rel, fm in (("customers/Contoso Ltd/engagements/spring-walk.md", {"type": "engagement", "customer": "Contoso Ltd",
                                                                           "kits": ["trail-kit"], "hours": "40"}),
                    ("patterns/pack-light.md", {"type": "pattern", "customer": "_general", "kit": "trail-kit"}),
                    ("notes/_general/aside.md", {"type": "note", "customer": "_general", "tools": ["compass"],
                                                 "generated": "true"})):
        p = lib.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_page(Page(fm={"status": "unverified", **fm}, title=Path(rel).stem, truth="- x")), encoding="utf-8")
    lib.run()
    listed = lib.text("kits/trail-kit.md").split("### Linked from\n")[1]
    assert listed.startswith("- [spring-walk](../customers/Contoso Ltd/engagements/spring-walk.md) (Contoso Ltd, 40 hours)\n"
                             "- [pack-light](../patterns/pack-light.md) (_general)\n- [Compass]")
    assert "aside" not in lib.text("tools/compass.md")                 # a generated page is not a curated one


def test_named_by_says_which_front_matter_keys_name_a_type(lib):
    lib.set(types={"kit": {**lib.keys["types"]["kit"], "named_by": ["packs"]}})
    p = lib.root / "patterns" / "pack-light.md"
    p.parent.mkdir(parents=True)
    p.write_text(render_page(Page(fm={"type": "pattern", "status": "unverified", "customer": "_general",
                                      "packs": ["camp-kit"], "kits": ["trail-kit"]}, title="Pack light", truth="- x")),
                 encoding="utf-8")
    lib.run()
    assert "- [Pack light](../patterns/pack-light.md) (_general)" in lib.text("kits/camp-kit.md")
    assert "Pack light" not in lib.text("kits/trail-kit.md")


def test_customer_field_files_the_page_under_the_customer_it_matches(lib, tmp_path):
    lib.customer("Contoso Ltd")
    cmap = tmp_path / "customer-map.json"
    cmap.write_text(json.dumps({"customers": {"Wingtip Toys Inc": {"account_names": ["Wingtip Toys"], "aliases": [],
                                                                    "account_ids": ["acct-wingtip"]}}}), encoding="utf-8")
    reps = lib.set(customer_map_path=str(cmap)).run()
    assert lib.page("orders/ord-1.md").fm["customer"] == "Contoso Ltd"
    assert lib.page("orders/ord-2.md").fm["customer"] == "Wingtip Toys Inc"      # through the map's account name
    assert reps["order"].warnings == []


def test_a_customer_value_that_matches_nothing_goes_to_general_with_a_warning(lib):
    lib.customer("Contoso Ltd")
    reps = lib.run()
    assert lib.page("orders/ord-1.md").fm["customer"] == "Contoso Ltd"
    assert lib.page("orders/ord-2.md").fm["customer"] == "_general"
    assert reps["order"].warnings == ["buyer 'Wingtip Toys' matches no customer; its pages are filed under _general"]
    assert lib.page("kits/trail-kit.md").fm["customer"] == "_general" and reps["kit"].warnings == []


def test_a_snapshot_page_carries_the_file_and_its_date(lib):
    lib.run()
    page = lib.page("orders/ord-1.md")
    assert page.fm["source_as_of"] == "2026-11-30" and page.fm["updated"] == "2026-11-30"
    assert page.timeline == ["- 2026-11-30 00:00: generated from orders row ord-1 (source: orders-2026-11-30.json, "
                             "dated 2026-11-30)"]
    assert "**total:** 1200" in lib.text("orders/ord-1.md")


def test_a_stale_snapshot_warns(lib):
    stale = "the newest file, orders-2026-11-30.json, is 20 days old (stale_days is 7)"
    assert not [w for w in lib.run()["order"].warnings if "days old" in w]
    late = lib.run(now=datetime(2026, 12, 20, 3, 30, tzinfo=TZ))["order"]
    assert stale in late.warnings
    assert "  types: order: " + stale in log_of(lib, now=datetime(2026, 12, 20, 3, 30, tzinfo=TZ))
    assert late.skipped == "" and late.unchanged == 2


def test_a_page_is_written_only_when_its_text_changed(lib):
    lib.run()
    before = lib.tree()
    reps = lib.run()
    assert lib.tree() == before
    assert all(r.written == [] and r.unchanged == 2 for r in reps.values())
    make_workbook(lib.data, kits=[{**KITS[0], "summary": "A lighter day walk."}, KITS[1]])
    lib.age_files()
    reps = lib.run()
    assert reps["kit"].written == ["kits/trail-kit.md"] and reps["kit"].unchanged == 1
    assert reps["tool"].written == [] and "A lighter day walk." in lib.text("kits/trail-kit.md")


def test_a_row_gone_from_a_file_source_retires_its_page(lib):
    lib.run()
    make_workbook(lib.data, kits=KITS[:1])
    lib.age_files()
    reps = lib.run()
    assert reps["kit"].retired == ["kits/camp-kit.md"]
    page = lib.page("kits/camp-kit.md")
    assert page.fm["status"] == "retired" and page.fm["tombstoned"] == "true"
    assert page.truth == "This page is no longer in Field Guide.xlsx (checked 2026-11-20). Treat it as retired."
    assert lib.run()["kit"].retired == []                                   # a retired page is retired once


def test_no_rows_read_means_nothing_is_retired(lib):
    lib.run()
    before = lib.tree("kits")
    make_workbook(lib.data, kits=[{"kit_id": "", "name": "No id"}])
    reps = lib.run()
    assert lib.tree("kits") == before and reps["kit"].retired == []
    assert reps["kit"].warnings == ["1 row(s) with no kit_id were skipped",
                                    "no rows were read from Field Guide.xlsx; its pages were left as they are"]


def test_more_than_one_page_in_five_is_never_retired_in_one_run(lib):
    many = [{"kit_id": "kit-%d" % i, "name": "Kit %d" % i} for i in range(10)]
    make_workbook(lib.data, kits=many)
    lib.run()
    make_workbook(lib.data, kits=many[:7])
    reps = lib.run()
    assert reps["kit"].retired == [] and lib.page("kits/kit-9.md").fm["status"] == "unverified"
    assert reps["kit"].warnings == ["refused to retire 3 of 10 pages in one run; check Field Guide.xlsx"]
    make_workbook(lib.data, kits=many[:8])
    assert lib.run()["kit"].retired == ["kits/kit-8.md", "kits/kit-9.md"]


def test_a_row_missing_from_the_latest_snapshot_keeps_its_page_and_is_marked(lib):
    lib.run()
    make_snapshot(lib.data / "orders", "2026-12-01", orders=ORDERS[:1])
    reps = lib.run()
    assert reps["order"].retired == [] and reps["order"].written == ["orders/ord-1.md", "orders/ord-2.md"]
    gone = lib.page("orders/ord-2.md")
    assert gone.truth.startswith("> Not in the latest snapshot (last seen 2026-11-30).\n\n> Generated from")
    assert "**total:** 800.5" in gone.truth and gone.fm["status"] == "unverified" and gone.fm["source_as_of"] == "2026-11-30"
    assert lib.page("orders/ord-1.md").fm["source_as_of"] == "2026-12-01"
    again = lib.run()["order"]
    assert again.written == [] and again.unchanged == 2 and lib.text("orders/ord-2.md").count("Not in the latest") == 1
    make_snapshot(lib.data / "orders", "2026-12-02")
    lib.run(now=datetime(2026, 12, 2, 3, 30, tzinfo=TZ))
    assert "Not in the latest snapshot" not in lib.text("orders/ord-2.md")


def test_tombstone_can_be_set_either_way_on_any_type(lib):
    lib.set(types={"order": {**lib.keys["types"]["order"], "tombstone": "on"},
                   "venue": {**lib.keys["types"]["venue"], "tombstone": "off"}})
    lib.run()
    make_snapshot(lib.data / "orders", "2026-12-01", orders=ORDERS[:1])
    make_csv(lib.data, text="venue_id,name,city\nhall-1,Harbour Hall,Lakeside\n")
    reps = lib.run()
    assert reps["order"].retired == ["orders/ord-2.md"] and lib.page("orders/ord-2.md").fm["status"] == "retired"
    assert reps["venue"].retired == [] and "Not in the latest snapshot (last seen 2026-11-20)" in lib.text("venues/yard-2.md")


def test_a_type_never_writes_or_retires_a_page_it_did_not_generate(lib):
    mine = lib.root / "kits" / "trail-kit.md"
    notes = lib.root / "kits" / "my-notes.md"
    for p in (mine, notes):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_page(Page(fm={"type": "kit", "status": "unverified", "customer": "_general"},
                                      title="Written by hand", truth="- mine")), encoding="utf-8")
    before = (mine.read_bytes(), notes.read_bytes())
    reps = lib.run()
    assert (mine.read_bytes(), notes.read_bytes()) == before
    assert reps["kit"].warnings == ["kits/trail-kit.md was not generated by Manifold and was left alone"]
    assert reps["kit"].written == ["kits/camp-kit.md"]
    make_workbook(lib.data, kits=KITS[1:])
    assert lib.run()["kit"].retired == [] and notes.read_bytes() == before[1]


def test_two_rows_that_give_one_page_keep_the_first(lib):
    make_workbook(lib.data, kits=KITS + [{"kit_id": "Trail Kit", "name": "A second trail kit"}])
    reps = lib.run()
    assert reps["kit"].warnings == ["kits/trail-kit.md: more than one row gives this page; the first one was kept"]
    assert lib.page("kits/trail-kit.md").title == "Trail Kit"


def test_fields_limits_and_orders_what_is_shown(lib):
    lib.set(types={"kit": {**lib.keys["types"]["kit"], "fields": ["size", "summary"]}})
    lib.run()
    body = lib.text("kits/trail-kit.md").split("### Fields\n")[1].split("\n\n### ")[0]
    assert body == "**size:** small\n\n**summary:** Everything for a day walk."


def test_the_named_features_shape_a_page(lib):
    make_workbook(lib.data, kits=[{**KITS[0], "state": "Checked", "checked_by": "Jordan Lee", "part_ids": "p-1; p-9"},
                                  {**KITS[1], "state": "draft"}])
    import openpyxl
    wb = openpyxl.load_workbook(lib.data / "Field Guide.xlsx")
    ws = wb.create_sheet("Parts")
    ws.append(["part_id", "label"])
    ws.append(["p-1", "A brass ring"])
    wb.save(lib.data / "Field Guide.xlsx")
    lib.set(org_name="Contoso Ltd", types={"kit": {
        **lib.keys["types"]["kit"], "title_from_id": True, "aliases": ["name", "kit_id"],
        "embed": {"part_ids": {"sheet": "Parts", "id": "part_id", "show": "label", "label": "parts"}},
        "review_fields": ["state", "checked_by"], "front_matter": {"size": "size", "review_state": "state"},
        "verified_when": {"field": "state", "value": "checked"},
        "boilerplate": "> From {org_name}'s field guide, kept by {owner_name}."}})
    reps = lib.run()
    page, text = lib.page("kits/trail-kit.md"), lib.text("kits/trail-kit.md")
    assert page.title == "Trail kit" and page.fm["aliases"] == ["Trail kit", "Trail Kit", "trail-kit"]
    assert page.fm["status"] == "verified" and page.fm["size"] == "small" and page.fm["review_state"] == "Checked"
    assert lib.page("kits/camp-kit.md").fm["status"] == "unverified"
    assert "> From Contoso Ltd's field guide, kept by Avery Stone.\n\n### Fields" in text
    assert "**name:** Trail Kit" in text                                    # shown, because the title comes from the id
    assert "**parts:**\n- A brass ring\n- p-9 (row not found in Parts)" in text and "part_ids" not in text
    assert "### Review status\n**state:** Checked\n\n**checked_by:** Jordan Lee\n\n### Linked from" in text
    assert "**state:**" not in text.split("### Review status")[0] and reps["kit"].warnings == []
    assert "### Review status\n**state:** draft\n\n### Linked from" in lib.text("kits/camp-kit.md")


def test_an_embed_whose_sheet_is_missing_warns_once_and_the_page_is_still_written(lib):
    make_workbook(lib.data, kits=[{**KITS[0], "part_ids": "p-1"}, {**KITS[1], "part_ids": "p-2"}])
    lib.set(types={"kit": {**lib.keys["types"]["kit"],
                           "embed": {"part_ids": {"sheet": "Parts", "id": "part_id", "show": "label"}}}})
    reps = lib.run()
    assert reps["kit"].warnings == ["embed part_ids: SourceError: sheet Parts is missing from Field Guide.xlsx"]
    assert "**part_ids:**\n- p-1 (row not found in Parts)" in lib.text("kits/trail-kit.md")


def test_the_workbook_is_opened_once_for_all_the_types_that_read_it(lib, monkeypatch):
    import openpyxl
    opened, real = [], openpyxl.load_workbook
    monkeypatch.setattr(openpyxl, "load_workbook", lambda *a, **k: opened.append(a[0]) or real(*a, **k))
    lib.run()
    assert len(opened) == 1


def test_a_type_with_another_name_gets_the_page_offering_gets(tmp_path, monkeypatch):
    """No code looks at a type's name: the offering declaration, under the name `service`, writes the same page."""
    import manifold_declare
    from fixtures.make_catalog import make_catalog, write_engagement
    pages = {}
    for name in ("offering", "service"):
        base = tmp_path / name
        root = base / "brain"
        base.mkdir()
        book = make_catalog(base)
        os.utime(book, (BOOK_TIME, BOOK_TIME))
        write_engagement(root, "Fabrikam", "portal-discovery", offers=["starter-review"], hours="120")
        types = {}
        if name == "service":
            mine = json.loads(json.dumps(manifold_declare.DEFAULT_TYPES).replace('"offering"', '"service"'))
            types = {"offering": None, "service": mine["service"], "problem": mine["problem"]}
        cfg = base / "config.json"
        cfg.write_text(json.dumps({"brain_dir": str(root), "owner_name": "Avery Stone", "timezone": "America/Chicago",
                                   "state_dir": str(base / "state"), "types": types,
                                   "sources": {"catalog": {"kind": "xlsx-sheet", "path": str(book)}}}), encoding="utf-8")
        monkeypatch.setenv("MANIFOLD_CONFIG", str(cfg))
        reps = mt.run_types(root, mc.load_config(), now=NOW)
        assert sorted(r.name for r in reps) == sorted([name, "problem"]) and not [r for r in reps if r.skipped]
        pages[name] = (root / "offerings" / "starter-review.md").read_text(encoding="utf-8")
    assert "type: offering\n" in pages["offering"] and "(Fabrikam, 120 hours)" in pages["offering"]
    assert "**proof:**\n- p-ok statement" in pages["offering"] and "### Review status\n" in pages["offering"]
    assert pages["service"] == pages["offering"].replace("type: offering\n", "type: service\n")


# ---------------------------------------------------------------- one bad type leaves the others alone

def log_of(lib, now=NOW, **kw):
    lines = []
    mt.stage(lib.root, lib.cfg, lines.append, now, **kw)
    return lines


def test_the_stage_logs_one_line_per_type_and_then_its_warnings(lib):
    lib.customer("Contoso Ltd")
    assert log_of(lib) == [
        "types: kit: written 2, unchanged 0, retired 0, warnings 0",
        "types: tool: written 2, unchanged 0, retired 0, warnings 0",
        "types: order: written 2, unchanged 0, retired 0, warnings 1",
        "  types: order: buyer 'Wingtip Toys' matches no customer; its pages are filed under _general",
        "types: venue: written 2, unchanged 0, retired 0, warnings 0"]


def test_a_missing_sheet_skips_that_type_and_changes_no_page(lib):
    lib.run()
    before = lib.tree()
    make_workbook(lib.data, tools=None)
    lib.age_files()
    lines = log_of(lib)
    assert lib.tree() == before                     # kit pages keep the lines that came from the tool rows
    assert lines[1] == ("types: tool: skipped (SourceError: sheet Tools is missing from Field Guide.xlsx); "
                        "its pages were left as they are")
    assert lines[0] == "types: kit: written 0, unchanged 2, retired 0, warnings 0"
    assert len([ln for ln in lines if not ln.startswith(" ")]) == 4


def test_a_missing_folder_and_a_missing_file_each_skip_only_their_type(lib):
    lib.run()
    before = lib.tree()
    (lib.data / "orders" / "orders-2026-11-30.json").unlink()
    (lib.data / "orders").rmdir()
    (lib.data / "venues.csv").unlink()
    lines = log_of(lib)
    assert lib.tree() == before
    assert "types: order: skipped (SourceError: folder %s does not exist); its pages were left as they are" % (lib.data / "orders") in lines
    assert [ln for ln in lines if ln.startswith("types: venue: skipped (FileNotFoundError")]
    assert "types: kit: written 0, unchanged 2, retired 0, warnings 0" in lines


def test_an_empty_snapshot_warns_and_changes_no_page(lib):
    lib.run()
    before = lib.tree()
    make_snapshot(lib.data / "orders", "2026-12-01", orders=[])
    lines = log_of(lib)
    assert lib.tree() == before
    assert "types: order: written 0, unchanged 0, retired 0, warnings 1" in lines
    assert "  types: order: no rows were read from orders-2026-12-01.json; its pages were left as they are" in lines


def test_a_snapshot_that_is_not_json_skips_only_its_type(lib):
    lib.run()
    before = lib.tree()
    (lib.data / "orders" / "orders-2026-12-01.json").write_text("{not json", encoding="utf-8")
    lines = log_of(lib)
    assert lib.tree() == before and [ln for ln in lines if ln.startswith("types: order: skipped (JSONDecodeError")]


def test_a_bad_declaration_is_logged_and_the_other_types_still_run(lib):
    lib.run()
    before = lib.tree()
    lib.set(types={"venue": {"source": "venues", "folder": "people", "id": "venue_id"},
                   "depot": {"source": "nowhere", "folder": "depots", "id": "depot_id"}})
    lines = log_of(lib)
    assert lib.tree() == before and not (lib.root / "people").exists() and not (lib.root / "depots").exists()
    assert lines[:2] == ["types: type venue: folder people is a built-in folder; skipped",
                         "types: type depot: source nowhere is not declared; skipped"]
    assert [ln.split(":")[1].strip() for ln in lines[2:] if not ln.startswith(" ")] == ["kit", "tool", "order"]


def test_a_type_that_fails_while_writing_is_skipped_and_the_next_one_runs(lib, monkeypatch):
    real = mt._Run.render

    def boom(self, name, row, rep, failed):
        if name == "tool":
            raise RuntimeError("no room")
        return real(self, name, row, rep, failed)

    monkeypatch.setattr(mt._Run, "render", boom)
    lines = log_of(lib)
    assert "types: tool: skipped (RuntimeError: no room); its pages were left as they are" in lines
    assert not (lib.root / "tools").exists() and (lib.root / "venues" / "hall-1.md").exists()


def test_the_stage_is_off_when_no_generated_type_has_a_source(tmp_path, monkeypatch):
    cfg = {"brain_dir": str(tmp_path / "brain"), "owner_name": "Avery Stone", "timezone": "America/Chicago",
           "types": {"decision": {"folder": "decisions"}}}
    assert mt.stage(tmp_path / "brain", cfg, print) == []
    lines = []
    mt.stage(tmp_path / "brain", cfg, lines.append)
    assert lines == ["types: off (no generated type has a source)"]
    quiet = []
    mt.stage(tmp_path / "brain", {**cfg, "types": {"decision": {"folder": "people"}}, "catalog_map": {"x": 1}},
             quiet.append, nightly=False)
    assert quiet == []


def test_the_command_runs_the_stage_and_prints_its_lines(lib, capsys, monkeypatch):
    monkeypatch.setattr("sys.argv", ["manifold_types.py"])
    assert mt.main() == 0
    out = capsys.readouterr().out
    assert "types: kit: written 2, unchanged 0, retired 0, warnings 0" in out and (lib.root / "kits" / "trail-kit.md").exists()


def test_a_link_that_differs_from_the_row_id_only_in_case_or_spacing_still_lists_back(lib):
    make_workbook(lib.data, tools=[{**TOOLS[0], "kit_ids": "Trail Kit"}, TOOLS[1]])
    lib.run()
    assert "- [Compass](../tools/compass.md) (tool)" in lib.text("kits/trail-kit.md").split("### Linked from\n")[1]


def test_a_curated_page_naming_a_generated_page_in_another_case_is_listed_on_it(lib):
    p = lib.root / "patterns" / "pack-light.md"
    p.parent.mkdir(parents=True)
    p.write_text(render_page(Page(fm={"type": "pattern", "status": "unverified", "customer": "_general",
                                      "kit": "Trail-Kit"}, title="Pack light", truth="- x")), encoding="utf-8")
    lib.run()
    assert "- [Pack light](../patterns/pack-light.md) (_general)" in lib.text("kits/trail-kit.md")
