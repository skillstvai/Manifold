#!/usr/bin/env python3
"""Write a small, invented offer catalog workbook, shaped the way the offering and problem types read it by default.

  python examples/make_catalog.py <out.xlsx>

Three sheets: Offers and Problems give one page per row, and Proof holds the statements an offer or a problem
lists in its proof_ids column. The first row of each sheet names the fields.
To read it, declare it as the source named catalog (docs/setup.md, "Types and sources"). If your own workbook
names its sheets or columns differently, declare the offering and problem types yourself.
"""
import sys
from pathlib import Path

import openpyxl

OFFERS = ["offer_id", "group", "name", "short_name", "problem_ids", "how_it_works", "pairs_with", "price",
          "proof_ids", "status", "open_issues"]
PROBLEMS = ["problem_id", "customer_quote", "why_it_matters", "start_offer_ids", "proof_ids", "open_issues"]
PROOF = ["proof_id", "statement"]


def _sheet(wb, title, cols, rows):
    ws = wb.create_sheet(title)
    ws.append(cols)
    for r in rows:
        ws.append([r.get(name) for name in cols])


def write(path: Path) -> Path:
    wb = openpyxl.Workbook()
    wb.active.title = "Read Me"
    wb.active["A1"] = "An invented catalog. Offers and Problems give pages; Proof holds the statements they list."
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
        {"proof_id": "p-ok", "statement": "A regional retailer moved its intranet in twelve weeks."},
    ])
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
