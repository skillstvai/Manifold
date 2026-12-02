"""Generate offering and problem pages from the offer catalog workbook. Read only on the catalog."""
from __future__ import annotations

import copy
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import openpyxl

import manifold_config
from manifold_pages import (Page, load_config, page_path, parse_page, render_page, timeline_entry, tz, tz_suffix)

VIS_BY_FILL = {"1F2A44": "C", "595959": "I", "7F6000": "C/I"}
DEFAULT_MAP = {
    "sheets": {"offers": "Offers", "problems": "Problems", "proof": "Proof", "restricted": "Restricted"},
    "columns": {"offer_id": "offer_id", "problem_id": "problem_id", "proof_id": "proof_id", "name": "name",
                "short_name": "short_name", "group": "group", "status": "status", "proof_ids": "proof_ids",
                "statement": "statement", "approved": "approved_for_customer", "retired": "retired",
                "restricted": "restricted"},
    "offer_links": ["starts_with", "leads_to", "pairs_with", "components", "start_offer_ids", "scale_offer_ids"],
    "problem_links": ["problem_ids"],
    "review_fields": ["status", "last_validated", "validated_by", "open_issues"],
    "restricted_tag": "restricted",
}


def catalog_map(cfg: dict) -> dict:
    """The sheet and column names to read: DEFAULT_MAP with the config's catalog_map laid over it."""
    out = copy.deepcopy(DEFAULT_MAP)
    for key, value in (cfg.get("catalog_map") or {}).items():
        if key not in out:
            raise ValueError("catalog_map: unknown key %r (known: %s)" % (key, ", ".join(out)))
        if isinstance(out[key], dict):
            unknown = sorted(set(value) - set(out[key]))
            if unknown:
                raise ValueError("catalog_map.%s: unknown name(s) %s (known: %s)"
                                 % (key, ", ".join(unknown), ", ".join(out[key])))
            out[key].update({k: str(v) for k, v in value.items()})
        elif isinstance(out[key], list):
            out[key] = [str(v) for v in value]
        else:
            out[key] = str(value)
    return out


@dataclass
class Catalog:
    offers: list = field(default_factory=list)
    problems: list = field(default_factory=list)
    proof: dict = field(default_factory=dict)
    vis: dict = field(default_factory=dict)
    modified: date = None
    warnings: list = field(default_factory=list)
    source_name: str = ""
    restricted_offer_ids: set = field(default_factory=set)
    map: dict = field(default_factory=dict)
    boilerplate: str = ""


@dataclass
class GenReport:
    written: list = field(default_factory=list)
    unchanged: int = 0
    tombstoned: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v).strip()


def _read_sheet(wb, name: str, cat: Catalog, idcol: str) -> list:
    if name not in wb.sheetnames:
        cat.warnings.append(f"sheet {name} is missing from the catalog")
        return []
    ws = wb[name]
    headers, vis = [], {}
    for c in ws[1]:
        h = _cell(c.value)
        if not h:
            headers.append(None)
            continue
        headers.append(h)
        rgb = ""
        if c.fill is not None and c.fill.fill_type:
            rgb = str(c.fill.fgColor.rgb or "")[-6:].upper()
        if rgb in VIS_BY_FILL:
            vis[h] = VIS_BY_FILL[rgb]
        else:
            vis[h] = "I"
            cat.warnings.append(
                f"{name}.{h}: unknown header fill {rgb or 'none'}, treated as internal (visibility not confirmed)")
    cat.vis[name] = vis
    rows = []
    for n, r in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        row = {h: _cell(v) for h, v in zip(headers, r) if h}
        if not any(row.values()):
            continue
        if not row.get(idcol):
            cat.warnings.append(f"{name} row {n}: no {idcol}, skipped")
            continue
        rows.append(row)
    return rows


def load_catalog(path: Path) -> Catalog:
    path = Path(path)
    cfg = load_config()
    cat = Catalog(modified=datetime.fromtimestamp(path.stat().st_mtime, tz()).date(), source_name=path.name)
    cat.boilerplate = manifold_config.text(cfg, "catalog_boilerplate")
    cat.map = catalog_map(cfg)
    sheet, col = cat.map["sheets"], cat.map["columns"]
    wb = openpyxl.load_workbook(path, read_only=False, data_only=True)
    cat.offers = _read_sheet(wb, sheet["offers"], cat, col["offer_id"])
    cat.problems = _read_sheet(wb, sheet["problems"], cat, col["problem_id"])
    proofs = _read_sheet(wb, sheet["proof"], cat, col["proof_id"])
    cat.proof = {p[col["proof_id"]]: p for p in proofs}
    rows = _read_sheet(wb, sheet["restricted"], cat, col["offer_id"])
    cat.restricted_offer_ids = {r[col["offer_id"]] for r in rows}
    cat.restricted_offer_ids |= {o[col["offer_id"]] for o in cat.offers if o.get(col["restricted"], "").strip()}
    wb.close()
    return cat


