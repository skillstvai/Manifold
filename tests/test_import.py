from datetime import datetime
from pathlib import Path

import docx

from manifold_import import (convert_timeline_line, import_entities, import_people, merge_into,
                             propose_entities, read_entity_docx, read_people_index)
from manifold_pages import Page, parse_page, render_page
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

NOW = datetime(2026, 11, 25, 9, 0, tzinfo=ET)


def make_entity_docx(path: Path, truth, timeline, title="Fabrikam", kind="Customer", layout="plain", links="Links: none"):
    """layout 'plain' = older files (Normal paragraphs, bullet characters); 'styled' = newer files (headings, List Bullet)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    d = docx.Document()
    if layout == "plain":
        d.add_paragraph(title)
        d.add_paragraph(f"Type: {kind}   Status: pursuit   Last updated: 2026-10-30")
        d.add_paragraph("Aliases: Fabrikam Group")
        d.add_paragraph(links)
        d.add_paragraph("Compiled truth")
        for t in truth:
            d.add_paragraph("• " + t)
        d.add_paragraph("Timeline")
        for t in timeline:
            d.add_paragraph("• " + t)
    else:
        d.add_heading(title, level=1)
        d.add_paragraph(f"Type: {kind}")
        d.add_paragraph("Status: pursuit")
        d.add_paragraph("Last updated: 2026-11-24")
        d.add_paragraph("Aliases: Fabrikam Group")
        d.add_paragraph(links)
        d.add_heading("Compiled truth", level=2)
        for t in truth:
            d.add_paragraph(t, style="List Bullet")
        d.add_heading("Timeline", level=2)
        for t in timeline:
            d.add_paragraph(t, style="List Bullet")
    d.save(path)
    return path


def entity_scenario(tmp_path, files):
    root = tmp_path / "brain"
    imp = root / "_import"
    for f in files:
        make_entity_docx(imp / "entities" / f, truth=["Stage: Propose"],
                         timeline=["2026-11-20: kickoff call (source: debrief)"], title=Path(f).stem.title())
    return root, imp


def people_scenario(tmp_path, name, email, notes, with_email_col=True, extra=None):
    root = tmp_path / "brain"
    pdir = root / "_import" / "people"
    pdir.mkdir(parents=True)
    slug = "-".join(name.lower().split())
    head = "| Person | File | Last note | Email | Company |\n|---|---|---|---|---|\n" if with_email_col \
        else "| Person | File | Last note |\n|---|---|---|\n"
    row = f"| {name} | {slug}.md | 2026-11-20 | {email} | Fabrikam |\n" if with_email_col else f"| {name} | {slug}.md | 2026-11-20 |\n"
    (pdir / "index.md").write_text("# People profiles (index)\n\nPrivate rapport notes.\n\n" + head + row)
    body = f"# {name}\n\nPrivate rapport notes. Avery only.\n\n## Notes\n" + "\n".join(notes) + "\n"
    if extra:
        body += extra + "\n"
    (pdir / f"{slug}.md").write_text(body)
    return root, root / "_import"


def test_read_entity_docx(tmp_path):
    e = read_entity_docx(make_entity_docx(tmp_path / "customers" / "Fabrikam.docx", truth=["Stage: Propose"],
                         timeline=["2026-11-20: kickoff call (source: debrief 2026-11-20.docx)"]))
    assert e["kind"] == "customer" and e["truth"] == ["Stage: Propose"]
    assert e["timeline"] == ["- 2026-11-20 00:00: kickoff call (source: debrief 2026-11-20.docx)"]
    assert e["header"]["Status"] == "pursuit" and e["header"]["Last updated"] == "2026-10-30"


def test_read_entity_docx_styled_layout_and_project(tmp_path):
    e = read_entity_docx(make_entity_docx(tmp_path / "Proseware.docx", truth=["Relationship: existing customer."],
                         timeline=["2026-11-24: prep call (source: x)"], title="Proseware", kind="Project", layout="styled"))
    assert (e["title"], e["kind"]) == ("Proseware", "project")
    assert e["truth"] == ["Relationship: existing customer."]
    assert e["header"]["Type"] == "Project" and e["header"]["Last updated"] == "2026-11-24"
    assert e["timeline"] == ["- 2026-11-24 00:00: prep call (source: x)"]


def test_month_only_date_is_kept_and_marked(tmp_path):
    line = convert_timeline_line("2026-10: Plan v1 to v3 built (source: f.xlsm)")
    assert line == "- 2026-10-01 00:00: Plan v1 to v3 built, date approximate (month only) (source: f.xlsm)"


def test_convert_timeline_line():
    assert convert_timeline_line("random text") is None
    assert convert_timeline_line("2026-11-20: x") == "- 2026-11-20 00:00: x (source: unknown)"


def test_missing_source_cites_the_old_page(tmp_path):
    e = read_entity_docx(make_entity_docx(tmp_path / "Fabrikam.docx", truth=[], timeline=["2026-11-20: no source here"]))
    assert e["timeline"] == ["- 2026-11-20 00:00: no source here (source: earlier entity page Fabrikam.docx)"]


def test_merge_into_existing_page():
    p = Page(fm={"type": "customer"}, title="Fabrikam", truth="- D365 account: Fabrikam Group",
             timeline=["- 2026-11-25 09:00: seeded (source: d365)"])
    m = merge_into(p, ["Stage: Propose"], ["- 2026-11-20 00:00: kickoff (source: d)"], "2026-11-25")
    assert "### Imported from the earlier entity page (2026-11-25)\n- Stage: Propose" in m.truth
    assert m.timeline == ["- 2026-11-25 09:00: seeded (source: d365)", "- 2026-11-20 00:00: kickoff (source: d)"]


def test_merge_twice_is_noop():
    p = Page(fm={}, title="Z", truth="x", timeline=[])
    once = merge_into(p, ["a"], ["- 2026-11-20 00:00: k (source: d)"], "2026-11-25")
    assert merge_into(once, ["a"], ["- 2026-11-20 00:00: k (source: d)"], "2026-11-25") == once
    assert merge_into(once, ["a"], ["- 2026-11-20 00:00: k (source: d)"], "2026-12-01") == once


def test_unmapped_entity_reported(tmp_path):
    root, imp = entity_scenario(tmp_path, files=["customers/Mystery.docx"])
    rep = import_entities(root, imp, {"customers/Mystery.docx": None}, NOW)
    assert rep.skipped == ["customers/Mystery.docx (no target page)"] and rep.created == []


def test_entity_merges_into_existing_page_and_creates_missing_one(tmp_path):
    root, imp = entity_scenario(tmp_path, files=["customers/fabrikam.docx", "customers/lucerne.docx"])
    page = root / "customers/Fabrikam/customer.md"
    page.parent.mkdir(parents=True)
    page.write_text(render_page(Page(fm={"type": "customer", "status": "unverified", "customer": "Fabrikam"},
                                     title="Fabrikam", truth="- D365 accounts: none", timeline=[])))
    rep = import_entities(root, imp, {"customers/fabrikam.docx": "customers/Fabrikam/customer.md",
                                      "customers/lucerne.docx": "customers/Lucerne/customer.md"}, NOW)
    assert rep.merged == ["customers/Fabrikam/customer.md"] and rep.created == ["customers/Lucerne/customer.md"]
    assert "### Imported from the earlier entity page (2026-11-25)" in page.read_text()
    assert "customers/Lucerne/customer.md" in rep.missing_keys
    again = import_entities(root, imp, {"customers/fabrikam.docx": "customers/Fabrikam/customer.md",
                                        "customers/lucerne.docx": "customers/Lucerne/customer.md"}, NOW)
    assert again.created == [] and again.merged == []


def test_propose_entities_matches_customers_and_projects(tmp_path):
    root, imp = entity_scenario(tmp_path, files=["customers/fabrikam.docx", "customers/mystery.docx"])
    make_entity_docx(imp / "entities" / "projects" / "fabrikam-portal-discovery.docx", truth=[], timeline=[],
                     title="Fabrikam Portal Discovery", kind="Project", links="Links: Customer: Fabrikam (fabrikam.docx)")
    eng = root / "customers/Fabrikam/engagements/fabrikam-portal-discovery.md"
    eng.parent.mkdir(parents=True)
    eng.write_text(render_page(Page(fm={"type": "engagement", "status": "unverified", "customer": "Fabrikam"},
                                    title="Fabrikam Portal Discovery", truth="x", timeline=[])))
    cmap = {"customers": {"Fabrikam": {"account_ids": [], "account_names": [], "domains": [], "aliases": [], "projects": {}}}}
    m = propose_entities(imp, cmap, root)
    assert m["customers/fabrikam.docx"] == "customers/Fabrikam/customer.md"
    assert m["customers/mystery.docx"] == "customers/Mystery/customer.md"
    assert m["projects/fabrikam-portal-discovery.docx"] == "customers/Fabrikam/engagements/fabrikam-portal-discovery.md"


def test_import_person_keeps_notes_and_flags_rapport(tmp_path):
    root, imp = people_scenario(tmp_path, name="Casey Novak", email="casey.novak@example.com", notes=["- 2026-11-20 (source: d): likes hiking"])
    import_people(root, imp, NOW)
    text = (root / "people/casey-novak.md").read_text()
    p = parse_page(text)
    assert p.fm["rapport"] == "private" and p.fm["email"] == "casey.novak@example.com"
    assert "likes hiking" not in text and "Kept privately, outside Manifold." in text
    priv = (tmp_path / "private" / "people-private" / "casey-novak.md").read_text()
    assert "- 2026-11-20 (source: d): likes hiking" in priv


def test_person_without_email_listed(tmp_path):
    root, imp = people_scenario(tmp_path, name="Riley Chen", email="", notes=[])
    assert import_people(root, imp, NOW).missing_keys == ["people/riley-chen.md"]


def test_real_index_has_no_email_column(tmp_path):
    root, imp = people_scenario(tmp_path, name="Casey Novak", email="", notes=["- note"], with_email_col=False)
    idx = read_people_index(imp / "people" / "index.md")
    assert "email" not in idx["casey-novak"]
    rep = import_people(root, imp, NOW)
    assert rep.created == ["people/casey-novak.md"] and rep.missing_keys == ["people/casey-novak.md"]


def test_pronouns_line_kept_only_when_present(tmp_path):
    root, imp = people_scenario(tmp_path, name="Morgan Reyes", email="", notes=["- a note"], with_email_col=False,
                                extra="Pronouns: he/him")
    import_people(root, imp, NOW)
    assert "Pronouns: he/him" in (root / "people/morgan-reyes.md").read_text()
    root2, imp2 = people_scenario(tmp_path / "two", name="Casey Novak", email="", notes=["- a note"], with_email_col=False)
    import_people(root2, imp2, NOW)
    assert "Pronouns" not in (root2 / "people/casey-novak.md").read_text()


def test_existing_person_page_skipped(tmp_path):
    root, imp = people_scenario(tmp_path, name="Casey Novak", email="casey.novak@example.com", notes=[])
    (root / "people").mkdir(parents=True, exist_ok=True)
    (root / "people/casey-novak.md").write_text("keep")
    import_people(root, imp, NOW)
    assert (root / "people/casey-novak.md").read_text() == "keep"


def test_header_with_pipe_separators(tmp_path):
    p = tmp_path / "P.docx"
    d = docx.Document()
    d.add_heading("Woodgrove Purview Assessment", level=1)
    d.add_paragraph("Type: Project | Status: pursuit - contract on hold (~2 weeks) | Last updated: 2026-11-19")
    d.add_paragraph("Aliases: Purview Data Governance, Purview deployment (CRM opportunity name, to confirm)")
    d.add_paragraph("Links: Customer: Woodgrove National Bank (woodgrove.docx)")
    d.add_heading("Compiled truth", level=2)
    d.add_paragraph("Question: x", style="List Bullet")
    d.add_heading("Timeline", level=2)
    d.save(p)
    e = read_entity_docx(p)
    assert e["kind"] == "project"
    assert e["header"]["Status"] == "pursuit - contract on hold (~2 weeks)" and e["header"]["Last updated"] == "2026-11-19"


def test_project_matches_engagement_by_alias(tmp_path):
    root, imp = entity_scenario(tmp_path, files=[])
    make_entity_docx(imp / "entities" / "projects" / "wg.docx", truth=[], timeline=[],
                     title="Woodgrove Purview Assessment", kind="Project", links="Links: Customer: Woodgrove National Bank (woodgrove.docx)")
    d = docx.Document(str(imp / "entities" / "projects" / "wg.docx"))
    d.paragraphs[2].text = "Aliases: Purview Data Governance, Purview deployment (CRM opportunity name, to confirm)"
    d.save(str(imp / "entities" / "projects" / "wg.docx"))
    eng = root / "customers/Woodgrove/engagements/purview-deployment.md"
    eng.parent.mkdir(parents=True)
    eng.write_text(render_page(Page(fm={"type": "engagement", "status": "unverified", "customer": "Woodgrove"},
                                    title="Purview Deployment", truth="x", timeline=[])))
    cmap = {"customers": {"Woodgrove": {"account_ids": [], "account_names": ["WOODGROVE NATIONAL BANK"], "domains": [],
                                         "aliases": [], "projects": {}}}}
    assert propose_entities(imp, cmap, root)["projects/wg.docx"] == "customers/Woodgrove/engagements/purview-deployment.md"
