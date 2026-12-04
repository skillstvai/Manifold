import json
import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

import manifold_sources as ms
from fixtures.make_sources import make_csv, make_snapshot, make_workbook
from manifold_sources import SourceError, Sources

TZ = ZoneInfo("America/Chicago")
TODAY = date(2026, 12, 1)
NOON = datetime(2026, 11, 20, 12, 0, tzinfo=TZ).timestamp()


def sources(conf, today=TODAY):
    return Sources({"s": conf}, TZ, today)


def test_a_workbook_sheet_gives_rows_keyed_by_its_header_row(tmp_path):
    book = make_workbook(tmp_path)
    os.utime(book, (NOON, NOON))
    got = sources({"kind": "xlsx-sheet", "path": str(book)}).read("s", "Kits")
    assert got.fields == ["kit_id", "name", "summary", "tool_ids", "steps", "size"]
    assert got.rows[0]["kit_id"] == "trail-kit" and got.rows[0]["steps"] == "Pack\nCheck"
    assert got.rows[1]["steps"] == "" and len(got.rows) == 2
    assert (got.name, got.as_of, got.dated, got.snapshot, got.warnings) == ("Field Guide.xlsx", date(2026, 11, 20), "modified", False, [])


def test_a_workbook_is_opened_once_however_many_sheets_are_read(tmp_path, monkeypatch):
    import openpyxl
    book = make_workbook(tmp_path)
    opened, real = [], openpyxl.load_workbook
    monkeypatch.setattr(openpyxl, "load_workbook", lambda *a, **k: opened.append(a[0]) or real(*a, **k))
    s = Sources({"a": {"kind": "xlsx-sheet", "path": str(book)}, "b": {"kind": "xlsx-sheet", "path": str(book)}}, TZ, TODAY)
    assert len(s.read("a", "Kits").rows) == 2 and len(s.read("a", "Tools").rows) == 2 and len(s.read("b", "Kits").rows) == 2
    s.close()
    assert len(opened) == 1


def test_header_fill_is_not_read_and_blank_rows_and_columns_are_left_out(tmp_path):
    import openpyxl
    from openpyxl.styles import PatternFill
    book = make_workbook(tmp_path)
    wb = openpyxl.load_workbook(book)
    ws = wb["Kits"]
    ws["A1"].fill = PatternFill("solid", fgColor="00FF0000")
    ws.cell(row=1, column=8, value="  ")                   # a header cell with no name
    ws.cell(row=4, column=8, value="stray")                # a value under it, on an otherwise blank row
    ws.cell(row=5, column=1, value=7.0)
    wb.save(book)
    got = sources({"kind": "xlsx-sheet", "path": str(book)}).read("s", "Kits")
    assert "" not in got.fields and len(got.fields) == 6
    assert [r["kit_id"] for r in got.rows] == ["trail-kit", "camp-kit", "7"]


def test_a_missing_sheet_and_a_missing_workbook_say_so(tmp_path):
    book = make_workbook(tmp_path, tools=None)
    with pytest.raises(SourceError, match="sheet Tools is missing from Field Guide.xlsx"):
        sources({"kind": "xlsx-sheet", "path": str(book)}).read("s", "Tools")
    with pytest.raises(FileNotFoundError):
        sources({"kind": "xlsx-sheet", "path": str(tmp_path / "gone.xlsx")}).read("s", "Kits")


def test_the_newest_snapshot_is_chosen_by_the_date_in_its_name(tmp_path):
    folder = tmp_path / "orders"
    old = make_snapshot(folder, "2026-11-29", orders=[{"order_id": "old"}])
    new = make_snapshot(folder, "2026-11-30")
    os.utime(new, (NOON - 86400 * 30, NOON - 86400 * 30))          # older on disk, newer by name
    os.utime(old, (NOON, NOON))
    got = sources({"kind": "json-files", "folder": str(folder), "pattern": "orders-*.json", "records": "value"}).read("s")
    assert got.name == "orders-2026-11-30.json" and got.as_of == date(2026, 11, 30) and got.dated == "dated"
    assert got.snapshot is True and got.warnings == []
    assert got.fields == ["order_id", "title", "buyer", "kit", "total"]
    assert [r["total"] for r in got.rows] == ["1200", "800.5"]


def test_a_snapshot_with_no_date_in_its_name_goes_by_modified_time(tmp_path):
    folder = tmp_path / "orders"
    a = make_snapshot(folder, name="orders-first.json", orders=[{"order_id": "a"}])
    b = make_snapshot(folder, name="orders-second.json", orders=[{"order_id": "b"}])
    os.utime(a, (NOON, NOON))
    os.utime(b, (NOON - 86400, NOON - 86400))
    got = sources({"kind": "json-files", "folder": str(folder), "pattern": "orders-*.json", "records": "value"}).read("s")
    assert got.name == "orders-first.json" and got.as_of == date(2026, 11, 20) and got.dated == "modified"


