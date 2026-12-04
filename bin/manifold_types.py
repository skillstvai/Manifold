"""The types stage: rewrite each generated type's pages from its source. Read only on every source.

A generated page holds, in order: front matter; the title; the boilerplate; a "Fields" section; a "Review
status" section when the type sets review_fields; a "Linked from" section; and one timeline entry naming the
source and its date. Each type runs on its own: a type whose source cannot be read is skipped, and no page of
any type is touched because of it. A type writes only inside its own folder, and only pages it generated.

  python bin/manifold_types.py --config <config>
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import manifold_config
import manifold_declare
import manifold_sources
from manifold_inbox import _decode
from manifold_pages import Page, load_config, page_path, parse_page, render_page, slugify, timeline_entry
from manifold_texts import DEFAULT_TEXTS

NONE_YET = "None recorded yet."
NOT_IN_SNAPSHOT = "> Not in the latest snapshot (last seen %s)."
SKIP_DIRS = ("_import", "_archive", "inbox", "ops")


@dataclass
class TypeReport:
    name: str
    written: list = field(default_factory=list)     # page ids written this run
    unchanged: int = 0
    retired: list = field(default_factory=list)     # page ids retired because their row is gone
    warnings: list = field(default_factory=list)
    skipped: str = ""                               # why the type did not run; empty when it ran


def _ids(value: str) -> list:
    return [x.strip() for x in value.replace("\n", ";").split(";") if x.strip()]


def _title(t: dict, row: dict) -> str:
    rid = row[t["id"]]
    if t.get("title_from_id"):
        return rid.replace("-", " ").capitalize()
    return row.get(t.get("title") or "", "") or rid


def _aliases(t: dict, row: dict) -> list:
    out = [_title(t, row)] if t.get("title_from_id") else []
    for a in (row.get(f, "") for f in t.get("aliases") or []):
        if a and a not in out:
            out.append(a)
    return out


def customer_lookup(root: Path, map_path) -> dict:
    """{casefolded name: the customer folder it means}: the folders under customers/, then every name the
    customer map gives each customer."""
    out: dict = {}
    cdir = Path(root) / "customers"
    if cdir.is_dir():
        for p in sorted(cdir.iterdir()):
            if p.is_dir():
                out.setdefault(p.name.casefold(), p.name)
    if map_path and Path(map_path).is_file():
        try:
            customers = json.loads(Path(map_path).read_text(encoding="utf-8-sig")).get("customers") or {}
        except (OSError, ValueError, AttributeError):
            customers = {}
        for name, c in customers.items():
            folder = out.setdefault(str(name).casefold(), str(name))
            for key in ("account_names", "aliases", "account_ids"):
                for other in (c or {}).get(key) or []:
                    out.setdefault(str(other).casefold(), folder)
    return out


def named_index(root: Path, types: dict) -> dict:
    """{type name: {row id: [backlink lines]}} from the curated pages whose front matter names a generated page.
    A type is named by the front-matter keys in its named_by; without one, by its own name and its folder's."""
    wanted: dict = {}
    for name, t in types.items():
        if t["kind"] == "generated":
            for key in t.get("named_by") or [name, t["folder"]]:
                wanted.setdefault(key, []).append(name)
    out: dict = {}
    root = Path(root)
    if not wanted or not root.is_dir():
        return out
    for p in sorted(root.rglob("*.md")):
        rel = p.relative_to(root)
        if p.name.startswith(("_", "README", ".")) or ".tmp" in p.name or any(x in SKIP_DIRS for x in rel.parts):
            continue
        try:
            page = parse_page(_decode(p.read_bytes()))
        except OSError:
            continue
        if page.fm.get("generated") == "true":
            continue
        for key, names in wanted.items():
            ids = page.fm.get(key) or []
            for rid in ([ids] if isinstance(ids, str) else ids):
                hours = page.fm.get("hours", "")
                line = "- [%s](../%s) (%s%s)" % (page.title, rel.as_posix(), page.fm.get("customer", "_general"),
                                                 ", %s hours" % hours if hours else "")
                for name in names:
                    out.setdefault(name, {}).setdefault(slugify(rid), []).append(line)
    return out


