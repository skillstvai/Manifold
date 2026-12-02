"""Builds a small Offer Catalog workbook with header fills, and engagement page helpers."""
from pathlib import Path

import openpyxl
from openpyxl.styles import PatternFill

from manifold_pages import Page, render_page

FILL = {"C": "1F2A44", "I": "595959", "C/I": "7F6000"}

OFFER_COLS = [("offer_id", "I"), ("group", "I"), ("name", "C"), ("short_name", "C"), ("problem_ids", "C"),
              ("how_it_works", "C"), ("pairs_with", "C"), ("price", "I"), ("related_ids", "I"),
              ("proof_ids", "C/I"), ("restricted", "I"), ("status", "I"), ("open_issues", "I")]
PROBLEM_COLS = [("problem_id", "I"), ("customer_quote", "C"), ("why_it_matters", "C"),
                ("start_offer_ids", "C"), ("proof_ids", "C"), ("open_issues", "I")]
PROOF_COLS = [("proof_id", "I"), ("statement", "C"), ("approved_for_customer", "I"), ("retired", "I")]


def _header(ws, cols):
    for i, (name, vis) in enumerate(cols, 1):
        c = ws.cell(row=1, column=i, value=name)
        rgb = vis if len(vis) == 6 and vis not in FILL else FILL[vis]
        c.fill = PatternFill("solid", fgColor="00" + rgb)


def make_catalog(tmp_path, extra_column=None, proof=None, drop_offer=None, blank_id_row=False,
                 status="Unreviewed", restricted=None, restricted_rows=()) -> Path:
    """restricted: {offer_id: text} for the restricted column. restricted_rows: offer_ids listed on the
    "Restricted" sheet, or None to leave that sheet out of the workbook."""
    restricted = restricted or {}
    proof = proof if proof is not None else [("p-ok", "yes", "no")]
    wb = openpyxl.Workbook()
    wb.active.title = "Read Me"
    offers_cols = list(OFFER_COLS) + ([extra_column] if extra_column else [])
    ws = wb.create_sheet("Offers")
    _header(ws, [(n, v) for n, v in offers_cols])
    rows = [
        {"offer_id": "starter-review", "group": "Advisory", "name": "Starter Review", "short_name": "Starter",
         "problem_ids": "pilots-stall", "how_it_works": "Assess\nAlign", "pairs_with": "planning-workshop",
         "price": "$25K fixed", "related_ids": "REF-0302; REF-0309",
         "proof_ids": "; ".join(p[0] for p in proof), "status": status, "open_issues": "not yet validated"},
        {"offer_id": "planning-workshop", "group": "Advisory", "name": "Planning Workshop", "short_name": "Workshop",
         "price": "$10K fixed", "status": "Unreviewed"},
    ]
    if drop_offer:
        rows = [r for r in rows if r["offer_id"] != drop_offer]
    if blank_id_row:
        rows.append({"name": "No id here"})
    for r in rows:
        if r.get("offer_id") in restricted:
            r["restricted"] = restricted[r["offer_id"]]
        ws.append([r.get(n) for n, _ in offers_cols])
    wp = wb.create_sheet("Problems")
    _header(wp, PROBLEM_COLS)
    wp.append(["pilots-stall", "Our pilots never reach production.", "Pilots stall without a shared view.",
               "starter-review", "", "none"])
    wr = wb.create_sheet("Proof")
    _header(wr, PROOF_COLS)
    for pid, ok, retired in proof:
        wr.append([pid, f"{pid} statement", ok, retired])
    if restricted_rows is not None:
        wf = wb.create_sheet("Restricted")
        _header(wf, [("offer_id", "I"), ("note", "I")])
        for oid in restricted_rows:
            wf.append([oid, "partner terms"])
    path = Path(tmp_path) / "Offer Catalog.xlsx"
    wb.save(path)
    return path


def write_engagement(root, customer, slug, offers=(), hours=""):
    p = Path(root) / "customers" / customer / "engagements" / f"{slug}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    page = Page(fm={"type": "engagement", "status": "unverified", "customer": customer,
                    "offers": list(offers), "hours": hours},
                title=f"{customer} {slug}", truth="- test", timeline=[])
    p.write_text(render_page(page), encoding="utf-8")
    return p
