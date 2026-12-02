import os
from datetime import datetime

from manifold_inbox import read_finding
from manifold_pages import parse_page
from manifold_seed import find_deliverables, propose_map, seed
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

NOW = datetime(2026, 11, 25, 9, 0, tzinfo=ET)


def make_customers(tmp_path, spec):
    base = tmp_path / ".Customers"
    for name, subs in spec.items():
        (base / name).mkdir(parents=True, exist_ok=True)
        for s in subs:
            (base / name / s).mkdir(exist_ok=True)
    (base / ".internal").mkdir(exist_ok=True)
    (base / ".tbd").mkdir(exist_ok=True)
    return base


def opp(oid, name, account_id, account_name, state="open"):
    return {"opportunity_id": oid, "name": name, "account_id": account_id, "account_name": account_name,
            "state": state, "stage": "2-Request Pre-Sales Help", "estimated_value": 50000.0,
            "close_date": "2027-01-29", "modified_on": "2026-11-24", "owner_name": "X", "owner_role": "presales_architect"}


def scenario(tmp_path, projects=None):
    projects = projects or {}
    custs = make_customers(tmp_path, {"Fabrikam": [], "Northwind Traders": list(projects.get("Northwind Traders", {}))})
    opps = [opp("o1", "Fabrikam Portal Discovery", "a1", "Fabrikam Group, LLC")]
    cmap = {"customers": {
        "Fabrikam": {"account_ids": ["a1"], "account_names": ["Fabrikam Group, LLC"], "domains": [], "aliases": [], "projects": {}},
        "Northwind Traders": {"account_ids": ["a2"], "account_names": ["Northwind Traders Inc"],
                                "domains": ["northwind-traders.example"], "aliases": [],
                                "projects": projects.get("Northwind Traders", {})}}}
    return tmp_path / "brain", custs, opps, cmap


def make_files(tmp_path, names):
    d = tmp_path / "deliver"
    d.mkdir()
    for i, n in enumerate(names):
        p = d / n
        p.write_text("x")
        os.utime(p, (1_700_000_000 + i, 1_700_000_000 + i))
    (d / "~$deck.pptx").write_text("lock")
    return d


def test_propose_map_matches_names(tmp_path):
    custs = make_customers(tmp_path, {"Fabrikam": [], "Northwind Traders": ["Copilot Skill POV"], "Litware": []})
    opps = [opp("o1", "Fabrikam Portal Discovery", "a1", "Fabrikam Group, LLC"),
            opp("o2", "Copilot Skill POV", "a2", "Northwind Traders Inc"),
            opp("o3", "Thing", "a3", "Unknown Co")]
    m = propose_map(opps, custs)
    assert m["customers"]["Fabrikam"]["account_ids"] == ["a1"]
    assert m["customers"]["Northwind Traders"]["projects"] == {"Copilot Skill POV": "o2"}
    assert m["customers"]["Northwind Traders"]["domains"] == ["northwind-traders.example"]
    assert m["unmatched_accounts"] == ["Unknown Co"] and m["unmatched_folders"] == ["Litware"]


def test_seed_creates_pages(tmp_path):
    root, custs, opps, cmap = scenario(tmp_path)
    rep = seed(root, opps, cmap, custs, NOW)
    assert "customers/Fabrikam/customer.md" in rep.created
    p = parse_page((root / "customers/Fabrikam/engagements/fabrikam-portal-discovery.md").read_text())
    assert p.fm["opportunity_id"] == "o1" and p.fm["state"] == "open" and p.fm["status"] == "unverified"
    assert "source: d365 opportunity o1" in p.timeline[0]


def test_seed_idempotent(tmp_path):
    root, custs, opps, cmap = scenario(tmp_path)
    first = seed(root, opps, cmap, custs, NOW)
    second = seed(root, opps, cmap, custs, NOW)
    assert second.created == [] and second.skipped_existing == len(first.created)


def test_seed_never_overwrites(tmp_path):
    root, custs, opps, cmap = scenario(tmp_path)
    seed(root, opps, cmap, custs, NOW)
    page = root / "customers/Fabrikam/engagements/fabrikam-portal-discovery.md"
    page.write_text(page.read_text() + "\nedited by Avery\n")
    before = page.read_bytes()
    seed(root, opps, cmap, custs, NOW)
    assert page.read_bytes() == before


