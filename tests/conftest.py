import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))

KNOWN_DOMAIN_CUSTOMER = "Northwind Traders"
KNOWN_DOMAIN = "northwind-traders.example"


@pytest.fixture(autouse=True)
def _isolated_config(tmp_path, monkeypatch):
    """Never let a test read the real config or write to the real private folder."""
    cfg = tmp_path / "isolated-config.json"
    cfg.write_text(json.dumps({"brain_dir": str(tmp_path / "brain"), "private_dir": str(tmp_path / "private"),
                               "customers_dir": str(tmp_path / ".Customers"), "catalog_path": str(tmp_path / "c.xlsx"),
                               "owner_name": "Test Owner", "d365_org": "https://example.crm.dynamics.com",
                               "timezone": "America/New_York", "timezone_label": "ET",
                               "state_dir": str(tmp_path / "state"),
                               "known_domains": {KNOWN_DOMAIN_CUSTOMER: [KNOWN_DOMAIN]}}))
    monkeypatch.setenv("MANIFOLD_CONFIG", str(cfg))


@pytest.fixture
def brain_root(tmp_path, monkeypatch):
    root = tmp_path / "brain"
    root.mkdir()
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({
        "brain_dir": str(root),
        "customers_dir": str(tmp_path / ".Customers"),
        "catalog_path": str(tmp_path / "catalog.xlsx"),
        "owner_name": "Test Owner",
        "d365_org": "https://example.crm.dynamics.com",
        "private_dir": str(tmp_path / "private"),
        "timezone": "America/New_York", "timezone_label": "ET",
        "state_dir": str(tmp_path / "state"),
        "known_domains": {KNOWN_DOMAIN_CUSTOMER: [KNOWN_DOMAIN]},
    }))
    monkeypatch.setenv("MANIFOLD_CONFIG", str(cfg))
    return root
