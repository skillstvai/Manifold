"""Seed Manifold customer and engagement pages from a D365 opportunity export and the customer folders."""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import manifold_config
from manifold_inbox import write_finding
from manifold_pages import (Page, load_config, now_local, page_path, parse_page, render_page, safe_segment,
                            slugify, timeline_entry)

STOPWORDS = {"inc", "llc", "ltd", "corp", "corporation", "co", "company", "group", "the"}
def _work() -> Path:
    return manifold_config.state_dir(load_config()) / "work"


@dataclass
class SeedReport:
    created: list = field(default_factory=list)
    skipped_existing: int = 0
    unmatched_opps: list = field(default_factory=list)
    inbox: list = field(default_factory=list)


def load_opportunities(path: Path) -> list:
    return json.loads(Path(path).read_text(encoding="utf-8"))["opportunities"]


def _norm(name: str) -> str:
    words = re.sub(r"[^a-z0-9]+", " ", name.lower()).split()
    return " ".join(w for w in words if w not in STOPWORDS)


def _words(name: str) -> list:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).split()


def _folders(customers_dir: Path) -> list:
    return sorted(p.name for p in Path(customers_dir).iterdir() if p.is_dir() and not p.name.startswith("."))


def _subfolders(folder: Path) -> list:
    return sorted(p.name for p in folder.iterdir() if p.is_dir() and not p.name.startswith("."))


def propose_map(opps: list, customers_dir: Path) -> dict:
    customers_dir = Path(customers_dir)
    folders = _folders(customers_dir)
    out = {"customers": {}, "unmatched_accounts": [], "unmatched_folders": []}
    norms = {f: _norm(f) for f in folders}
    matched_accounts: dict = {}
    try:
        known_domains = load_config().get("known_domains") or {}
    except Exception:
        known_domains = {}
    for o in opps:
        an = _norm(o["account_name"])
        hit = None
        for f, fn in norms.items():
            if an and fn and (an == fn or an.startswith(fn) or fn.startswith(an)):
                hit = f
                break
        if hit is None:
            if o["account_name"] not in out["unmatched_accounts"]:
                out["unmatched_accounts"].append(o["account_name"])
            continue
        c = out["customers"].setdefault(hit, {"account_ids": [], "account_names": [], "domains": list(known_domains.get(hit, [])),
                                              "aliases": [], "projects": {}})
        if o["account_id"] not in c["account_ids"]:
            c["account_ids"].append(o["account_id"])
            c["account_names"].append(o["account_name"])
        matched_accounts.setdefault(hit, []).append(o)
    for f, c in out["customers"].items():
        subs = _subfolders(customers_dir / f)
        for sub in subs:
            sw = _words(sub)
            best = None
            for o in matched_accounts[f]:
                ow = set(_words(o["name"]))
                hits = sum(1 for w in sw if w in ow)
                if sw and hits * 2 >= len(sw) and (best is None or hits > best[0]):
                    best = (hits, o["opportunity_id"])
            if best and best[1] not in c["projects"].values():
                c["projects"][sub] = best[1]
            else:
                c["projects"][sub] = None
    out["unmatched_folders"] = [f for f in folders if f not in out["customers"]]
    return out


