"""A .docx copy of each page, for Work IQ.

Work IQ reads Word files by meaning and Markdown files by keyword only, so the nightly job writes each page
again as a .docx into mirror_dir. The Markdown page stays the source of truth; a mirror file is never read back.

The mirror file for the page customers/Contoso Ltd/customer.md is "customers ~ Contoso Ltd ~ customer.md.docx":
the page id with " ~ " for each "/", so the file name alone says which page it is. The id is also the document's
identifier property and the first line of its body.

Skipped: inbox/, _archive/, _import/, ops/ and the private folder. Only pages whose content changed are written
again (a list of what was written is kept in <state_dir>/mirror.json). A mirror file is removed when its page is
gone, but only a file this module wrote, and never more than half of them in one run.
A new mirror file can take up to a day to be indexed on a shared SharePoint site; an edited one is picked up sooner.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

from manifold_inbox import _decode
from manifold_pages import Page, parse_page
from manifold_trust import level_of

SEP = " ~ "
SKIP_DIRS = ("inbox", "_archive", "_import", "ops")
MANIFEST = "mirror.json"
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


@dataclass
class MirrorReport:
    written: list = field(default_factory=list)     # page ids whose mirror file was written
    unchanged: int = 0
    removed: list = field(default_factory=list)     # page ids whose mirror file was removed
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def mirror_name(page_id: str) -> str:
    return page_id.replace("/", SEP) + ".docx"


def page_id_from_mirror_name(name: str) -> str:
    """The page id a mirror file's name carries. Takes a bare name, a path or a link (with %20 and the like)."""
    s = unquote(str(name or "").strip()).split("?", 1)[0].replace("\\", "/").rsplit("/", 1)[-1]
    if s.lower().endswith(".docx"):
        s = s[:-5]
    return s.replace(SEP, "/")


def mirrorable(root: Path, p: Path, private: Path | None = None) -> bool:
    if p.suffix != ".md" or p.name.startswith(("_", "README", ".")) or ".tmp" in p.name:
        return False
    if any(part in SKIP_DIRS for part in p.relative_to(root).parts[:-1]):
        return False
    if private is not None:
        try:
            p.resolve().relative_to(Path(private).resolve())
            return False
        except ValueError:
            pass
    return True


def _clean(s: str) -> str:
    return _CONTROL.sub("", str(s))


def write_docx(dest: Path, page_id: str, page: Page) -> None:
    """Write one page as a .docx. python-docx is imported here, so nothing else in Manifold needs it."""
    import docx
    d = docx.Document()
    title = _clean(page.title or page_id)
    customer = _clean(page.fm.get("customer") or "_general")
    props = d.core_properties
    props.title = title[:250]
    props.identifier = _clean(page_id)[:250]
    props.subject = _clean(page.fm.get("type") or "page")[:250]
    props.keywords = ("manifold; %s" % customer)[:250]
    props.category = "Manifold page mirror"
    props.comments = ("The Markdown page is the source of truth; do not edit this copy. Mirror of the Manifold page %s"
                      % _clean(page_id))[:250]            # python-docx refuses a property longer than 255 characters
    d.add_heading(title, level=1)
    d.add_paragraph("Manifold page id: %s" % _clean(page_id))
    d.add_paragraph("type: %s | level: %s | customer: %s | last active: %s" % (
        _clean(page.fm.get("type") or "page"), level_of(page.fm.get("status")), customer,
        _clean(page.fm.get("last_active") or "unknown")))
    for line in page.preamble.split("\n"):
        if line.strip():
            d.add_paragraph(_clean(line.strip()))
    d.add_heading("Current truth", level=2)
    for line in page.truth.split("\n"):
        if line.strip():
            d.add_paragraph(_clean(line.rstrip()))
    d.add_heading("Timeline", level=2)
    for entry in page.timeline:
        d.add_paragraph(_clean(" ".join(str(entry).split())))
    for line in page.rest.split("\n"):
        if line.strip():
            d.add_paragraph(_clean(line.rstrip()))
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    d.save(str(tmp))
    os.replace(tmp, dest)


def _load_manifest(state_dir: Path) -> dict:
    try:
        data = json.loads((Path(state_dir) / MANIFEST).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_manifest(state_dir: Path, manifest: dict) -> None:
    path = Path(state_dir) / MANIFEST
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def sync_mirror(root: Path, mirror_dir: Path, state_dir: Path, private: Path | None = None) -> MirrorReport:
    root, mirror_dir = Path(root), Path(mirror_dir)
    rep = MirrorReport()
    old = _load_manifest(state_dir)
    new: dict = {}
    for p in sorted(root.rglob("*.md")):
        if not mirrorable(root, p, private):
            continue
        rel = p.relative_to(root).as_posix()
        try:
            raw = p.read_bytes()
        except OSError as e:
            rep.errors.append("%s: %s: %s" % (rel, type(e).__name__, e))
            if rel in old:
                new[rel] = old[rel]              # still a page; try again next run
            continue
        digest = hashlib.sha256(raw).hexdigest()
        dest = mirror_dir / mirror_name(rel)
        if old.get(rel) == digest and dest.exists():
            new[rel] = digest
            rep.unchanged += 1
            continue
        try:
            write_docx(dest, rel, parse_page(_decode(raw)))
            new[rel] = digest
            rep.written.append(rel)
        except ImportError:
            raise                                 # python-docx is missing: the whole stage is off, not one page
        except Exception as e:
            rep.errors.append("%s: %s: %s" % (rel, type(e).__name__, e))
            if rel in old:
                new[rel] = ""                     # known page, stale mirror: written again next run
    gone = [rel for rel in old if rel not in new]
    if len(old) >= 5 and len(gone) * 2 > len(old):
        rep.warnings.append("refused to remove %d of %d mirror files in one run; check that the library is synced"
                            % (len(gone), len(old)))
        for rel in gone:
            new[rel] = old[rel]
    else:
        for rel in gone:
            try:
                (mirror_dir / mirror_name(rel)).unlink(missing_ok=True)
                rep.removed.append(rel)
            except OSError as e:
                rep.errors.append("%s: %s: %s" % (rel, type(e).__name__, e))
                new[rel] = old[rel]
    _save_manifest(state_dir, new)
    return rep
