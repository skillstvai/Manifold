"""Deliverable files in the customer folders: what kind each one is, and a register of them (documents/<id>.md).

Manifold does not create deliverables. It only notes that a file exists (the Documents register, further down
in this module, and the seed tool's "Deliverables" line).
"""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from manifold_inbox import _decode
from manifold_pages import Page, page_path, parse_page, render_page, slugify, timeline_entry, tz, tz_suffix

FAMILY = {".docx": "document", ".doc": "document", ".pptx": "presentation", ".xlsx": "workbook", ".xlsm": "workbook",
          ".pdf": "pdf"}


def compile_kinds(kinds: dict | None) -> list:
    """[(kind, [compiled patterns])] in the config's order. A pattern is a regular expression, matched without case."""
    out = []
    for kind, patterns in (kinds or {}).items():
        if isinstance(patterns, str):
            patterns = [patterns]
        out.append((str(kind), [re.compile(str(p), re.I) for p in patterns]))
    return out


def kind_of(name: str, compiled: list) -> str | None:
    """The kind of a file, by its name. With kinds configured: the first kind with a matching pattern, else None.
    With none configured: the file type (document, presentation, workbook, pdf), else None.
    Office lock files and hidden files are never a deliverable."""
    if name.startswith(("~$", ".")):
        return None
    if compiled:
        for kind, patterns in compiled:
            if any(rx.search(name) for rx in patterns):
                return kind
        return None
    return FAMILY.get(Path(name).suffix.lower())


# ---------------------------------------------------------------- the Documents register

@dataclass
class DocReport:
    created: list = field(default_factory=list)     # page ids of new stubs
    updated: list = field(default_factory=list)     # page ids of stubs whose facts changed
    unchanged: int = 0
    missing: list = field(default_factory=list)     # page ids of stubs whose file is gone
    warnings: list = field(default_factory=list)


def candidate_files(customers_dir: Path, compiled: list) -> list:
    """[(customer, path relative to customers_dir, full path, kind)] for every deliverable under a customer folder.
    Hidden folders are skipped, and so are files at the top, which belong to no customer."""
    customers_dir = Path(customers_dir)
    out = []
    for dirpath, dirnames, filenames in os.walk(customers_dir):
        rel = Path(dirpath).relative_to(customers_dir)
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        if not rel.parts:
            continue
        for f in sorted(filenames):
            kind = kind_of(f, compiled)
            if kind:
                out.append((rel.parts[0], (rel / f).as_posix(), Path(dirpath) / f, kind))
    return out


def document_id(rel: str) -> str:
    """The stub's id for a file, from its path inside customers_dir: readable, and stable for that path."""
    customer, _, rest = rel.partition("/")
    return "%s-%s" % (slugify("%s %s" % (customer, Path(rest).stem), 50),
                      hashlib.sha1(rel.encode("utf-8")).hexdigest()[:6])


def _truth(fm: dict) -> str:
    return "\n".join(["- Kind: %s" % fm.get("kind", ""), "- Date: %s" % fm.get("date", ""),
                      "- Status: %s" % fm.get("doc_status", ""), "- Location: %s" % fm.get("location", "")])


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(text.encode("utf-8"))
    os.replace(tmp, path)


def _mark_missing(root: Path, seen: set, stamp: str, rep: DocReport) -> None:
    d = Path(root) / "documents"
    if not d.is_dir():
        return
    live, gone = 0, []
    for p in sorted(d.glob("*.md")):
        try:
            page = parse_page(_decode(p.read_bytes()))
        except Exception:
            continue
        # Only the register's own "found" (or no status yet) becomes missing; a value the owner wrote is theirs.
        if page.fm.get("generated") != "true" or str(page.fm.get("doc_status") or "").strip() not in ("found", ""):
            continue
        live += 1
        if p.relative_to(root).as_posix() not in seen:
            gone.append((p, page))
    if live >= 5 and len(gone) * 2 > live:
        rep.warnings.append("refused to mark %d of %d documents missing in one run; check that the customer folders "
                            "are synced" % (len(gone), live))
        return
    for p, page in gone:
        page.fm["doc_status"] = "missing"
        page.fm["last_active"] = stamp
        page.truth = _truth(page.fm)
        _write(p, render_page(page))
        rep.missing.append(p.relative_to(root).as_posix())


def register_documents(root: Path, customers_dir: Path, kinds: dict | None, now: datetime) -> DocReport:
    """Write or refresh one metadata-only stub under documents/ for each deliverable file in the customer folders.
    No file is opened: only its name, folder and modified date are read. A stub's timeline is never touched."""
    root, customers_dir = Path(root), Path(customers_dir)
    rep = DocReport()
    if not customers_dir.is_dir() or not any(p.is_dir() and not p.name.startswith(".") for p in customers_dir.iterdir()):
        rep.warnings.append("customers_dir is missing or holds no customer folder (not synced yet?); nothing was "
                            "registered or marked missing")
        return rep
    stamp = now.strftime("%Y-%m-%d %H:%M") + tz_suffix()
    seen = set()
    for customer, rel, path, kind in candidate_files(customers_dir, compile_kinds(kinds)):
        page_rel = page_path("document", document_id(rel))
        seen.add(page_rel)
        facts = {"kind": kind, "date": datetime.fromtimestamp(path.stat().st_mtime, tz()).strftime("%Y-%m-%d"),
                 "location": "%s/%s" % (customers_dir.name, rel)}
        target = root / page_rel
        if target.exists():
            page = parse_page(_decode(target.read_bytes()))
            fm = dict(page.fm)
            fm.update(facts)
            if str(fm.get("doc_status") or "").strip() in ("missing", ""):     # never over a value the owner wrote
                fm["doc_status"] = "found"
            if fm == page.fm and page.truth == _truth(fm):
                rep.unchanged += 1
                continue
            fm["last_active"] = stamp
            page.fm, page.truth = fm, _truth(fm)
            _write(target, render_page(page))
            rep.updated.append(page_rel)
        else:
            fm = {"type": "document", "status": "unverified", "customer": customer, **facts, "doc_status": "found",
                  "generated": "true", "last_active": stamp}
            page = Page(fm=fm, title=path.stem, truth=_truth(fm),
                        timeline=[timeline_entry(now, "registered", "nightly, %s" % facts["location"])])
            _write(target, render_page(page))
            rep.created.append(page_rel)
    _mark_missing(root, seen, stamp, rep)
    return rep
