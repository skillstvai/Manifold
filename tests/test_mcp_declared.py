"""The MCP server and declared types: search by type, get, pending findings, and writes into curated folders."""
import importlib.util
import json
from pathlib import Path

import pytest

import manifold_config as mc
import manifold_declare
import manifold_types
from fixtures.make_sources import make_all
from manifold_merge import merge_inbox
from manifold_pages import Page, parse_page, render_page

BIN = Path(__file__).resolve().parent.parent / "bin"
CURATED = {"decision": {"folder": "decisions"}, "risk": {"folder": "risks", "scope": "customer"}}


def load_mcp(tmp_path, monkeypatch, name, **keys):
    """Write a config with these keys, generate what it declares, and load the server on it."""
    root = tmp_path / "brain"
    root.mkdir(exist_ok=True)
    cfg = tmp_path / ("%s.json" % name)
    cfg.write_text(json.dumps({"brain_dir": str(root), "owner_name": "Test Owner", "timezone": "America/New_York",
                               "timezone_label": "ET", "state_dir": str(tmp_path / "state"),
                               "private_dir": str(tmp_path / "private"), **keys}), encoding="utf-8")
    monkeypatch.setenv("MANIFOLD_CONFIG", str(cfg))
    spec = importlib.util.spec_from_file_location("brain_mcp_" + name, str(BIN / "brain-mcp.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.DB = tmp_path / ("%s.db" % name)
    return mod


@pytest.fixture
def lib(tmp_path, monkeypatch):
    """A library with four generated types, two curated ones and one customer."""
    keys = make_all(tmp_path / "data")
    keys["types"].update(CURATED, offering=None, problem=None)
    mcp = load_mcp(tmp_path, monkeypatch, "declared", **keys)
    root = tmp_path / "brain"
    for rel, fm in (("customers/Contoso Ltd/customer.md", {"type": "customer", "customer": "Contoso Ltd"}),
                    ("decisions/move-the-cutover.md", {"type": "decision", "customer": "_general"}),
                    ("customers/Contoso Ltd/risks/late-data.md", {"type": "risk", "customer": "Contoso Ltd"})):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_page(Page(fm={"status": "unverified", **fm}, title=p.stem.replace("-", " ").capitalize(),
                                      truth="- Finance cutover follows quarter close.")), encoding="utf-8")
    manifold_types.run_types(root, mc.load_config())
    return mcp, root


def types_of():
    return manifold_declare.declared(mc.load_config()).types


def test_the_type_filter_lists_the_built_in_types_and_the_declared_ones(lib, tmp_path, monkeypatch):
    mcp, _ = lib
    said = mcp.TOOLS["search"][1]["inputSchema"]["properties"]["type"]["description"]
    assert said == ("Optional page type. Built in: customer, engagement, person, pattern, document, note, "
                    "claude-code-session, inbox-finding. Declared in the config: kit, tool, order, venue, decision, risk.")
    assert "kit, tool, order, venue, decision and risk pages, plus inbox findings" in mcp.TOOLS["search"][1]["description"]
    assert "Page types: customer, engagement, person, pattern, document, note, kit, tool, order, venue, decision and risk. " in mcp.INSTRUCTIONS
    (tmp_path / "plain").mkdir()
    plain = load_mcp(tmp_path / "plain", monkeypatch, "plain")
    assert plain.TOOLS["search"][1]["inputSchema"]["properties"]["type"]["description"].endswith(
        "Declared in the config: offering, problem.")
    none = load_mcp(tmp_path / "plain", monkeypatch, "none", types={"offering": None, "problem": None})
    assert none.TOOLS["search"][1]["inputSchema"]["properties"]["type"]["description"].endswith("Declared in the config: none.")


def test_search_takes_any_declared_type_as_its_filter(lib):
    mcp, _ = lib
    kits = mcp.do_search("kit", type="kit")
    assert kits and {r["type"] for r in kits} == {"kit"} and {r["id"] for r in kits} == {"kits/trail-kit.md", "kits/camp-kit.md"}
    assert [r["id"] for r in mcp.do_search("cutover", type="decision")] == ["decisions/move-the-cutover.md"]
    assert [r["id"] for r in mcp.do_search("cutover", type="risk")] == ["customers/Contoso Ltd/risks/late-data.md"]
    assert mcp.do_search("cutover", type="kit") == []
    out = mcp.tool_search({"query": "spring walk", "type": "order"})
    assert "id: orders/ord-1.md | customer: Contoso Ltd | level: unverified | source: orders-2026-11-30.json, dated 2026-11-30" in out


def test_a_search_narrowed_to_a_customer_finds_its_generated_pages(lib):
    mcp, _ = lib
    assert [r["id"] for r in mcp.do_search("kits", customer="Contoso Ltd", type="order")] == ["orders/ord-1.md"]
    assert [r["id"] for r in mcp.do_search("kits", customer="_general", type="order")] == ["orders/ord-2.md"]


def test_get_reads_generated_and_curated_declared_pages(lib):
    mcp, _ = lib
    kit = mcp.tool_get({"id": "kits/trail-kit.md"})
    assert kit.startswith("[Manifold page] id: kits/trail-kit.md\nlevel: unverified | source: Field Guide.xlsx, modified ")
    assert "**tool_ids:** [compass](../tools/compass.md), [map-case](../tools/map-case.md)" in kit
    assert "- [Compass](../tools/compass.md) (tool)" in kit
    assert "- Finance cutover follows quarter close." in mcp.tool_get({"id": "decisions/move-the-cutover.md"})
    assert "- Finance cutover follows quarter close." in mcp.tool_get({"id": "customers/Contoso Ltd/risks/late-data.md"})
    assert mcp.tool_get({"id": "kits ~ trail-kit.md.docx"}).startswith("[Manifold page] id: kits/trail-kit.md\n")


def test_a_finding_on_a_generated_page_is_held_and_get_shows_it_as_pending(lib):
    mcp, root = lib
    before = (root / "kits" / "trail-kit.md").read_bytes()
    mcp.tool_append_timeline({"id": "kits/trail-kit.md", "entry": "The compass is out of stock."})
    rep = merge_inbox(root, types=types_of())
    assert rep.merged == [] and rep.held[0].reason == "not a mergeable area: kits/trail-kit.md"
    assert (root / "kits" / "trail-kit.md").read_bytes() == before
    out = mcp.tool_get({"id": "kits/trail-kit.md"})
    assert "## Pending findings (inbox, not merged yet)" in out and "The compass is out of stock." in out
    manifold_types.run_types(root, mc.load_config())                    # the next generation leaves the finding be
    assert "The compass is out of stock." in mcp.tool_get({"id": "kits/trail-kit.md"})


@pytest.mark.parametrize("page_id, customer", [("decisions/move-the-cutover.md", "_general"),
                                               ("customers/Contoso Ltd/risks/late-data.md", "Contoso Ltd")])
def test_a_finding_appends_to_a_curated_page_and_search_and_get_find_it(lib, page_id, customer):
    mcp, root = lib
    out = mcp.tool_append_timeline({"id": page_id, "entry": "Payroll moves in the second wave."})
    assert out.startswith("Queued for %s as inbox/" % page_id)
    rep = merge_inbox(root, types=types_of())
    assert len(rep.merged) == 1 and rep.held == []
    page = parse_page((root / page_id).read_text(encoding="utf-8"))
    assert "Payroll moves in the second wave." in page.timeline[0] and page.fm["customer"] == customer
    assert page_id in [r["id"] for r in mcp.do_search("payroll second wave", customer=customer)]
    assert "Payroll moves in the second wave." in mcp.tool_get({"id": page_id})


@pytest.mark.parametrize("page_id, customer, type_name", [
    ("decisions/freeze-in-december.md", "_general", "decision"),
    ("customers/Contoso Ltd/risks/no-test-tenant.md", "Contoso Ltd", "risk")])
def test_a_finding_creates_a_curated_page_and_search_and_get_find_it(lib, page_id, customer, type_name):
    mcp, root = lib
    out = mcp.tool_remember({"text": "No change goes live between the tenth and the new year.", "title": "Change freeze",
                             "page": page_id, "customer": customer})
    assert "Saved to the inbox as inbox/" in out and not (root / page_id).exists()
    rep = merge_inbox(root, types=types_of())
    assert rep.new_pages == [page_id] and rep.held == []
    page = parse_page((root / page_id).read_text(encoding="utf-8"))
    assert (page.title, page.fm["type"], page.fm["customer"]) == ("Change freeze", type_name, customer)
    found = mcp.do_search("change freeze", type=type_name)
    assert [r["id"] for r in found] == [page_id] and found[0]["customer"] == customer
    assert "No change goes live between the tenth and the new year." in mcp.tool_get({"id": page_id})


def test_append_timeline_still_needs_the_page_to_be_there(lib):
    mcp, _ = lib
    with pytest.raises(ValueError, match="no such page: decisions/not-yet.md"):
        mcp.tool_append_timeline({"id": "decisions/not-yet.md", "entry": "x"})


def test_the_index_holds_the_pages_of_every_declared_folder(lib):
    mcp, root = lib
    mcp.reindex(force=True)
    c = mcp.db()
    paths = {r[0] for r in c.execute("SELECT path FROM docs")}
    c.close()
    assert {"kits/trail-kit.md", "tools/compass.md", "orders/ord-1.md", "venues/hall-1.md",
            "decisions/move-the-cutover.md", "customers/Contoso Ltd/risks/late-data.md"} <= paths