def test_a_compact_date_in_the_name_is_read_too(tmp_path):
    make_snapshot(tmp_path / "orders", name="orders-20261128.json")
    got = sources({"kind": "json-files", "folder": str(tmp_path / "orders"), "records": "value"}).read("s")
    assert got.as_of == date(2026, 11, 28) and got.dated == "dated" and len(got.rows) == 2


def test_a_file_that_is_itself_a_list_needs_no_records_path(tmp_path):
    folder = tmp_path / "orders"
    folder.mkdir()
    (folder / "orders-2026-11-30.json").write_text(json.dumps([{"order_id": "x", "tags": ["a", "b"], "paid": True,
                                                                "note": None, "meta": {"k": 1}}]), encoding="utf-8")
    got = sources({"kind": "json-files", "folder": str(folder)}).read("s")       # the pattern defaults to *.json
    assert got.rows == [{"order_id": "x", "tags": "a; b", "paid": "true", "note": "", "meta": '{"k": 1}'}]


def test_a_snapshot_older_than_stale_days_warns(tmp_path):
    make_snapshot(tmp_path / "orders", "2026-11-20")
    conf = {"kind": "json-files", "folder": str(tmp_path / "orders"), "records": "value"}
    assert sources(conf).read("s").warnings == ["the newest file, orders-2026-11-20.json, is 11 days old (stale_days is 7)"]
    assert sources({**conf, "stale_days": 30}).read("s").warnings == []
    assert sources(conf, today=date(2026, 11, 27)).read("s").warnings == []       # seven days is not yet stale


def test_a_snapshot_source_with_nothing_to_read_says_why(tmp_path):
    conf = {"kind": "json-files", "folder": str(tmp_path / "orders"), "pattern": "orders-*.json", "records": "value"}
    with pytest.raises(SourceError, match="folder .*orders does not exist"):
        sources(conf).read("s")
    (tmp_path / "orders").mkdir()
    with pytest.raises(SourceError, match=r"no file in .* matches orders-\*\.json"):
        sources(conf).read("s")
    make_snapshot(tmp_path / "orders")
    with pytest.raises(SourceError, match="orders-2026-11-30.json has no record list at data.items"):
        sources({**conf, "records": "data.items"}).read("s")
    with pytest.raises(SourceError, match="exported is not a list of records"):
        sources({**conf, "records": "exported"}).read("s")


def test_an_empty_snapshot_gives_no_rows(tmp_path):
    make_snapshot(tmp_path / "orders", orders=[])
    assert sources({"kind": "json-files", "folder": str(tmp_path / "orders"), "records": "value"}).read("s").rows == []


@pytest.mark.parametrize("bom", [False, True])
def test_a_csv_is_read_as_utf_8_with_or_without_a_byte_order_mark(tmp_path, bom):
    path = make_csv(tmp_path, text="venue_id,name,city\nhall-1,Café Harbour, Lakeside \n,,\n", bom=bom)
    os.utime(path, (NOON, NOON))
    got = sources({"kind": "csv", "path": str(path)}).read("s")
    assert got.fields == ["venue_id", "name", "city"]
    assert got.rows == [{"venue_id": "hall-1", "name": "Café Harbour", "city": "Lakeside"}]
    assert (got.name, got.as_of, got.dated, got.snapshot) == ("venues.csv", date(2026, 11, 20), "modified", False)


def test_every_declared_kind_has_a_reader_with_the_one_shape():
    import inspect
    import manifold_declare
    assert set(ms.READERS) == set(manifold_declare.SOURCE_KEYS)
    for reader in ms.READERS.values():
        assert list(inspect.signature(reader).parameters) == ["conf", "sheet", "ctx"]


def test_a_source_is_read_once_per_run(tmp_path, monkeypatch):
    path = make_csv(tmp_path)
    s = sources({"kind": "csv", "path": str(path)})
    first = s.read("s")
    path.unlink()
    assert s.read("s") is first


def test_the_module_loads_and_reads_a_csv_without_openpyxl(tmp_path):
    import subprocess
    import sys
    from pathlib import Path
    poison = tmp_path / "poison"
    poison.mkdir()
    (poison / "openpyxl.py").write_text('raise ImportError("openpyxl is not installed here")\n', encoding="utf-8")
    path = make_csv(tmp_path)
    code = ("import sys, datetime, zoneinfo, manifold_sources as m; "
            "s = m.Sources({'v': {'kind': 'csv', 'path': sys.argv[1]}}, zoneinfo.ZoneInfo('UTC'), datetime.date(2026, 12, 1)); "
            "print(len(s.read('v').rows))")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(poison), str(Path(ms.__file__).parent)]))
    r = subprocess.run([sys.executable, "-c", code, str(path)], capture_output=True, text=True, timeout=60, env=env)
    assert r.returncode == 0 and r.stdout.strip() == "2", r.stdout + r.stderr


def test_a_cell_that_is_not_a_finite_number_is_text_not_a_crash():
    for v in (float("nan"), float("inf"), float("-inf")):
        assert ms.cell(v) == str(v)
    assert ms.cell(3.0) == "3" and ms.cell(2.5) == "2.5"