class _Run:
    """What one run of the stage knows: the declarations, the rows read, and who links to whom."""

    def __init__(self, root: Path, cfg: dict, decl, now: datetime, map_path):
        self.root, self.cfg, self.decl = Path(root), cfg, decl
        self.tz = manifold_config.tz(cfg)
        self.tz_suffix = manifold_config.tz_suffix(cfg)
        self.sources = manifold_sources.Sources(decl.sources, self.tz, now.astimezone(self.tz).date())
        self.customers = customer_lookup(self.root, map_path)
        self.data: dict = {}            # type name -> SourceData
        self.rows: dict = {}            # type name -> the rows that have an id
        self.linked: dict = {}          # type name -> {row id: [backlink lines from generated pages]}
        self.named = named_index(self.root, decl.types)

    def rel(self, name: str, rid: str) -> str:
        return page_path(name, rid, types=self.decl.types)

    def load(self, name: str, t: dict, rep: TypeReport) -> None:
        data = self.sources.read(t["source"], t.get("sheet"))
        rows = [r for r in data.rows if r.get(t["id"])]
        if len(rows) < len(data.rows):
            rep.warnings.append("%d row(s) with no %s were skipped" % (len(data.rows) - len(rows), t["id"]))
        rep.warnings += data.warnings
        self.data[name], self.rows[name] = data, rows

    def index_links(self) -> None:
        for name, rows in self.rows.items():
            t = self.decl.types[name]
            for row in rows:
                rid = row[t["id"]]
                line = "- [%s](../%s) (%s)" % (_title(t, row), self.rel(name, rid), name)
                for fname, target in (t.get("links") or {}).items():
                    for other in _ids(row.get(fname, "")):
                        if (target, slugify(other)) != (name, slugify(rid)):
                            self.linked.setdefault(target, {}).setdefault(slugify(other), []).append(line)

    def _kept(self, name: str, rel: str, failed: set) -> list:
        """The "Linked from" lines a page already holds from types that could not be read this run."""
        late = [n for n in failed if name in (self.decl.types[n].get("links") or {}).values()]
        dest = self.root / rel
        if not late or not dest.is_file():
            return []
        listed = _decode(dest.read_bytes()).replace("\r\n", "\n").partition("### Linked from\n")[2].split("\n\n")[0]
        return [ln for ln in listed.split("\n") if ln.startswith("- [") and ln.endswith(tuple(" (%s)" % n for n in late))]

    def _value(self, t: dict, fname: str, value: str) -> str:
        target = (t.get("links") or {}).get(fname)
        if target:
            return ", ".join("[%s](../%s)" % (i, self.rel(target, i)) for i in _ids(value))
        if "\n" in value:
            return "\n" + "\n".join("- %s" % ln.strip() for ln in value.split("\n") if ln.strip())
        return value

    def _embedded(self, t: dict, fname: str, value: str, rep: TypeReport) -> list:
        e = t["embed"][fname]
        where = e.get("sheet") or e.get("source") or t["source"]
        try:
            found = {r.get(e["id"], ""): r for r in self.sources.read(e.get("source") or t["source"], e.get("sheet")).rows}
        except Exception as err:
            found = {}
            note = "embed %s: %s: %s" % (e.get("label") or fname, type(err).__name__, err)
            if note not in rep.warnings:
                rep.warnings.append(note)
        return ["- %s" % (found[i].get(e["show"]) or i) if i in found else "- %s (row not found in %s)" % (i, where)
                for i in _ids(value)]

    def _boilerplate(self, t: dict) -> str:
        text = t.get("boilerplate") or "generated_boilerplate"
        if text in DEFAULT_TEXTS:
            return manifold_config.text(self.cfg, text)
        return (text.replace("{owner_name}", str(self.cfg["owner_name"]))
                    .replace("{org_name}", str(self.cfg.get("org_name") or manifold_config.DEFAULTS["org_name"])))

    def _customer(self, t: dict, row: dict, rep: TypeReport) -> str:
        value = row.get(t.get("customer_field") or "", "")
        if not value:
            return "_general"
        hit = self.customers.get(value.casefold())
        if hit is None:
            note = "%s %r matches no customer; its pages are filed under _general" % (t["customer_field"], value)
            if note not in rep.warnings:
                rep.warnings.append(note)
        return hit or "_general"

    def render(self, name: str, row: dict, rep: TypeReport, failed: set) -> tuple:
        """(page id, page text) for one row."""
        t, data = self.decl.types[name], self.data[name]
        rid, when = row[t["id"]], data.as_of
        rel = self.rel(name, rid)
        review = list(t.get("review_fields") or [])
        hidden = set(review) | ({t["title"]} if t.get("title") and not t.get("title_from_id") else set())
        lines = []
        for fname in t.get("fields") or data.fields:
            value = row.get(fname, "")
            if fname in hidden or not value:
                continue
            if fname in (t.get("embed") or {}):
                lines.append("**%s:**\n%s" % (t["embed"][fname].get("label") or fname,
                                              "\n".join(self._embedded(t, fname, value, rep))))
            else:
                lines.append("**%s:** %s" % (fname, self._value(t, fname, value)))
        when_is = t.get("verified_when")
        verified = bool(when_is) and row.get(when_is["field"], "").strip().lower() == str(when_is["value"]).strip().lower()
        fm = {"type": name, "status": "verified" if verified else "unverified",
              "customer": self._customer(t, row, rep), "generated": "true", t["id"]: rid}
        for key, fname in (t.get("front_matter") or {}).items():
            fm[key] = row.get(fname, "")
        fm["aliases"] = _aliases(t, row) or ""
        if data.snapshot:
            fm["source_as_of"] = when.isoformat()
        fm["updated"] = when.isoformat()
        fm["last_active"] = "%s 00:00%s" % (when.isoformat(), self.tz_suffix)
        fm = {k: v for k, v in fm.items() if v != ""}
        back = self.named.get(name, {}).get(slugify(rid), []) + sorted(
            set(self.linked.get(name, {}).get(slugify(rid), [])) | set(self._kept(name, rel, failed)))
        parts = [self._boilerplate(t), "### Fields\n" + "\n\n".join(lines)]
        if review:
            parts.append("### Review status\n" + "\n\n".join(
                "**%s:** %s" % (f, self._value(t, f, row[f])) for f in review if row.get(f)))
        parts.append("### Linked from\n" + "\n".join(list(dict.fromkeys(back)) or [NONE_YET]))
        entry = timeline_entry(datetime(when.year, when.month, when.day, tzinfo=self.tz),
                               "generated from %s row %s" % (t["source"], rid),
                               "%s, %s %s" % (data.name, data.dated, when.isoformat()))
        return rel, render_page(Page(fm=fm, title=_title(t, row), truth="\n\n".join(parts), timeline=[entry]))


