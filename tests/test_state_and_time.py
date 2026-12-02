import importlib.util
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from manifold_inbox import read_finding, write_finding
from manifold_pages import Page, render_page

BIN = Path(__file__).resolve().parent.parent / "bin"


def set_config(tmp_path, monkeypatch, **kw):
    cfg = {"brain_dir": str(tmp_path / "lib"), "owner_name": "Avery Stone", "timezone": "Asia/Tokyo",
           "state_dir": str(tmp_path / "st")}
    cfg.update(kw)
    p = tmp_path / "tz-config.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setenv("MANIFOLD_CONFIG", str(p))
    return p


def test_finding_time_follows_the_configured_timezone(tmp_path, monkeypatch):
    set_config(tmp_path, monkeypatch, timezone_label="JST")
    p = write_finding(tmp_path / "lib", text="hello", source="t", now=datetime(2026, 1, 5, 15, 0, tzinfo=timezone.utc))
    assert p.name.startswith("2026-01-06-000000-")
    assert read_finding(p, tmp_path / "lib").created == "2026-01-06 00:00 JST"


def test_no_label_writes_no_suffix(tmp_path, monkeypatch):
    set_config(tmp_path, monkeypatch)
    p = write_finding(tmp_path / "lib", text="hello", source="t", now=datetime(2026, 1, 5, 15, 0, tzinfo=timezone.utc))
    assert read_finding(p, tmp_path / "lib").created == "2026-01-06 00:00"


def test_mcp_reads_a_labelled_stamp_and_keeps_its_index_in_the_state_folder(tmp_path, monkeypatch):
    set_config(tmp_path, monkeypatch, timezone_label="JST")
    (tmp_path / "lib").mkdir()
    spec = importlib.util.spec_from_file_location("brain_mcp_tz", str(BIN / "brain-mcp.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.age_days("2020-01-01 00:00 JST", time.time()) > 1000     # parsed, not the file-time fallback
    assert mod.DB == tmp_path / "st" / "index.db"


def test_private_dir_defaults_under_the_state_folder(tmp_path, monkeypatch):
    set_config(tmp_path, monkeypatch)
    from manifold_private import private_dir
    assert private_dir() == tmp_path / "st" / "private"


def test_seed_cli_names_the_missing_map_key(tmp_path, monkeypatch):
    set_config(tmp_path, monkeypatch, customers_dir=str(tmp_path / "Customers"),
               d365_org="https://example.crm.dynamics.com")
    (tmp_path / "Customers").mkdir()
    opps = tmp_path / "opps.json"
    opps.write_text('{"opportunities": []}', encoding="utf-8")
    import manifold_seed
    with pytest.raises(SystemExit, match="customer_map_path"):
        manifold_seed.main(["--seed", "--opps", str(opps)])


def test_nightly_keeps_everything_out_of_the_home_folder(tmp_path, monkeypatch):
    cfg = set_config(tmp_path, monkeypatch, timezone="America/Chicago")
    note = tmp_path / "lib" / "notes" / "_general" / "a.md"
    note.parent.mkdir(parents=True)
    note.write_text(render_page(Page(fm={"type": "note", "status": "unverified", "customer": "_general"},
                                     title="A", truth="x")), encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), MANIFOLD_CONFIG=str(cfg))
    r = subprocess.run([sys.executable, str(BIN / "manifold-nightly.py")], capture_output=True, text=True,
                       timeout=120, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert list(home.iterdir()) == []
    st = tmp_path / "st"
    assert (st / "index.db").exists() and (st / "logs" / "nightly.log").exists() and (st / "state.lock").exists()
