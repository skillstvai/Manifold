import json
from datetime import datetime

import pytest

from manifold_pages import (Page, add_timeline, load_config, page_path, parse_page,
                            person_slug, render_page, safe_segment, slugify, timeline_entry)
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")


def test_round_trip():
    p = Page(fm={"type": "engagement", "status": "unverified", "customer": "Fabrikam",
                 "aliases": ["Portal discovery", "Fabrikam, Portal"]},
             title="Fabrikam Portal discovery", truth="- Stage: Propose",
             timeline=["- 2026-11-24 16:40: seeded (source: d365 opportunity abc)"])
    assert parse_page(render_page(p)) == p


def test_render_has_marker_and_header():
    text = render_page(Page(fm={"type": "note", "status": "unverified", "customer": "_general"},
                            title="T", truth="x", timeline=[]))
    assert "<!-- timeline -->\n## Timeline\nAppend-only. Newest entry on top.\n" in text
    assert text.startswith("---\ntype: note\nstatus: unverified\ncustomer: _general\n")


def test_add_timeline_newest_first_no_duplicates():
    p = Page(fm={}, title="T", truth="", timeline=["- 2026-11-20 10:00: old (source: a)"])
    e = "- 2026-11-24 09:00: new (source: b)"
    p = add_timeline(add_timeline(p, e), e)
    assert p.timeline == [e, "- 2026-11-20 10:00: old (source: a)"]


def test_timeline_entry_format():
    when = datetime(2026, 11, 24, 16, 40, tzinfo=ET)
    assert timeline_entry(when, "did x", "session 1234abcd") == "- 2026-11-24 16:40: did x (source: session 1234abcd)"


def test_safe_segment():
    assert safe_segment('A/B: "Co"*. ') == "A B Co"
    assert safe_segment("...") == "unnamed"
    assert safe_segment("CON") == "CON_"
    assert safe_segment("Northwind Traders") == "Northwind Traders"


def test_slugify():
    assert slugify("Beacon Agent Pilot / Phase 2") == "beacon-agent-pilot-phase-2"
    assert slugify("Café #1") == "cafe-1"
    assert slugify("") == "untitled"
    assert len(slugify("x" * 200)) == 60


def test_person_slug():
    assert person_slug("Casey  Novak") == "casey-novak"
    assert person_slug("Dana Lynn O'Hara") == "dana-lynn-ohara"


def test_page_path():
    assert page_path("engagement", "Fabrikam Portal Discovery", customer="Fabrikam") == "customers/Fabrikam/engagements/fabrikam-portal-discovery.md"
    assert page_path("customer", "Northwind Traders") == "customers/Northwind Traders/customer.md"
    assert page_path("person", "casey-novak") == "people/casey-novak.md"
    assert page_path("offering", "starter-review") == "offerings/starter-review.md"
    assert page_path("problem", "pilots-stall") == "problems/pilots-stall.md"
    assert page_path("pattern", "Beacon Agent Pilot") == "patterns/beacon-agent-pilot.md"


def test_page_path_takes_a_declared_types_folder_from_its_declaration():
    types = {"kit": {"kind": "generated", "folder": "kits"}, "decision": {"kind": "curated", "folder": "decisions", "scope": "general"},
             "risk": {"kind": "curated", "folder": "risks", "scope": "customer"}}
    assert page_path("kit", "Trail Kit", types=types) == "kits/trail-kit.md"
    assert page_path("decision", "Move the cutover", types=types) == "decisions/move-the-cutover.md"
    assert page_path("risk", "Late data", customer="Contoso Ltd", types=types) == "customers/Contoso Ltd/risks/late-data.md"
    with pytest.raises(ValueError, match="risk pages need a customer"):
        page_path("risk", "Late data", types=types)
    with pytest.raises(ValueError, match="unknown page type: offering"):
        page_path("offering", "starter-review", types=types)
    assert page_path("person", "casey-novak", types={}) == "people/casey-novak.md"


