import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from manifold_pages import Page, render_page

BIN = Path(__file__).resolve().parent.parent / "bin"
FINDING = ("---\ntype: inbox-finding\nstatus: unverified\npage: new\ncustomer: _general\nsurface: chat\n"
           "source: test\ncreated: 2026-11-24 16:40\n---\n\n# Remember the plan\n\nThe plan is phased.\n")


class Minimal:
    """A brain with only the required keys set: every adapter is off."""

    def __init__(self, tmp_path, **extra):
        self.lib = tmp_path / "lib"
        self.state = tmp_path / "state"
        note = self.lib / "notes" / "_general" / "a.md"
        note.parent.mkdir(parents=True)
        note.write_text(render_page(Page(fm={"type": "note", "status": "unverified", "customer": "_general"},
                                         title="A", truth="x")), encoding="utf-8")
        (self.lib / "inbox").mkdir()
        (self.lib / "inbox" / "2026-11-24-164000-chat-remember-the-plan.md").write_text(FINDING, encoding="utf-8")
        cfg = {"brain_dir": str(self.lib), "owner_name": "Avery Stone", "timezone": "America/Chicago",
               "state_dir": str(self.state)}
        cfg.update(extra)
        self.cfg = tmp_path / "minimal.json"
        self.cfg.write_text(json.dumps(cfg), encoding="utf-8")

    def run(self, script, *args, pythonpath=None):
        env = dict(os.environ, MANIFOLD_CONFIG=str(self.cfg))
        if pythonpath:
            env["PYTHONPATH"] = os.pathsep.join([str(pythonpath), env.get("PYTHONPATH", "")]).rstrip(os.pathsep)
        return subprocess.run([sys.executable, str(BIN / script), *args], capture_output=True, text=True,
                              timeout=120, env=env)

    def log(self, name):
        return (self.state / "logs" / name).read_text(encoding="utf-8")


def poison(tmp_path):
    d = tmp_path / "poison"
    d.mkdir()
    (d / "openpyxl.py").write_text('raise ImportError("openpyxl is not installed here")\n', encoding="utf-8")
    return d


def test_nightly_runs_with_every_adapter_off(tmp_path):
    m = Minimal(tmp_path)
    r = m.run("manifold-nightly.py")
    assert r.returncode == 0, r.stdout + r.stderr
    log = m.log("nightly.log")
    assert "merge: merged 1" in log
    assert "catalog: off (catalog_path is not set)" in log
    assert "le" + "ak" not in log.lower()
    assert "failed" not in log and "ERROR" not in log
    assert (m.lib / "notes" / "_general" / "2026-11-24 Remember the plan.md").exists()
    assert "documents: off (customers_dir is not set)" in log and "mirror: off (mirror_dir is not set)" in log
    assert len(list((m.lib / "ops" / "morning").glob("*.md"))) == 1
    assert not (m.lib / "documents").exists()


