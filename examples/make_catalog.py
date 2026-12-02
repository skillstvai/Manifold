#!/usr/bin/env python3
"""Write a small, invented offer catalog workbook, shaped the way the catalog adapter reads it by default.

  python examples/make_catalog.py <out.xlsx>

Four sheets: Offers, Problems, Proof and Restricted. The fill colour of a header cell says who may see that
column: dark blue is customer-safe, grey is internal, dark gold is mixed. A row on the Restricted sheet, or a
value in an offer's restricted column, tags that offer's page "sensitivity: restricted".
If your own workbook names its sheets or columns differently, set catalog_map in your config.
"""
import sys
from pathlib import Path

import openpyxl
from openpyxl.styles import PatternFill

FILL = {"C": "1F2A44", "I": "595959", "C/I": "7F6000"}
OFFERS = [("offer_id", "I"), ("group", "I"), ("name", "C"), ("short_name", "C"), ("problem_ids", "C"),
          ("how_it_works", "C"), ("pairs_with", "C"), ("price", "I"), ("proof_ids", "C/I"), ("restricted", "I"),
          ("status", "I"), ("open_issues", "I")]
PROBLEMS = [("problem_id", "I"), ("customer_quote", "C"), ("why_it_matters", "C"), ("start_offer_ids", "C"),
            ("proof_ids", "C"), ("open_issues", "I")]
PROOF = [("proof_id", "I"), ("statement", "C"), ("approved_for_customer", "I"), ("retired", "I")]
RESTRICTED = [("offer_id", "I"), ("note", "I")]


def _sheet(wb, title, cols, rows):
    ws = wb.create_sheet(title)
    for i, (name, vis) in enumerate(cols, 1):
        ws.cell(row=1, column=i, value=name).fill = PatternFill("solid", fgColor="00" + FILL[vis])
    for r in rows:
        ws.append([r.get(name) for name, _ in cols])


def write(path: Path) -> Path:
    wb = openpyxl.Workbook()
    wb.active.title = "Read Me"
    wb.active["A1"] = "An invented catalog. Offers, Problems and Proof are read; Restricted lists offers whose terms are not public."
    _sheet(wb, "Offers", OFFERS, [
        {"offer_id": "starter-review", "group": "Advisory", "name": "Starter Review", "short_name": "Starter",
         "problem_ids": "pilots-stall", "how_it_works": "Assess\nAlign", "pairs_with": "planning-workshop",
         "price": "$25K fixed", "proof_ids": "p-ok", "status": "Reviewed", "open_issues": "none"},
        {"offer_id": "planning-workshop", "group": "Advisory", "name": "Planning Workshop", "short_name": "Workshop",
         "price": "$10K fixed", "status": "Unreviewed"},
    ])
    _sheet(wb, "Problems", PROBLEMS, [
        {"problem_id": "pilots-stall", "customer_quote": "Our pilots never reach production.",
         "why_it_matters": "Pilots stall without a shared view.", "start_offer_ids": "starter-review",
         "open_issues": "none"},
    ])
    _sheet(wb, "Proof", PROOF, [
        {"proof_id": "p-ok", "statement": "A regional retailer moved its intranet in twelve weeks.",
         "approved_for_customer": "yes", "retired": "no"},
    ])
    _sheet(wb, "Restricted", RESTRICTED, [{"offer_id": "planning-workshop", "note": "Partner terms apply."}])
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print(__doc__.strip())
        return 2
    print("wrote %s" % write(Path(args[0])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