def engagement_offer_index(root: Path) -> dict:
    out: dict = {}
    for p in sorted(Path(root).glob("customers/*/engagements/*.md")):
        page = parse_page(p.read_text(encoding="utf-8", errors="replace"))
        offers = page.fm.get("offers") or []
        if isinstance(offers, str):
            offers = [offers] if offers else []
        for oid in offers:
            out.setdefault(oid, []).append({
                "page": p.relative_to(root).as_posix(), "title": page.title,
                "customer": page.fm.get("customer", "_general"), "hours": page.fm.get("hours", "")})
    return out


def _ids(value: str) -> list:
    return [x.strip() for x in value.replace("\n", ";").split(";") if x.strip()]


def _format(field_name: str, value: str, m: dict) -> str:
    if field_name in m["offer_links"]:
        return ", ".join(f"[{i}](../offerings/{i}.md)" for i in _ids(value))
    if field_name in m["problem_links"]:
        return ", ".join(f"[{i}](../problems/{i}.md)" for i in _ids(value))
    if "\n" in value:
        return "\n" + "\n".join(f"- {ln.strip()}" for ln in value.split("\n") if ln.strip())
    return value


def _field_lines(names: list, row: dict, m: dict) -> list:
    out = []
    for n in names:
        v = row.get(n, "")
        if v:
            out.append(f"**{n}:** {_format(n, v, m)}")
    return out


def _proof_split(row: dict, cat: Catalog):
    col = (cat.map or DEFAULT_MAP)["columns"]
    safe, internal = [], []
    for pid in _ids(row.get(col["proof_ids"], "")):
        p = cat.proof.get(pid)
        if not p:
            internal.append(f"- {pid} (proof row not found in the catalog)")
            continue
        text = p.get(col["statement"]) or pid
        cleared = p.get(col["approved"], "").lower() == "yes" and p.get(col["retired"], "").lower() != "yes"
        if cleared:
            safe.append(f"- {text}")
        else:
            internal.append(f"- {text} (not cleared for customer use)")
    return safe, internal


def _render(row: dict, sheet_key: str, cat: Catalog, used_by: list, page_type: str, id_key: str, title: str,
            aliases: list) -> str:
    m = cat.map or DEFAULT_MAP
    col = m["columns"]
    vis = cat.vis.get(m["sheets"][sheet_key], {})
    review = [n for n in m["review_fields"] if n in vis]
    safe_names = [n for n in vis if vis[n] == "C" and n not in (col["name"], col["proof_ids"])]
    internal_names = [n for n in vis if vis[n] != "C" and n != col["proof_ids"] and n not in review]
    safe_lines = _field_lines(safe_names, row, m)
    internal_lines = _field_lines(internal_names, row, m)
    proof_safe, proof_internal = _proof_split(row, cat)
    if proof_safe:
        safe_lines.append("**proof:**\n" + "\n".join(proof_safe))
    if proof_internal:
        internal_lines.append("**proof:**\n" + "\n".join(proof_internal))
    review_lines = _field_lines(review, row, m)
    status = "verified" if row.get(col["status"], "").strip().lower() == "reviewed" else "unverified"
    when = cat.modified
    fm = {"type": page_type, "status": status, "customer": "_general", "generated": "true",
          id_key: row[id_key], col["group"]: row.get(col["group"], ""), "review_status": row.get(col["status"], ""),
          "aliases": aliases, "updated": when.isoformat(), "last_active": f"{when.isoformat()} 00:00{tz_suffix()}"}
    if page_type == "offering" and row[id_key] in cat.restricted_offer_ids:
        fm["sensitivity"] = m["restricted_tag"]
    fm = {k: v for k, v in fm.items() if v != ""}
    used = [f"- [{u['title']}](../{u['page']}) ({u['customer']}" + (f", {u['hours']} hours)" if u.get("hours") else ")")
            for u in used_by] or ["None recorded yet."]
    truth = "\n\n".join([
        cat.boilerplate or manifold_config.text(load_config(), "catalog_boilerplate"), "### Customer-safe\n" + "\n\n".join(safe_lines),
        "### Internal only\n" + "\n\n".join(internal_lines),
        "### Review status\n" + "\n\n".join(review_lines),
        "### Engagements that used it\n" + "\n".join(used)])
    tl = timeline_entry(datetime(when.year, when.month, when.day, tzinfo=tz()),
                        f"generated from catalog row {row[id_key]}",
                        f"{cat.source_name}, modified {when.isoformat()}")
    return render_page(Page(fm=fm, title=title, truth=truth, timeline=[tl]))


