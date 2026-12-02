import importlib.util
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from manifold_documents import candidate_files, compile_kinds, document_id, register_documents
from manifold_inbox import write_finding
from manifold_merge import merge_inbox
from manifold_pages import page_path, parse_page, render_page

ET = ZoneInfo("America/New_York")
NOW = datetime(2026, 11, 25, 3, 30, 0, tzinfo=ET)
STAMP = 1_768_000_000                 # a fixed file time, so the date line is known
PLAN = "Fabrikam Inc/Discovery/Fabrikam rollout plan.docx"


def put(cust, rel, stamp=STAMP):
    p = cust / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"not a real document; only its name and date are read")
    os.utime(p, (stamp, stamp))
    return p


@pytest.fixture
def cust(tmp_path):
    c = tmp_path / "Customers"
    put(c, PLAN)
    put(c, "Fabrikam Inc/Discovery/~$Fabrikam rollout plan.docx")
    put(c, "Fabrikam Inc/Discovery/notes.md")
    put(c, "Fabrikam Inc/.hidden/secret.docx")
    put(c, "loose at the top.docx")
    return c


def stub(root, rel=PLAN):
    return root / page_path("document", document_id(rel))


def test_the_document_page_path():
    assert page_path("document", "fabrikam-inc-plan-ab12cd") == "documents/fabrikam-inc-plan-ab12cd.md"
    did = document_id(PLAN)
    assert did.startswith("fabrikam-inc-fabrikam-rollout-plan-") and len(did.rsplit("-", 1)[1]) == 6 and len(did) <= 60
    assert document_id(PLAN) == did and document_id("Fabrikam Inc/Other/Fabrikam rollout plan.docx") != did


def test_only_deliverable_files_under_a_customer_folder_are_candidates(cust):
    got = [(c, rel, kind) for c, rel, _, kind in candidate_files(cust, compile_kinds({}))]
    assert got == [("Fabrikam Inc", PLAN, "document")]


def test_a_stub_is_metadata_only(brain_root, cust):
    rep = register_documents(brain_root, cust, {}, NOW)
    assert rep.created == [page_path("document", document_id(PLAN))] and rep.updated == [] and rep.warnings == []
    page = parse_page(stub(brain_root).read_text(encoding="utf-8"))
    date = datetime.fromtimestamp(STAMP, ET).strftime("%Y-%m-%d")
    assert page.title == "Fabrikam rollout plan"
    assert page.fm["type"] == "document" and page.fm["status"] == "unverified" and page.fm["generated"] == "true"
    assert page.fm["customer"] == "Fabrikam Inc" and page.fm["kind"] == "document" and page.fm["doc_status"] == "found"
    assert page.fm["date"] == date and page.fm["location"] == "Customers/" + PLAN
    assert page.truth == "- Kind: document\n- Date: %s\n- Status: found\n- Location: Customers/%s" % (date, PLAN)
    assert len(page.timeline) == 1 and page.timeline[0].endswith("registered (source: nightly, Customers/%s)" % PLAN)


def test_a_second_run_writes_nothing(brain_root, cust):
    register_documents(brain_root, cust, {}, NOW)
    before = stub(brain_root).read_bytes()
    rep = register_documents(brain_root, cust, {}, NOW)
    assert (rep.created, rep.updated, rep.unchanged, rep.missing) == ([], [], 1, [])
    assert stub(brain_root).read_bytes() == before


def test_document_kinds_decide_what_is_registered_and_its_kind(brain_root, cust):
    put(cust, "Fabrikam Inc/Discovery/Fabrikam proposal v2.docx")
    rep = register_documents(brain_root, cust, {"proposal": ["proposal"]}, NOW)
    assert len(rep.created) == 1
    page = parse_page((brain_root / rep.created[0]).read_text(encoding="utf-8"))
    assert page.title == "Fabrikam proposal v2" and page.fm["kind"] == "proposal" and "- Kind: proposal" in page.truth
    assert not stub(brain_root).exists()


def test_a_changed_file_updates_the_stub_and_keeps_its_timeline(brain_root, cust):
    register_documents(brain_root, cust, {}, NOW)
    page = parse_page(stub(brain_root).read_text(encoding="utf-8"))
    page.timeline.insert(0, "- 2026-11-25 09:00: built from [[patterns/phased-rollout]] (source: the owner)")
    stub(brain_root).write_text(render_page(page), encoding="utf-8")
    put(cust, PLAN, STAMP + 5 * 86400)
    rep = register_documents(brain_root, cust, {}, NOW)
    assert rep.updated == [page_path("document", document_id(PLAN))] and rep.created == []
    after = parse_page(stub(brain_root).read_text(encoding="utf-8"))
    assert after.fm["date"] == datetime.fromtimestamp(STAMP + 5 * 86400, ET).strftime("%Y-%m-%d")
    assert len(after.timeline) == 2 and "built from [[patterns/phased-rollout]]" in after.timeline[0]


