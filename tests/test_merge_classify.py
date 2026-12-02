import json
from datetime import datetime
from pathlib import Path

import pytest

import manifold_merge
from manifold_inbox import Finding, write_finding
from manifold_merge import Held, classify, known_customers
from manifold_pages import Page, render_page
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

NOW = datetime(2026, 11, 24, 16, 40, 5, tzinfo=ET)


def _page(root, rel, customer):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(render_page(Page(fm={"type": "customer", "status": "unverified", "customer": customer},
                                  title=customer, truth="- seed")), encoding="utf-8")
    return p


def _raw(root, name, text, encoding="utf-8"):
    inbox = root / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    p = inbox / name
    p.write_bytes(text.encode(encoding) if isinstance(text, str) else text)
    return p


def _fm(page="new", customer="_general", extra=""):
    lines = ["---", "type: inbox-finding", "status: unverified", f"page: {page}"]
    if customer is not None:
        lines.append(f"customer: {customer}")
    lines += ["surface: chat", "source: test", "created: 2026-11-24 16:40 ET"]
    if extra:
        lines.append(extra)
    lines += ["---", "", "# Title", "", "Body text."]
    return "\n".join(lines) + "\n"


@pytest.fixture
def known(brain_root):
    return known_customers(brain_root, None)


def test_valid_page_new_general_is_finding(brain_root, known):
    p = write_finding(brain_root, text="A fact.", source="s", now=NOW)
    assert isinstance(classify(p, brain_root, known), Finding)


def test_crlf_bom_utf16_findings_merge(brain_root):
    _page(brain_root, "customers/Fabrikam/customer.md", "Fabrikam")
    known = known_customers(brain_root, None)
    text = _fm(page="brain\\customers\\Fabrikam\\customer.md", customer="Fabrikam")
    crlf = _raw(brain_root, "a.md", text.replace("\n", "\r\n"))
    bom = _raw(brain_root, "b.md", "﻿" + text)
    u16 = _raw(brain_root, "c.md", text, encoding="utf-16")
    for p in (crlf, bom, u16):
        r = classify(p, brain_root, known)
        assert isinstance(r, Finding), (p.name, r)
        assert r.page == "customers/Fabrikam/customer.md"


@pytest.mark.parametrize("text", [
    "No frontmatter here, just text.\n",
    "---\ntype: inbox-finding\ncustomer: _general\n---\n\nBody\n",
    _fm().replace("type: inbox-finding", "type: note"),
    "---\ntype: inbox-finding\npage: new\nno closing fence\n",
])
def test_malformed_is_held(brain_root, known, text):
    r = classify(_raw(brain_root, "m.md", text), brain_root, known)
    assert isinstance(r, Held) and "malformed" in r.reason


def test_empty_file_is_held(brain_root, known):
    r = classify(_raw(brain_root, "e.md", b""), brain_root, known)
    assert isinstance(r, Held) and "malformed" in r.reason


@pytest.mark.parametrize("page", ["offerings/x.md", "problems/x.md", "ops/x.md", "inbox/x.md",
                                  "sessions/_general/x.md"])
def test_generated_and_unlisted_areas_held(brain_root, known, page):
    (brain_root / page).parent.mkdir(parents=True, exist_ok=True)
    (brain_root / page).write_text(render_page(Page(fm={"customer": "_general"}, title="x")), encoding="utf-8")
    r = classify(_raw(brain_root, "g.md", _fm(page=page)), brain_root, known)
    assert isinstance(r, Held) and "not a mergeable area" in r.reason


def test_target_page_missing_is_held(brain_root, known):
    r = classify(_raw(brain_root, "t.md", _fm(page="customers/Fabrikam/customer.md", customer="Fabrikam")), brain_root, known)
    assert isinstance(r, Held) and "target page does not exist" in r.reason


def test_customer_mismatch_held(brain_root):
    _page(brain_root, "customers/Fabrikam/customer.md", "Fabrikam")
    _page(brain_root, "patterns/p.md", "_general")
    known = known_customers(brain_root, None)
    for page, cust in (("customers/Fabrikam/customer.md", "Adatum"), ("customers/Fabrikam/customer.md", "_general"),
                       ("patterns/p.md", "Fabrikam")):
        r = classify(_raw(brain_root, "x.md", _fm(page=page, customer=cust)), brain_root, known)
        assert isinstance(r, Held) and "customer mismatch" in r.reason, (page, cust, r)


def test_missing_customer_key_takes_path_customer(brain_root):
    _page(brain_root, "customers/Fabrikam/customer.md", "Fabrikam")
    known = known_customers(brain_root, None)
    r = classify(_raw(brain_root, "a.md", _fm(page="customers/Fabrikam/customer.md", customer=None)), brain_root, known)
    assert isinstance(r, Finding) and r.customer == "Fabrikam"
    r = classify(_raw(brain_root, "b.md", _fm(page="customers/Fabrikam/customer.md", customer="Adatum")),
                 brain_root, known)
    assert isinstance(r, Held)


def test_unknown_customer_held_for_page_new(brain_root, tmp_path):
    _page(brain_root, "customers/Fabrikam/customer.md", "Fabrikam")
    mp = tmp_path / "customer-map.json"
    mp.write_text(json.dumps({"customers": {"Adatum": {}}}))
    known = known_customers(brain_root, mp)
    r = classify(_raw(brain_root, "a.md", _fm(customer="Fabrrikam")), brain_root, known)
    assert isinstance(r, Held) and "unknown customer" in r.reason
    for cust in ("Adatum", "fabrikam", "FABRIKAM"):
        assert isinstance(classify(_raw(brain_root, "b.md", _fm(customer=cust)), brain_root, known), Finding), cust


def test_unreadable_file_listed(brain_root, known, monkeypatch):
    p = _raw(brain_root, "u.md", _fm())
    real = Path.read_bytes

    def boom(self):
        if self.name == "u.md":
            raise PermissionError("locked")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", boom)
    r = classify(p, brain_root, known)
    assert isinstance(r, Held) and r.reason == "unreadable" and r.name == "u.md"


@pytest.mark.parametrize("page", ["customers/Fabrikam/../Adatum/customer.md", "brain/", "./"])
def test_bad_page_value_is_held_not_new(brain_root, known, page):
    r = classify(_raw(brain_root, "bp.md", _fm(page=page, customer=None)), brain_root, known)
    assert isinstance(r, Held) and "malformed" in r.reason, r


def test_finding_with_no_text_is_held(brain_root, known):
    r = classify(_raw(brain_root, "nt.md", "---\ntype: inbox-finding\npage: new\ncustomer: _general\n"
                                            "created: 2026-11-24 16:40 ET\n---\n"), brain_root, known)
    assert isinstance(r, Held) and "no text" in r.reason


def test_page_path_and_frontmatter_customer_disagree_is_held(brain_root, known):
    _page(brain_root, "customers/Fabrikam/customer.md", "_general")       # frontmatter disagrees with the folder
    for cust in ("_general", "Fabrikam", None):
        r = classify(_raw(brain_root, "pd.md", _fm(page="customers/Fabrikam/customer.md", customer=cust)),
                     brain_root, known)
        assert isinstance(r, Held) and "customer mismatch" in r.reason, (cust, r)
