"""Builds a small Offer Catalog workbook, and engagement page helpers. Every name and record is made up."""
from pathlib import Path

import openpyxl

from manifold_pages import Page, render_page

OFFER_COLS = ["offer_id", "group", "name", "short_name", "problem_ids", "how_it_works", "pairs_with", "price",
              "related_ids", "proof_ids", "status", "open_issues"]
PROBLEM_COLS = ["problem_id", "customer_quote", "why_it_matters", "start_offer_ids", "proof_ids", "open_issues"]
PROOF_COLS = ["proof_id", "statement"]


def make_catalog(tmp_path, proof=("p-ok",), drop_offer=None, blank_id_row=False, status="Unreviewed") -> Path:
    """proof: the ids on the Proof sheet, which the first offer lists in its proof_ids."""
    wb = openpyxl.Workbook()
    wb.active.title = "Read Me"
    ws = wb.create_sheet("Offers")
    ws.append(OFFER_COLS)
    rows = [
        {"offer_id": "starter-review", "group": "Advisory", "name": "Starter Review", "short_name": "Starter",
         "problem_ids": "pilots-stall", "how_it_works": "Assess\nAlign", "pairs_with": "planning-workshop",
         "price": "$25K fixed", "related_ids": "REF-0302; REF-0309",
         "proof_ids": "; ".join(proof), "status": status, "open_issues": "not yet validated"},
        {"offer_id": "planning-workshop", "group": "Advisory", "name": "Planning Workshop", "short_name": "Workshop",
         "price": "$10K fixed", "status": "Unreviewed"},
    ]
    if drop_offer:
        rows = [r for r in rows if r["offer_id"] != drop_offer]
    if blank_id_row:
        rows.append({"name": "No id here"})
    for r in rows:
        ws.append([r.get(n) for n in OFFER_COLS])
    wp = wb.create_sheet("Problems")
    wp.append(PROBLEM_COLS)
    wp.append(["pilots-stall", "Our pilots never reach production.", "Pilots stall without a shared view.",
               "starter-review", "", "none"])
    wr = wb.create_sheet("Proof")
    wr.append(PROOF_COLS)
    for pid in proof:
        wr.append([pid, f"{pid} statement"])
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
