import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import manifold_config as mc
from manifold_pages import Page, render_page

BIN = Path(__file__).resolve().parent.parent / "bin"
FINDING = ("---\ntype: inbox-finding\nstatus: unverified\npage: new\ncustomer: _general\nsurface: chat\n"
           "source: test\ncreated: 2026-11-24 16:40\n---\n\n# Remember the plan\n\nThe plan is phased.\n")


def build(tmp_path):
    lib = tmp_path / "OneDrive - Contoso" / "Manifold Library"
    state = tmp_path / "App Data" / "manifold state"
    cfg = tmp_path / "My Configs" / "manifold config.json"
    page = lib / "customers" / "Contoso Ltd" / "customer.md"
    page.parent.mkdir(parents=True)
    page.write_text(render_page(Page(fm={"type": "customer", "status": "unverified", "customer": "Contoso Ltd"},
                                     title="Contoso Ltd", truth="- a")), encoding="utf-8")
    (lib / "inbox").mkdir()
    (lib / "inbox" / "2026-11-24-164000-chat-remember-the-plan.md").write_text(FINDING, encoding="utf-8")
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"brain_dir": str(lib), "owner_name": "Avery Stone", "timezone": "America/Chicago",
                               "state_dir": str(state)}), encoding="utf-8")
    return lib, state, cfg


def test_nightly_runs_from_folders_with_spaces_given_only_the_config_flag(tmp_path):
    lib, state, cfg = build(tmp_path)
    env = dict(os.environ)
    env.pop("MANIFOLD_CONFIG", None)
    r = subprocess.run([sys.executable, str(BIN / "manifold-nightly.py"), "--config", str(cfg)],
                       capture_output=True, text=True, timeout=120, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    c = sqlite3.connect(str(state / "index.db"))
    try:
        rows = sorted(x[0] for x in c.execute("SELECT path FROM docs"))
    finally:
        c.close()
    assert "customers/Contoso Ltd/customer.md" in rows
    assert "notes/_general/2026-11-24 Remember the plan.md" in rows
    assert not [x for x in rows if "\\" in x]            # ids use forward slashes on every platform


def test_mcp_search_returns_forward_slash_ids(tmp_path, monkeypatch):
    lib, state, cfg = build(tmp_path)
    monkeypatch.setenv("MANIFOLD_CONFIG", str(cfg))
    spec = importlib.util.spec_from_file_location("brain_mcp_paths", str(BIN / "brain-mcp.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert "id: customers/Contoso Ltd/customer.md" in mod.tool_search({"query": "Contoso"})
    assert mod.tool_get({"id": "customers/Contoso Ltd/customer.md"}).startswith("[Manifold page] id: customers/Contoso Ltd/customer.md\nlevel:")


@pytest.mark.skipif(os.name != "nt", reason="drive letters and backslashes are Windows forms")
def test_windows_path_forms_name_the_same_folder(tmp_path):
    for form in (str(tmp_path).replace("\\", "/") + "/lib", str(tmp_path) + "\\lib"):
        p = tmp_path / "w.json"
        p.write_text(json.dumps({"brain_dir": form, "owner_name": "A", "timezone": "UTC"}), encoding="utf-8")
        got = Path(mc.load_config(p)["brain_dir"])
        assert got == tmp_path / "lib" and got.drive
