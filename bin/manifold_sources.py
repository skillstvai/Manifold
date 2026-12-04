"""Source readers: turn a declared source into rows. Read only on every source.

Every reader has one shape, so another can be added behind it:

    reader(conf: dict, sheet: str | None, ctx: Sources) -> SourceData

conf is the source's entry in the config, sheet is the sheet a type asked for (workbook sources only), and ctx
carries the timezone, today's date and the workbooks already open in this run. A reader returns the rows as
dicts of strings keyed by field name, the field names in source order, the name of the file it read and the
date that file stands for. It raises SourceError or OSError when there is nothing it can read; the caller logs
that and moves on to the next type.
"""
from __future__ import annotations

import csv
import json
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

_NAME_DATE = re.compile(r"(?<!\d)(\d{4})-?(\d{2})-?(\d{2})(?!\d)")


class SourceError(Exception):
    """The source is there but cannot give rows: a missing sheet, no matching file, no record list."""


@dataclass
class SourceData:
    rows: list                      # one dict of field name -> string per row; rows with no value are left out
    fields: list                    # the field names, in source order
    name: str                       # the file that was read
    as_of: date                     # the date that file stands for
    dated: str = "modified"         # how as_of was found: "modified" (file time) or "dated" (the date in its name)
    snapshot: bool = False          # True when the file is one of a series; pages then carry source_as_of
    warnings: list = field(default_factory=list)


def cell(v) -> str:
    """One value as the text a page shows."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and math.isfinite(v) and v == int(v):
        return str(int(v))
    if isinstance(v, (list, tuple)):
        return "; ".join(cell(x) for x in v)
    if isinstance(v, dict):
        return json.dumps(v, sort_keys=True)
    return str(v).strip()


def _file_date(path: Path, ctx) -> date:
    return datetime.fromtimestamp(path.stat().st_mtime, ctx.tz).date()


def _name_date(name: str):
    for m in _NAME_DATE.finditer(name):
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            continue
    return None


def _order(rows: list) -> list:
    seen: list = []
    for r in rows:
        for k in r:
            if k not in seen:
                seen.append(k)
    return seen


def read_xlsx_sheet(conf: dict, sheet, ctx) -> SourceData:
    path = Path(conf["path"])
    wb = ctx.workbook(path)
    if sheet not in wb.sheetnames:
        raise SourceError("sheet %s is missing from %s" % (sheet, path.name))
    ws = wb[sheet]
    headers = [cell(c.value) or None for c in ws[1]]
    rows = []
    for r in ws.iter_rows(min_row=2, values_only=True):
        row = {h: cell(v) for h, v in zip(headers, r) if h}
        if any(row.values()):
            rows.append(row)
    return SourceData(rows=rows, fields=[h for h in headers if h], name=path.name, as_of=_file_date(path, ctx))


def read_json_files(conf: dict, sheet, ctx) -> SourceData:
    folder, pattern = Path(conf["folder"]), conf.get("pattern") or "*.json"
    if not folder.is_dir():
        raise SourceError("folder %s does not exist" % folder)
    files = [p for p in folder.glob(pattern) if p.is_file()]
    if not files:
        raise SourceError("no file in %s matches %s" % (folder, pattern))
    newest = max(files, key=lambda p: (_name_date(p.name) or _file_date(p, ctx), p.stat().st_mtime, p.name))
    named = _name_date(newest.name)
    as_of = named or _file_date(newest, ctx)
    data = json.loads(newest.read_text(encoding="utf-8-sig"))
    records = str(conf.get("records") or "")
    for part in [x for x in records.split(".") if x]:
        if not isinstance(data, dict) or part not in data:
            raise SourceError("%s has no record list at %s" % (newest.name, records))
        data = data[part]
    if not isinstance(data, list):
        raise SourceError("%s: %s is not a list of records" % (newest.name, records or "the file"))
    rows = [{str(k): cell(v) for k, v in rec.items()} for rec in data if isinstance(rec, dict)]
    rows = [r for r in rows if any(r.values())]
    out = SourceData(rows=rows, fields=_order(rows), name=newest.name, as_of=as_of,
                     dated="dated" if named else "modified", snapshot=True)
    days, limit = (ctx.today - as_of).days, int(conf.get("stale_days", 7))
    if days > limit:
        out.warnings.append("the newest file, %s, is %d days old (stale_days is %d)" % (newest.name, days, limit))
    return out


def read_csv(conf: dict, sheet, ctx) -> SourceData:
    path = Path(conf["path"])
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fields = [f.strip() for f in (reader.fieldnames or []) if f and f.strip()]
        rows = [{k.strip(): (v or "").strip() for k, v in rec.items() if isinstance(k, str) and k.strip()}
                for rec in reader]
    rows = [r for r in rows if any(r.values())]
    return SourceData(rows=rows, fields=fields, name=path.name, as_of=_file_date(path, ctx))


READERS = {"xlsx-sheet": read_xlsx_sheet, "json-files": read_json_files, "csv": read_csv}


class Sources:
    """One run's view of the declared sources. A workbook is opened once, however many types read it."""

    def __init__(self, sources: dict, tz, today: date):
        self.sources, self.tz, self.today = sources, tz, today
        self._books: dict = {}
        self._read: dict = {}

    def workbook(self, path: Path):
        key = str(Path(path).resolve())
        if key not in self._books:
            import openpyxl                      # imported here, so only a workbook source needs it
            self._books[key] = openpyxl.load_workbook(path, read_only=False, data_only=True)
        return self._books[key]

    def read(self, name: str, sheet=None) -> SourceData:
        if (name, sheet) not in self._read:
            conf = self.sources[name]
            self._read[(name, sheet)] = READERS[conf["kind"]](conf, sheet, self)
        return self._read[(name, sheet)]

    def close(self) -> None:
        for wb in self._books.values():
            wb.close()
        self._books.clear()