def render_offer(offer: dict, cat: Catalog, used_by: list) -> str:
    col = (cat.map or DEFAULT_MAP)["columns"]
    aliases = []
    for a in (offer.get(col["name"], ""), offer.get(col["short_name"], "")):
        if a and a not in aliases:
            aliases.append(a)
    return _render(offer, "offers", cat, used_by, "offering", col["offer_id"],
                   offer.get(col["name"]) or offer[col["offer_id"]], aliases)


def render_problem(problem: dict, cat: Catalog) -> str:
    key = (cat.map or DEFAULT_MAP)["columns"]["problem_id"]
    pid = problem[key]
    human = pid.replace("-", " ").capitalize()
    return _render(problem, "problems", cat, [], "problem", key, human, [human, pid] if human != pid else [pid])


def _write_if_changed(root: Path, rel: str, text: str, rep: GenReport) -> None:
    dest = Path(root) / rel
    if dest.exists() and dest.read_text(encoding="utf-8") == text:
        rep.unchanged += 1
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".md.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(dest)
    rep.written.append(rel)


def _tombstone(root: Path, folder: str, keep: set, id_key: str, rep: GenReport, when: date, rows_read: int) -> None:
    d = Path(root) / folder
    if not d.is_dir():
        return
    if rows_read == 0:
        rep.warnings.append(f"{folder}: no catalog rows were read, tombstoning skipped")
        return
    live, gone = 0, []
    for p in sorted(d.glob("*.md")):
        page = parse_page(p.read_text(encoding="utf-8", errors="replace"))
        if page.fm.get("generated") != "true" or page.fm.get("tombstoned") == "true":
            continue
        live += 1
        if page.fm.get(id_key) not in keep:
            gone.append((p, page))
    if live >= 5 and len(gone) * 5 > live:
        rep.warnings.append(f"{folder}: refused to tombstone {len(gone)} of {live} pages in one run; check the catalog")
        return
    for p, page in gone:
        page.fm["tombstoned"] = "true"
        page.fm["status"] = "retired"
        page.truth = f"This page is no longer in the catalog (checked {when.isoformat()}). Treat it as retired."
        p.write_text(render_page(page), encoding="utf-8")
        rep.tombstoned.append(p.relative_to(root).as_posix())


def generate(root: Path, catalog_path: Path) -> GenReport:
    root = Path(root)
    cat = load_catalog(catalog_path)
    col = cat.map["columns"]
    rep = GenReport(warnings=list(cat.warnings))
    index = engagement_offer_index(root)
    offer_ids, problem_ids = set(), set()
    for o in cat.offers:
        oid = o[col["offer_id"]]
        offer_ids.add(oid)
        _write_if_changed(root, page_path("offering", oid), render_offer(o, cat, index.get(oid, [])), rep)
    for pr in cat.problems:
        pid = pr[col["problem_id"]]
        problem_ids.add(pid)
        _write_if_changed(root, page_path("problem", pid), render_problem(pr, cat), rep)
    _tombstone(root, "offerings", offer_ids, col["offer_id"], rep, cat.modified, len(cat.offers))
    _tombstone(root, "problems", problem_ids, col["problem_id"], rep, cat.modified, len(cat.problems))
    return rep


def main() -> int:
    manifold_config.apply_cli_config(sys.argv[1:])
    cfg = load_config()
    if not cfg.get("catalog_path"):
        raise SystemExit("catalog_path is not set in the config; the offer catalog adapter is off")
    rep = generate(Path(cfg["brain_dir"]), Path(cfg["catalog_path"]))
    print(f"catalog: written {len(rep.written)}, unchanged {rep.unchanged}, tombstoned {len(rep.tombstoned)}, "
          f"warnings {len(rep.warnings)}")
    for w in rep.warnings:
        print("  warning:", w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