def existing_keys(root: Path) -> dict:
    keys: dict = {}
    root = Path(root)
    for p in sorted(root.glob("customers/*/customer.md")) + sorted(root.glob("customers/*/engagements/*.md")):
        try:
            page = parse_page(p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        rel = p.relative_to(root).as_posix()
        k = page.fm.get("key")
        if k:
            keys[k] = rel
        if page.fm.get("opportunity_id"):
            keys[f"opp:{page.fm['opportunity_id']}"] = rel
        ids = page.fm.get("account_ids") or []
        for a in ([ids] if isinstance(ids, str) else ids):
            keys[f"account:{a}"] = rel
        if page.fm.get("type") == "customer":
            keys[f"customer:{p.parent.name}"] = rel
    return keys


def find_deliverables(folder: Path, kinds: dict | None = None) -> dict:
    """{kind: [file names, newest first]} for the files in folder. Kinds come from the config's document_kinds;
    with none configured, a file's kind is its file type."""
    import manifold_documents
    compiled = manifold_documents.compile_kinds(kinds)
    found: dict = {k: [] for k, _ in compiled}
    folder = Path(folder)
    if not folder.is_dir():
        return found
    for p in folder.iterdir():
        if not p.is_file():
            continue
        kind = manifold_documents.kind_of(p.name, compiled)
        if kind:
            found.setdefault(kind, []).append((p.stat().st_mtime, p.name))
    order = list(found) if compiled else sorted(found)
    return {k: [n for _, n in sorted(found[k], reverse=True)] for k in order}


def _deliverable_lines(dl: dict) -> str:
    parts = [f"{k}: {'; '.join(v)}" for k, v in dl.items() if v]
    return "; ".join(parts) if parts else "None found in the folder."


def _money(v) -> str:
    try:
        return f"${float(v):,.0f}"
    except (TypeError, ValueError):
        return "unknown"


def _plan_path(root: Path, rel: str, key: str, ident: str, taken: dict) -> str:
    """Return a page path for key; on a slug clash with a different key append the first 6 characters of ident."""
    def holder(r):
        if r in taken:
            return taken[r]
        f = Path(root) / r
        if f.exists():
            return parse_page(f.read_text(encoding="utf-8", errors="replace")).fm.get("key", "?")
        return None
    h = holder(rel)
    if h is None or h == key:
        return rel
    alt = rel[:-3] + "-" + slugify(ident)[:6] + ".md"
    return alt


def seed(root: Path, opps: list, cmap: dict, customers_dir: Path, now: datetime, dry_run: bool = False) -> SeedReport:
    root, customers_dir = Path(root), Path(customers_dir)
    cdir = customers_dir.name
    cfg = {}
    try:
        cfg = load_config()
    except Exception:
        pass
    org = cfg.get("d365_org")
    if not org:
        raise ValueError("d365_org is not set in the config; seeding from a D365 export needs it")
    role_field = cfg.get("role_field") or "owner_role"
    kinds = cfg.get("document_kinds") or {}
    rep = SeedReport()
    keys = existing_keys(root)
    taken: dict = {}
    export_date = now.strftime("%Y-%m-%d")
    account_to_folder = {a: f for f, c in cmap["customers"].items() for a in c.get("account_ids", [])}

    def put(rel: str, page: Page):
        if not dry_run:
            dest = root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(render_page(page), encoding="utf-8")
        rep.created.append(rel)

    for opp in opps:
        if opp["account_id"] not in account_to_folder:
            rep.unmatched_opps.append(f"{opp['name']} ({opp['account_name']})")

    for folder, c in cmap["customers"].items():
        fseg = safe_segment(folder)
        cust_rel = page_path("customer", folder)
        cust_keys = [f"account:{a}" for a in c.get("account_ids", [])] + [f"customer:{folder}"]
        cust_exists = any(k in keys for k in cust_keys) or (root / cust_rel).exists()
        sub_of_opp = {oid: sub for sub, oid in c.get("projects", {}).items() if oid}
        planned = []   # (key, rel, title, state, page)
        my_opps = [o for o in opps if account_to_folder.get(o["account_id"]) == folder]

        for o in my_opps:
            key = f"opp:{o['opportunity_id']}"
            if key in keys:
                rep.skipped_existing += 1
                continue
            rel = _plan_path(root, page_path("engagement", o["name"], customer=folder), key, o["opportunity_id"], taken)
            taken[rel] = key
            sub = sub_of_opp.get(o["opportunity_id"], "")
            if sub:
                fpath = customers_dir / folder / sub
            elif not c.get("projects") and (customers_dir / folder).is_dir():
                fpath = customers_dir / folder
            else:
                fpath = None
            dl = find_deliverables(fpath, kinds) if fpath else {}
            url = f"{org}/main.aspx?pagetype=entityrecord&etn=opportunity&id={o['opportunity_id']}"
            fm = {"type": "engagement", "status": "unverified", "customer": folder, "key": key,
                  "opportunity_id": o["opportunity_id"], "account_id": o["account_id"], "d365_url": url,
                  "state": o["state"], "stage": o.get("stage", ""), "close_date": o.get("close_date", ""),
                  "estimated_value": str(o.get("estimated_value", "")), role_field: o.get(role_field, ""),
                  "folder": sub or ("." if fpath and not sub else ""), "patterns": [], "offers": [], "hours": "",
                  "aliases": [o["name"]]}
            truth = "\n".join([
                f"- D365: [{o['name']}]({url}), stage {o.get('stage', 'unknown')}, {o['state']}, "
                f"estimated value {_money(o.get('estimated_value'))}, close date {o.get('close_date', 'unknown')}",
                f"- Folder: {(cdir + '/' + folder + ('/' + sub if sub else '')) if fpath else 'not set'}",
                f"- Deliverables: {_deliverable_lines(dl)}"])
            tl = timeline_entry(now, "seeded from the D365 opportunity export",
                                f"d365 opportunity {o['opportunity_id']}, export {export_date}")
            planned.append((key, rel, o["name"], o["state"], Page(fm=fm, title=o["name"], truth=truth, timeline=[tl])))

        for sub, oid in c.get("projects", {}).items():
            if oid is not None:
                continue
            key = f"folder:{folder}/{sub}"
            if key in keys:
                rep.skipped_existing += 1
                continue
            title = f"{folder} {sub}"
            rel = _plan_path(root, page_path("engagement", title, customer=folder), key, slugify(sub), taken)
            taken[rel] = key
            dl = find_deliverables(customers_dir / folder / sub, kinds)
            fm = {"type": "engagement", "status": "unverified", "customer": folder, "key": key, "state": "",
                  "folder": sub, "patterns": [], "offers": [], "hours": "", "aliases": [title]}
            truth = "\n".join(["- D365: no opportunity matched yet.", f"- Folder: {cdir}/{folder}/{sub}",
                               f"- Deliverables: {_deliverable_lines(dl)}"])
            tl = timeline_entry(now, "seeded from the customer folder", f"{cdir}/{folder}/{sub}")
            planned.append((key, rel, title, "", Page(fm=fm, title=title, truth=truth, timeline=[tl])))

        if cust_exists:
            rep.skipped_existing += 1
        else:
            names = "; ".join(c.get("account_names", [])) or "none mapped yet"
            lines = [f"- D365 accounts: {names}", "- Engagements:"]
            for _, rel, title, state, _ in planned:
                lines.append(f"  - [{title}](engagements/{Path(rel).name})" + (f" ({state})" if state else ""))
            if not planned:
                lines.append("  - None yet.")
            fm = {"type": "customer", "status": "unverified", "customer": folder,
                  "account_ids": list(c.get("account_ids", [])), "domains": list(c.get("domains", [])),
                  "aliases": list(c.get("aliases", [])), "folder": f"{cdir}/{folder}"}
            tl = timeline_entry(now, "seeded from the D365 opportunity export and the customer folder",
                                f"d365 export {export_date}, {cdir}/{folder}")
            put(cust_rel, Page(fm=fm, title=folder, truth="\n".join(lines), timeline=[tl]))

        for key, rel, title, state, page in planned:
            put(rel, page)
            keys[key] = rel
            if cust_exists and not dry_run:
                f = write_finding(root, text=f"New engagement page seeded: {title} ({rel}).",
                                  source=f"manifold_seed {export_date}", page=cust_rel, customer=fseg,
                                  surface="seed", title=f"New engagement: {title}"[:80], now=now)
                rep.inbox.append(f.relative_to(root).as_posix())
    return rep


def _latest_export() -> Path:
    files = sorted(_work().glob("d365-opportunities-*.json"))
    if not files:
        raise SystemExit("no d365-opportunities-*.json in " + str(_work()))
    return files[-1]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--propose-map", action="store_true")
    ap.add_argument("--seed", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--opps")
    a = ap.parse_args(manifold_config.apply_cli_config(list(sys.argv[1:] if argv is None else argv)))
    cfg = load_config()
    if not cfg.get("customers_dir"):
        raise SystemExit("customers_dir is not set in the config; seeding needs the customer folders")
    opps = load_opportunities(Path(a.opps) if a.opps else _latest_export())
    custs = Path(cfg["customers_dir"])
    if a.propose_map:
        m = propose_map(opps, custs)
        work = _work()
        work.mkdir(parents=True, exist_ok=True)
        (work / "customer-map.proposed.json").write_text(json.dumps(m, indent=1), encoding="utf-8")
        for f, c in m["customers"].items():
            print(f"{f}: accounts {c['account_names']}; projects {c['projects']}; domains {c['domains']}")
        print("unmatched accounts:", m["unmatched_accounts"])
        print("unmatched folders:", m["unmatched_folders"])
        return 0
    if a.seed:
        map_path = cfg.get("customer_map_path")
        if not map_path:
            raise SystemExit("customer_map_path is not set in the config; --seed reads the customer map from it")
        cmap = json.loads(Path(map_path).read_text(encoding="utf-8"))
        rep = seed(Path(cfg["brain_dir"]), opps, cmap, custs, now_local(), dry_run=a.dry_run)
        print(("DRY RUN: would create" if a.dry_run else "created"), len(rep.created), "pages")
        for r in rep.created:
            print("  ", r)
        print("skipped existing:", rep.skipped_existing)
        print("unmatched opportunities:", rep.unmatched_opps)
        print("inbox announcements:", rep.inbox)
        return 0
    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