def test_page_path_reads_the_declared_types_from_the_config(tmp_path, monkeypatch):
    cfg = tmp_path / "declared.json"
    cfg.write_text(json.dumps({"brain_dir": str(tmp_path / "brain"), "owner_name": "T", "timezone": "UTC",
                               "types": {"decision": {"folder": "decisions"}, "problem": None}}), encoding="utf-8")
    monkeypatch.setenv("MANIFOLD_CONFIG", str(cfg))
    assert page_path("decision", "Move the cutover") == "decisions/move-the-cutover.md"
    assert page_path("offering", "starter-review") == "offerings/starter-review.md"       # a default declaration
    with pytest.raises(ValueError, match="unknown page type: problem"):                   # removed by this config
        page_path("problem", "pilots-stall")


def test_parse_legacy_session_page():
    text = ("---\ntype: claude-code-session\nstatus: unverified\ncustomer: Trey Research\n---\n\n# Title\n\n"
            "## Compiled summary\nSummary.\n\n## Timeline\nAppend-only. Newest entry on top.\n"
            "- 2026-11-20 14:59: did x (source: session d2f71876)\n")
    p = parse_page(text)
    assert p.title == "Title"
    assert p.timeline == ["- 2026-11-20 14:59: did x (source: session d2f71876)"]


def test_load_config_env(tmp_path, monkeypatch):
    cfg = tmp_path / "c.json"
    cfg.write_text('{"brain_dir": "/x", "owner_name": "T", "timezone": "UTC"}')
    monkeypatch.setenv("MANIFOLD_CONFIG", str(cfg))
    assert load_config()["brain_dir"] == "/x"


def test_render_writes_frontmatter_once():
    text = render_page(Page(fm={"type": "note", "status": "unverified", "customer": "_general"},
                            title="T", truth="x", timeline=[]))
    assert text.count("---\n") == 2
    assert text == ("---\ntype: note\nstatus: unverified\ncustomer: _general\n---\n\n# T\n\n"
                    "## Current truth\nx\n\n<!-- timeline -->\n## Timeline\nAppend-only. Newest entry on top.\n")


def test_awkward_frontmatter_values_round_trip():
    fm = {"type": "engagement", "status": "unverified", "customer": "Z",
          "aliases": ['5" pipe', 'Acme "Rocket"', "plain", "a, b"],
          "note": "[looks like a list]", "pad": "  padded  ", "multi": "line one\nline two"}
    got = parse_page(render_page(Page(fm=fm, title="T", truth="x", timeline=[]))).fm
    assert got["aliases"] == fm["aliases"]
    assert got["note"] == "[looks like a list]" and got["pad"] == "  padded  "
    assert got["multi"] == "line one line two" and got["type"] == "engagement"


def test_hand_edited_page_keeps_preamble_and_trailing_sections():
    text = ("---\ntype: customer\nstatus: unverified\ncustomer: Z\n---\n\n# Z\n\nA free paragraph Avery wrote.\n\n"
            "## Current truth\n- a\n\n<!-- timeline -->\n## Timeline\nAppend-only. Newest entry on top.\n"
            "- 2026-11-20 10:00: old (source: s)\n  continued line\n\n## Scratch\nmy notes\n")
    p = parse_page(text)
    out = render_page(add_timeline(p, "- 2026-11-25 09:00: new (source: t)"))
    assert "A free paragraph Avery wrote." in out and out.count("## Current truth") == 1
    assert "## Scratch\nmy notes" in out and "continued line" in out
    assert out.index("- 2026-11-25 09:00") < out.index("- 2026-11-20 10:00")


def test_render_redacts_secrets():
    secret = "sk-" + "a1B2c3D4e5F6g7H8i9J0k1L2"
    out = render_page(Page(fm={"type": "note", "status": "unverified", "customer": "_general"}, title="T",
                           truth="token " + secret, timeline=[]))
    assert secret not in out