def test_a_status_the_owner_wrote_is_kept(brain_root, cust):
    register_documents(brain_root, cust, {}, NOW)
    page = parse_page(stub(brain_root).read_text(encoding="utf-8"))
    page.fm["doc_status"] = "sent"
    stub(brain_root).write_text(render_page(page), encoding="utf-8")
    register_documents(brain_root, cust, {}, NOW)
    after = parse_page(stub(brain_root).read_text(encoding="utf-8"))
    assert after.fm["doc_status"] == "sent" and "- Status: sent" in after.truth


def test_a_file_that_goes_away_is_marked_missing_and_found_again(brain_root, cust):
    register_documents(brain_root, cust, {}, NOW)
    (cust / PLAN).unlink()
    rep = register_documents(brain_root, cust, {}, NOW)
    assert rep.missing == [page_path("document", document_id(PLAN))]
    assert parse_page(stub(brain_root).read_text(encoding="utf-8")).fm["doc_status"] == "missing"
    put(cust, PLAN)
    register_documents(brain_root, cust, {}, NOW)
    assert parse_page(stub(brain_root).read_text(encoding="utf-8")).fm["doc_status"] == "found"


def test_most_files_vanishing_at_once_is_refused(brain_root, cust):
    names = ["Fabrikam Inc/Discovery/doc %d.docx" % i for i in range(5)]
    for n in names:
        put(cust, n)
    register_documents(brain_root, cust, {}, NOW)                       # six stubs
    for n in names[:4]:
        (cust / n).unlink()
    rep = register_documents(brain_root, cust, {}, NOW)
    assert rep.missing == [] and any("refused to mark 4 of 6" in w for w in rep.warnings)


def test_an_unsynced_customers_folder_registers_and_marks_nothing(brain_root, tmp_path, cust):
    register_documents(brain_root, cust, {}, NOW)
    rep = register_documents(brain_root, tmp_path / "not there", {}, NOW)
    assert rep.created == rep.missing == [] and len(rep.warnings) == 1
    assert parse_page(stub(brain_root).read_text(encoding="utf-8")).fm["doc_status"] == "found"


def test_a_built_from_line_reaches_the_stub_through_the_merge(brain_root, cust):
    rep = register_documents(brain_root, cust, {}, NOW)
    write_finding(brain_root, text="built from [[patterns/phased-rollout]]", source="the owner", page=rep.created[0],
                  customer="Fabrikam Inc", now=NOW)
    merged = merge_inbox(brain_root)
    assert len(merged.merged) == 1 and merged.held == []
    assert "built from [[patterns/phased-rollout]]" in parse_page(stub(brain_root).read_text(encoding="utf-8")).timeline[0]


def test_search_takes_document_as_a_type(brain_root, cust, tmp_path):
    spec = importlib.util.spec_from_file_location(
        "brain_mcp_documents_test", str(Path(__file__).resolve().parent.parent / "bin" / "brain-mcp.py"))
    mcp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mcp)
    mcp.DB = tmp_path / "index.db"
    register_documents(brain_root, cust, {}, NOW)
    res = mcp.do_search("rollout plan", type="document")
    assert [r["type"] for r in res] == ["document"] and res[0]["customer"] == "Fabrikam Inc"
    assert "document" in mcp.TOOLS["search"][1]["inputSchema"]["properties"]["type"]["description"]


def test_a_status_the_owner_wrote_is_kept_when_the_file_goes_away(brain_root, cust):
    register_documents(brain_root, cust, {}, NOW)
    page = parse_page(stub(brain_root).read_text(encoding="utf-8"))
    page.fm["doc_status"] = "sent"
    stub(brain_root).write_text(render_page(page), encoding="utf-8")
    (cust / PLAN).unlink()
    rep = register_documents(brain_root, cust, {}, NOW)
    after = parse_page(stub(brain_root).read_text(encoding="utf-8"))
    assert rep.missing == [] and after.fm["doc_status"] == "sent"
    put(cust, PLAN)
    register_documents(brain_root, cust, {}, NOW)
    back = parse_page(stub(brain_root).read_text(encoding="utf-8"))
    assert back.fm["doc_status"] == "sent" and "- Status: sent" in back.truth


def test_a_stub_with_no_status_is_marked_missing(brain_root, cust):
    register_documents(brain_root, cust, {}, NOW)
    page = parse_page(stub(brain_root).read_text(encoding="utf-8"))
    del page.fm["doc_status"]
    stub(brain_root).write_text(render_page(page), encoding="utf-8")
    (cust / PLAN).unlink()
    rep = register_documents(brain_root, cust, {}, NOW)
    assert rep.missing == [page_path("document", document_id(PLAN))]
    assert parse_page(stub(brain_root).read_text(encoding="utf-8")).fm["doc_status"] == "missing"
