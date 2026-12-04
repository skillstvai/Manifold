"""Builds invented source files for the types tests: a workbook with two sheets that link to each other, a
JSON snapshot and a CSV. Every name and record here is made up."""
import json
from pathlib import Path

import openpyxl

KITS = [{"kit_id": "trail-kit", "name": "Trail Kit", "summary": "Everything for a day walk.",
         "tool_ids": "compass; map-case", "steps": "Pack\nCheck", "size": "small"},
        {"kit_id": "camp-kit", "name": "Camp Kit", "summary": "Two nights out.", "tool_ids": "compass", "size": "large"}]
TOOLS = [{"tool_id": "compass", "name": "Compass", "kit_ids": "trail-kit; camp-kit", "maker": "Northwind Traders"},
         {"tool_id": "map-case", "name": "Map case", "kit_ids": "trail-kit"}]
ORDERS = [{"order_id": "ord-1", "title": "Trail kits for the spring walk", "buyer": "Contoso Ltd", "kit": "trail-kit",
           "total": 1200},
          {"order_id": "ord-2", "title": "Camp kits for the lake trip", "buyer": "Wingtip Toys", "kit": "camp-kit",
           "total": 800.5}]
VENUES = "venue_id,name,city\nhall-1,Harbour Hall,Lakeside\nyard-2,Mill Yard,Hilltown\n"


def _sheet(wb, title, rows):
    ws = wb.create_sheet(title)
    cols = []
    for r in rows:
        cols += [k for k in r if k not in cols]
    ws.append(cols)
    for r in rows:
        ws.append([r.get(c) for c in cols])


def make_workbook(folder, kits=KITS, tools=TOOLS, name="Field Guide.xlsx") -> Path:
    """A workbook with a Kits sheet and a Tools sheet. Pass None for a sheet to leave it out."""
    wb = openpyxl.Workbook()
    wb.active.title = "Read Me"
    if kits is not None:
        _sheet(wb, "Kits", kits)
    if tools is not None:
        _sheet(wb, "Tools", tools)
    path = Path(folder) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def make_snapshot(folder, day="2026-11-30", orders=ORDERS, name=None) -> Path:
    """One snapshot file, orders-<day>.json, with its records under "value"."""
    path = Path(folder) / (name or "orders-%s.json" % day)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"exported": day, "value": orders}), encoding="utf-8")
    return path


def make_csv(folder, text=VENUES, name="venues.csv", bom=False) -> Path:
    path = Path(folder) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))
    return path


def declarations(data) -> dict:
    """The sources and types the tests declare over the files above, as config keys."""
    data = Path(data)
    return {
        "sources": {"guide": {"kind": "xlsx-sheet", "path": str(data / "Field Guide.xlsx")},
                    "orders": {"kind": "json-files", "folder": str(data / "orders"), "pattern": "orders-*.json",
                               "records": "value"},
                    "venues": {"kind": "csv", "path": str(data / "venues.csv")}},
        "types": {"kit": {"source": "guide", "sheet": "Kits", "folder": "kits", "id": "kit_id", "title": "name",
                          "aliases": ["name"], "links": {"tool_ids": "tool"}},
                  "tool": {"source": "guide", "sheet": "Tools", "folder": "tools", "id": "tool_id", "title": "name",
                           "links": {"kit_ids": "kit"}},
                  "order": {"source": "orders", "folder": "orders", "id": "order_id", "title": "title",
                            "links": {"kit": "kit"}, "customer_field": "buyer"},
                  "venue": {"source": "venues", "folder": "venues", "id": "venue_id", "title": "name"}},
    }


def make_all(data) -> dict:
    """Write the workbook, one snapshot and the CSV under `data`; return the config keys that declare them."""
    make_workbook(data)
    make_snapshot(Path(data) / "orders")
    make_csv(data)
    return declarations(data)
