"""One-time import of earlier entity and people pages (.docx) into Manifold pages.

Only adds: it never overwrites a page, and a second run adds nothing.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

import docx

import manifold_config
from manifold_pages import (Page, load_config, now_local, page_path, parse_page, person_slug, render_page,
                            safe_segment, timeline_entry)
from manifold_seed import _norm, _words

LABELS = ("Type", "Status", "Last updated", "Aliases", "Links")
IMPORT_HEADING = "### Imported from the earlier entity page"
from manifold_private import POINTER, private_dir, write_rapport  # noqa: E402

RAPPORT_LINE = "Personal brain only. Never copy into a shared brain, drafts to others, or customer documents."
def _work() -> Path:
    return manifold_config.state_dir(load_config()) / "work"


@dataclass
class ImportReport:
    created: list = field(default_factory=list)
    merged: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    missing_keys: list = field(default_factory=list)


# ---------------------------------------------------------------- entity files

def _strip_bullet(t: str) -> str:
    return re.sub(r"^[•·\-\*]\s*", "", t.strip())


def convert_timeline_line(line: str, default_source: str = "unknown"):
    line = _strip_bullet(line)
    m = re.match(r"^(\d{4}-\d{2}-\d{2}):\s*(.*)$", line)
    approx = False
    if m:
        date = m.group(1)
    else:
        m = re.match(r"^(\d{4}-\d{2}):\s*(.*)$", line)
        if not m:
            return None
        date, approx = m.group(1) + "-01", True
    text = m.group(2).strip()
    sm = re.match(r"^(.*) \(source: (.*)\)$", text)
    if sm:
        text, source = sm.group(1).strip(), sm.group(2).strip()
    else:
        source = default_source
    if approx:
        text += ", date approximate (month only)"
    return f"- {date} 00:00: {text} (source: {source})"


def _parse_header(paras: list) -> dict:
    joined = "   ".join(paras)
    rx = re.compile(r"(?:(?<=\s)|^)(" + "|".join(re.escape(l) for l in LABELS) + r"):\s*")
    hits = list(rx.finditer(joined))
    out = {}
    for i, m in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else len(joined)
        out[m.group(1)] = joined[m.end():end].strip().rstrip("|").strip()
    return out


def read_entity_docx(path: Path) -> dict:
    path = Path(path)
    paras = [p.text.strip() for p in docx.Document(str(path)).paragraphs if p.text.strip()]
    low = [p.lower() for p in paras]
    t_i = low.index("compiled truth") if "compiled truth" in low else len(paras)
    l_i = low.index("timeline") if "timeline" in low else len(paras)
    title = paras[0] if paras else path.stem
    header = _parse_header(paras[1:t_i])
    truth = [_strip_bullet(p) for p in paras[t_i + 1:l_i]] if t_i < len(paras) else []
    timeline, undated = [], []
    for p in paras[l_i + 1:] if l_i < len(paras) else []:
        conv = convert_timeline_line(p, f"earlier entity page {path.name}")
        (timeline if conv else undated).append(conv or _strip_bullet(p))
    return {"title": title, "kind": header.get("Type", "").strip().lower(), "header": header,
            "truth": truth, "timeline": timeline, "undated": undated}


def merge_into(page: Page, truth_lines: list, timeline: list, imported_on: str) -> Page:
    truth, tl = page.truth, list(page.timeline)
    changed = False
    if IMPORT_HEADING not in truth and truth_lines:
        block = f"{IMPORT_HEADING} ({imported_on})\n" + "\n".join(f"- {l}" for l in truth_lines)
        truth = (truth.rstrip("\n") + "\n\n" + block) if truth.strip() else block
        changed = True
    new = [e for e in timeline if e not in tl]
    if new:
        tl = sorted(tl + new, key=lambda l: l[2:18], reverse=True)
        changed = True
    if not changed:
        return page
    return replace(page, truth=truth, timeline=tl)


def _entity_files(import_dir: Path) -> list:
    base = Path(import_dir) / "entities"
    return sorted(p for p in base.rglob("*.docx") if not p.name.startswith("~$"))


def _match_customer(name: str, cmap: dict):
    n = _norm(name)
    for folder, c in cmap.get("customers", {}).items():
        names = [folder] + list(c.get("account_names", [])) + list(c.get("aliases", []))
        for cand in names:
            cn = _norm(cand)
            if n and cn and (n == cn or n.startswith(cn) or cn.startswith(n)):
                return folder
    return None


def propose_entities(import_dir: Path, cmap: dict, root: Path) -> dict:
    root, base = Path(root), Path(import_dir) / "entities"
    out = {}
    for p in _entity_files(import_dir):
        rel = p.relative_to(base).as_posix()
        e = read_entity_docx(p)
        if e["kind"] == "project":
            m = re.search(r"Customer:\s*([^(;]+)", e["header"].get("Links", ""))
            cust_name = m.group(1).strip() if m else ""
            folder = _match_customer(cust_name, cmap) if cust_name else None
            target, best = None, 0
            if folder:
                pw = _words(e["title"])
                alias_norms = {_norm(a) for a in re.split(r"[,;]", re.sub(r"\([^)]*\)", "", e["header"].get("Aliases", "")))
                               if a.strip()}
                for f in sorted((root / "customers" / safe_segment(folder) / "engagements").glob("*.md")):
                    pg = parse_page(f.read_text(encoding="utf-8", errors="replace"))
                    if _norm(pg.title) in alias_norms:
                        best, target = 10 ** 6, f.relative_to(root).as_posix()
                        break
                    ew = set(_words(pg.title))
                    for a in (pg.fm.get("aliases") or []):
                        ew |= set(_words(a))
                    hits = sum(1 for w in pw if w in ew)
                    if pw and hits * 2 >= len(pw) and hits > best:
                        best, target = hits, f.relative_to(root).as_posix()
            out[rel] = target
        else:
            folder = _match_customer(e["title"], cmap)
            out[rel] = page_path("customer", folder or e["title"])
    return out


def import_entities(root: Path, import_dir: Path, mapping: dict, now: datetime) -> ImportReport:
    root, base = Path(root), Path(import_dir) / "entities"
    rep = ImportReport()
    on = now.strftime("%Y-%m-%d")
    for rel, target in mapping.items():
        if not target:
            rep.skipped.append(f"{rel} (no target page)")
            continue
        e = read_entity_docx(base / rel)
        for u in e["undated"]:
            rep.skipped.append(f"{rel} (timeline line not dated: {u[:60]})")
        lines = [f"{k} (earlier page): {e['header'][k]}" for k in ("Status", "Aliases", "Links", "Last updated")
                 if e["header"].get(k)] + e["truth"]
        dest = root / target
        if dest.exists():
            page = parse_page(dest.read_text(encoding="utf-8", errors="replace"))
            new = merge_into(page, lines, e["timeline"], on)
            if new != page:
                dest.write_text(render_page(new), encoding="utf-8")
                rep.merged.append(target)
            continue
        parts = target.split("/")
        customer = parts[1] if parts[0] == "customers" and len(parts) > 2 else "_general"
        ptype = "customer" if e["kind"] == "customer" else "engagement"
        stamp = timeline_entry(now, "created from the earlier entity page", f"_Claude/entities/{rel}")
        page = Page(fm={"type": ptype, "status": "unverified", "customer": customer}, title=e["title"], truth="",
                    timeline=[stamp])
        page = merge_into(page, lines, e["timeline"], on)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(render_page(page), encoding="utf-8")
        rep.created.append(target)
        rep.missing_keys.append(target)
    return rep


# ---------------------------------------------------------------- people files

def read_people_index(path: Path) -> dict:
    rows, header = {}, None
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if header is None:
            header = [c.lower() for c in cells]
            continue
        if all(set(c) <= set("-: ") for c in cells):
            continue
        rec = dict(zip(header, cells))
        fname = rec.get("file", "")
        slug = Path(fname).stem if fname else person_slug(rec.get("person", ""))
        if slug:
            rows[slug] = rec
    return rows


def import_people(root: Path, import_dir: Path, now: datetime, cmap: dict | None = None) -> ImportReport:
    root, pdir = Path(root), Path(import_dir) / "people"
    rep = ImportReport()
    idx = read_people_index(pdir / "index.md") if (pdir / "index.md").exists() else {}
    for f in sorted(pdir.glob("*.md")):
        if f.name.lower() == "index.md":
            continue
        slug = f.stem
        rel = page_path("person", slug)
        if (root / rel).exists():
            rep.skipped.append(f"{rel} (page already exists)")
            continue
        row = idx.get(slug, {})
        text = f.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
        m = re.search(r"^# (.+)$", text, re.M)
        name = m.group(1).strip() if m else (row.get("person") or slug.replace("-", " ").title())
        notes_part = text.split("## Notes", 1)[1] if "## Notes" in text else ""
        notes = [ln for ln in notes_part.split("\n") if ln.startswith("- ")]
        pronouns = [ln.strip() for ln in text.split("\n") if ln.strip().lower().startswith("pronouns:")]
        email, company = row.get("email", ""), row.get("company", "")
        role = row.get("role") or row.get("title") or ""
        customer = "_general"
        if company and cmap:
            customer = _match_customer(company, cmap) or "_general"
        truth_lines = []
        if role:
            truth_lines.append(f"- Role: {role}")
        if company:
            truth_lines.append(f"- Company: {company}")
        if not truth_lines:
            truth_lines.append("- No role or company recorded in the earlier people page.")
        truth_lines += pronouns
        rapport = "## Rapport notes\n" + POINTER
        if notes:
            write_rapport(private_dir(), slug, name, RAPPORT_LINE + "\n\n" + "\n".join(notes))
        fm = {"type": "person", "status": "unverified", "customer": customer, "email": email, "company": company,
              "rapport": "private" if notes else "none", "aliases": [name]}
        last = row.get("last note", "")
        tl = timeline_entry(now, "imported from the earlier people page" + (f" (last note {last})" if last else ""),
                            f"_Claude/people/{f.name}")
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(render_page(Page(fm=fm, title=name, truth="\n".join(truth_lines) + "\n\n" + rapport,
                                         timeline=[tl])), encoding="utf-8")
        rep.created.append(rel)
        if not email:
            rep.missing_keys.append(rel)
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--propose", action="store_true")
    ap.add_argument("--run", action="store_true")
    a = ap.parse_args(manifold_config.apply_cli_config(list(sys.argv[1:] if argv is None else argv)))
    cfg = load_config()
    root = Path(cfg["brain_dir"])
    map_path = cfg.get("customer_map_path")
    if not map_path:
        raise SystemExit("customer_map_path is not set in the config; the import reads the customer map from it")
    cmap = json.loads(Path(map_path).read_text(encoding="utf-8"))
    imp = root / "_import"
    if a.propose:
        m = propose_entities(imp, cmap, root)
        work = _work()
        work.mkdir(parents=True, exist_ok=True)
        (work / "entity-map.proposed.json").write_text(json.dumps(m, indent=1), encoding="utf-8")
        for k, v in m.items():
            print(f"{k} -> {v}")
        return 0
    if a.run:
        mapping = cmap.get("entities")
        if mapping is None:
            raise SystemExit("the customer map has no 'entities' map; run --propose and confirm it first")
        now = now_local()
        r1 = import_entities(root, imp, mapping, now)
        r2 = import_people(root, imp, now, cmap)
        for label, r in (("entities", r1), ("people", r2)):
            print(f"{label}: created {len(r.created)}, merged {len(r.merged)}, skipped {len(r.skipped)}, "
                  f"missing keys {len(r.missing_keys)}")
            for s in r.skipped:
                print("   skipped:", s)
        return 0
    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