def test_nightly_with_the_catalog_off_does_not_need_openpyxl(tmp_path):
    m = Minimal(tmp_path)
    r = m.run("manifold-nightly.py", pythonpath=poison(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "catalog: off" in m.log("nightly.log")


def test_nightly_with_the_catalog_on_reports_a_missing_openpyxl_and_carries_on(tmp_path):
    m = Minimal(tmp_path, catalog_path=str(tmp_path / "Offer Catalog.xlsx"))
    r = m.run("manifold-nightly.py", pythonpath=poison(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "catalog: failed (ImportError" in m.log("nightly.log")


def test_brain_sync_with_no_stores_does_nothing_and_exits_clean(tmp_path):
    m = Minimal(tmp_path)
    r = m.run("brain-sync.py")
    assert r.returncode == 0, r.stdout + r.stderr
    log = m.log("sync.log")
    assert "done" in log and "catalog" not in log
    assert json.loads((m.state / "state.json").read_text(encoding="utf-8")) == {}
    assert not (m.lib / "sessions").exists()


def test_catalog_cli_says_the_adapter_is_off(tmp_path, monkeypatch):
    m = Minimal(tmp_path)
    monkeypatch.setenv("MANIFOLD_CONFIG", str(m.cfg))
    import manifold_catalog
    with pytest.raises(SystemExit, match="catalog_path is not set"):
        manifold_catalog.main()


def test_seed_cli_says_the_customer_folders_are_not_configured(tmp_path, monkeypatch):
    m = Minimal(tmp_path)
    monkeypatch.setenv("MANIFOLD_CONFIG", str(m.cfg))
    opps = tmp_path / "opps.json"
    opps.write_text('{"opportunities": []}', encoding="utf-8")
    import manifold_seed
    with pytest.raises(SystemExit, match="customers_dir is not set"):
        manifold_seed.main(["--propose-map", "--opps", str(opps)])


def _config(tmp_path, monkeypatch, **extra):
    cfg = {"brain_dir": str(tmp_path / "brain"), "owner_name": "Avery Stone", "timezone": "America/Chicago",
           "state_dir": str(tmp_path / "state")}
    cfg.update(extra)
    p = tmp_path / "adapter config.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setenv("MANIFOLD_CONFIG", str(p))


def _seed_inputs(tmp_path, **opp_extra):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    customers = tmp_path / "Customers"
    (customers / "Fabrikam").mkdir(parents=True)
    opp = {"opportunity_id": "o1", "name": "Fabrikam Portal Discovery", "account_id": "a1",
           "account_name": "Fabrikam Group, LLC", "state": "open", "stage": "2-Qualify", "estimated_value": 50000.0,
           "close_date": "2027-01-29", "owner_role": "presales_architect", **opp_extra}
    cmap = {"customers": {"Fabrikam": {"account_ids": ["a1"], "account_names": ["Fabrikam Group, LLC"], "domains": [],
                                       "aliases": [], "projects": {}}}}
    return tmp_path / "brain", [opp], cmap, customers, datetime(2026, 11, 25, 9, 0, tzinfo=ZoneInfo("America/Chicago"))


def test_seeding_without_d365_org_is_a_clear_error_and_writes_nothing(tmp_path, monkeypatch):
    from manifold_seed import seed
    _config(tmp_path, monkeypatch, customers_dir=str(tmp_path / "Customers"))
    root, opps, cmap, customers, now = _seed_inputs(tmp_path)
    with pytest.raises(ValueError, match="d365_org is not set in the config; seeding from a D365 export needs it"):
        seed(root, opps, cmap, customers, now)
    assert not root.exists()


def test_seeding_copies_the_role_field_the_config_names(tmp_path, monkeypatch):
    from manifold_pages import parse_page
    from manifold_seed import seed
    _config(tmp_path, monkeypatch, customers_dir=str(tmp_path / "Customers"),
            d365_org="https://example.crm.dynamics.com", role_field="presales_role")
    root, opps, cmap, customers, now = _seed_inputs(tmp_path, presales_role="solution_architect")
    rep = seed(root, opps, cmap, customers, now)
    rel = "customers/Fabrikam/engagements/fabrikam-portal-discovery.md"
    assert rel in rep.created
    fm = parse_page((root / rel).read_text(encoding="utf-8")).fm
    assert fm["presales_role"] == "solution_architect" and "owner_role" not in fm


@pytest.mark.parametrize("org, says", [("Contoso Ltd", "Contoso Ltd's"), (None, "your organization's")])
def test_catalog_boilerplate_fills_org_name(tmp_path, monkeypatch, org, says):
    from fixtures.make_catalog import make_catalog
    from manifold_catalog import load_catalog, render_offer
    _config(tmp_path, monkeypatch, **({"org_name": org} if org else {}))
    cat = load_catalog(make_catalog(tmp_path))
    want = "> Generated from %s offer catalog. Do not edit this page; ask Claude to change the catalog." % says
    assert cat.boilerplate == want
    assert want in render_offer(cat.offers[0], cat, [])
    assert "{org_name}" not in render_offer(cat.offers[0], cat, [])