def _put(dest: Path, text: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    tmp.write_bytes(text.encode("utf-8"))
    os.replace(tmp, dest)


def _write_if_changed(root: Path, rel: str, text: str, rep: TypeReport) -> None:
    dest = Path(root) / rel
    if dest.exists():
        old = _decode(dest.read_bytes()).replace("\r\n", "\n")
        if old == text:
            rep.unchanged += 1
            return
        if parse_page(old).fm.get("generated") != "true":
            rep.warnings.append("%s was not generated by Manifold and was left alone" % rel)
            return
    _put(dest, text)
    rep.written.append(rel)


def _absent(root: Path, t: dict, kept: set, data, rep: TypeReport) -> None:
    """The pages whose row is gone: retired when the type tombstones, marked as not in the snapshot when not."""
    folder = Path(root) / t["folder"]
    if not folder.is_dir():
        return
    live, gone = 0, []
    for p in sorted(folder.glob("*.md")):
        page = parse_page(_decode(p.read_bytes()))
        if page.fm.get("generated") != "true" or page.fm.get("tombstoned") == "true":
            continue
        live += 1
        if p.relative_to(root).as_posix() not in kept:
            gone.append((p, page))
    if not t["tombstone"]:
        for p, page in gone:
            if page.truth.startswith(NOT_IN_SNAPSHOT.split("(")[0]):
                rep.unchanged += 1
                continue
            last = page.fm.get("source_as_of") or page.fm.get("updated") or "unknown"
            page.truth = NOT_IN_SNAPSHOT % last + "\n\n" + page.truth
            _put(p, render_page(page))
            rep.written.append(p.relative_to(root).as_posix())
        return
    if live >= 5 and len(gone) * 5 > live:
        rep.warnings.append("refused to retire %d of %d pages in one run; check %s" % (len(gone), live, data.name))
        return
    for p, page in gone:
        page.fm["tombstoned"] = "true"
        page.fm["status"] = "retired"
        page.truth = "This page is no longer in %s (checked %s). Treat it as retired." % (data.name, data.as_of.isoformat())
        _put(p, render_page(page))
        rep.retired.append(p.relative_to(root).as_posix())


def run_types(root: Path, cfg: dict, decl=None, now: datetime | None = None, map_path=None) -> list:
    """Run every generated type whose source is declared. Returns one TypeReport per type, in declared order."""
    root = Path(root)
    decl = decl or manifold_declare.declared(cfg)
    now = now or datetime.now(manifold_config.tz(cfg))
    if map_path is None and cfg.get("customer_map_path"):
        map_path = Path(cfg["customer_map_path"])
    run = _Run(root, cfg, decl, now, map_path)
    reports = {name: TypeReport(name) for name, _ in decl.generated()}
    try:
        for name, t in decl.generated():
            try:
                run.load(name, t, reports[name])
            except Exception as e:
                reports[name].skipped = "%s: %s" % (type(e).__name__, e)
        run.index_links()
        # A type with no rows to give cannot say what it links to, so the lines it gave before are kept.
        failed = {n for n, r in reports.items() if r.skipped or not run.rows[n]}
        for name, t in decl.generated():
            rep = reports[name]
            if rep.skipped:
                continue
            if not run.rows[name]:
                rep.warnings.append("no rows were read from %s; its pages were left as they are" % run.data[name].name)
                continue
            try:
                pages: dict = {}
                for row in run.rows[name]:
                    rel, text = run.render(name, row, rep, failed)
                    if rel in pages:
                        rep.warnings.append("%s: more than one row gives this page; the first one was kept" % rel)
                    else:
                        pages[rel] = text
                for rel, text in pages.items():
                    _write_if_changed(root, rel, text, rep)
                _absent(root, t, set(pages), run.data[name], rep)
            except Exception as e:
                rep.skipped = "%s: %s" % (type(e).__name__, e)
    finally:
        run.sources.close()
    return list(reports.values())


def stage(root: Path, cfg: dict, log, now: datetime | None = None, nightly: bool = True) -> list:
    """Run the stage and log it: one line per type, then one per warning. Never raises for one type's sake."""
    decl = manifold_declare.declared(cfg)
    if nightly:
        for note in decl.notices:
            log("types: %s" % note)
        for problem in decl.problems:
            log("types: %s; skipped" % problem)
    if not decl.generated():
        if nightly:
            log("types: off (no generated type has a source)")
        return []
    reports = run_types(root, cfg, decl, now)
    for r in reports:
        if r.skipped:
            log("types: %s: skipped (%s); its pages were left as they are" % (r.name, r.skipped))
        else:
            log("types: %s: written %d, unchanged %d, retired %d, warnings %d"
                % (r.name, len(r.written), r.unchanged, len(r.retired), len(r.warnings)))
        for w in r.warnings:
            log("  types: %s: %s" % (r.name, w))
    return reports


def main() -> int:
    manifold_config.apply_cli_config(sys.argv[1:])
    cfg = load_config()
    stage(Path(cfg["brain_dir"]), cfg, print)
    return 0


if __name__ == "__main__":
    sys.exit(main())