def test_new_engagement_on_existing_customer_goes_to_inbox(tmp_path):
    root, custs, opps, cmap = scenario(tmp_path)
    seed(root, opps, cmap, custs, NOW)
    rep = seed(root, opps + [opp("o9", "Fabrikam Phase 2", "a1", "Fabrikam Group, LLC")], cmap, custs, NOW)
    assert rep.inbox and read_finding(root / rep.inbox[0], root).page == "customers/Fabrikam/customer.md"


def test_folder_only_engagement(tmp_path):
    root, custs, opps, cmap = scenario(tmp_path, projects={"Northwind Traders": {"AI Starter Kit": None}})
    seed(root, opps, cmap, custs, NOW)
    p = parse_page((root / "customers/Northwind Traders/engagements/northwind-traders-ai-starter-kit.md").read_text())
    assert p.fm["key"] == "folder:Northwind Traders/AI Starter Kit"


def test_unmatched_opp_reported(tmp_path):
    root, custs, opps, cmap = scenario(tmp_path)
    rep = seed(root, opps + [opp("o7", "Mystery", "zz", "Nobody Inc")], cmap, custs, NOW)
    assert rep.unmatched_opps == ["Mystery (Nobody Inc)"]


def test_opportunity_name_with_slash(tmp_path):
    root, custs, opps, cmap = scenario(tmp_path)
    seed(root, [opp("o5", "Copilot / Agents: Phase 1?", "a1", "Fabrikam Group, LLC")], cmap, custs, NOW)
    assert (root / "customers/Fabrikam/engagements/copilot-agents-phase-1.md").exists()


def test_slug_clash_with_different_key_gets_id_suffix(tmp_path):
    root, custs, opps, cmap = scenario(tmp_path)
    seed(root, [opp("o1", "Same Name", "a1", "Fabrikam Group, LLC")], cmap, custs, NOW)
    seed(root, [opp("abcdef123", "Same Name", "a1", "Fabrikam Group, LLC")], cmap, custs, NOW)
    assert (root / "customers/Fabrikam/engagements/same-name-abcdef.md").exists()


def test_find_deliverables_by_configured_kinds(tmp_path):
    d = make_files(tmp_path, ["Plan - X - v2.0.xlsx", "Plan - X - v2.1.xlsx", "X deck.pptx", "X - Agreement - Z.docx",
                              "notes.md"])
    kinds = {"Plan": [r"^plan.*\.xls[mx]$"], "Deck": [r"deck.*\.pptx$"],
             "Agreement": [r"(^|[^a-z])agreement(?![a-z]).*\.docx$"], "Change": [r"change request"]}
    got = find_deliverables(d, kinds)
    assert list(got) == ["Plan", "Deck", "Agreement", "Change"]
    assert got["Plan"] == ["Plan - X - v2.1.xlsx", "Plan - X - v2.0.xlsx"]
    assert got["Deck"] == ["X deck.pptx"] and got["Agreement"] == ["X - Agreement - Z.docx"] and got["Change"] == []


def test_find_deliverables_with_no_kinds_goes_by_file_type(tmp_path):
    d = make_files(tmp_path, ["a.docx", "b.xlsx", "c.pptx", "d.pdf", "notes.md"])
    assert find_deliverables(d) == {"document": ["a.docx"], "pdf": ["d.pdf"], "presentation": ["c.pptx"],
                                    "workbook": ["b.xlsx"]}


def test_customer_without_folder_has_no_folder_reference(tmp_path):
    root, custs, opps, cmap = scenario(tmp_path)
    cmap["customers"]["Coho"] = {"account_ids": ["a9"], "account_names": ["Coho"], "domains": [], "aliases": [], "projects": {}}
    seed(root, [opp("o8", "Coho - Power Pages", "a9", "Coho")], cmap, custs, NOW)
    p = parse_page((root / "customers/Coho/engagements/coho-power-pages.md").read_text())
    assert p.fm["folder"] == "" and "- Folder: not set" in p.truth
    assert not (custs / "Coho").exists()
