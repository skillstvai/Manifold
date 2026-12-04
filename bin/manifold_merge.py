"""Manifold nightly merge: fold inbox findings into pages, archive them, list what is held.

Mechanical and ungated: no AI calls, and never holds a finding for its topic.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path

from manifold_inbox import Finding, _decode, _one_line, _unquote, normalize_page_id, read_finding
from manifold_pages import Page, add_timeline, parse_page, redact_text, render_page, revision, safe_segment, timeline_entry, tz, tz_suffix

MERGEABLE_ROOTS = ("customers/", "people/", "patterns/", "notes/", "documents/")
GENERAL = "_general"


@dataclass
class Held:
    name: str
    reason: str


def known_customers(root: Path, map_path: Path | None) -> set[str]:
    """Casefolded names of customer folders in Manifold plus the keys of customer-map.json."""
    return {n.casefold() for n in _customer_names(root, map_path)}


def _customer_names(root: Path, map_path: Path | None) -> list[str]:
    names: list[str] = []
    cdir = Path(root) / "customers"
    if cdir.is_dir():
        names += sorted(p.name for p in cdir.iterdir() if p.is_dir())
    if map_path and Path(map_path).is_file():
        try:
            names += list(json.loads(Path(map_path).read_text(encoding="utf-8")).get("customers", {}))
        except (OSError, ValueError):
            pass
    return names


def canonical_customer(root: Path, map_path: Path | None, name: str) -> str:
    """The spelling Manifold already uses for a customer (folder first, then the map)."""
    for n in _customer_names(root, map_path):
        if n.casefold() == name.casefold():
            return n
    return name


def _raw_frontmatter(path: Path) -> dict | None:
    raw = _decode(Path(path).read_bytes()).replace("\r\n", "\n").lstrip("﻿")
    if not raw.startswith("---"):
        return None
    end = raw.find("\n---", 3)
    if end == -1:
        return None
    fm: dict = {}
    for line in raw[3:end].split("\n"):
        if ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip().lower()] = _unquote(v)
    return fm


def _path_customer(page_id: str) -> str | None:
    parts = page_id.split("/")
    if len(parts) >= 3 and parts[0] in ("customers", "notes"):
        return parts[1]
    return None


def curated_home(page_id: str, types: dict | None) -> str | None:
    """The curated declared type whose folder holds this page id, or None. A general type's pages are
    <folder>/<name>.md; a customer-scoped type's are customers/<customer>/<folder>/<name>.md."""
    parts = page_id.split("/")
    for name, t in (types or {}).items():
        if t.get("kind") != "curated":
            continue
        if t.get("scope") == "customer":
            if len(parts) == 4 and parts[0] == "customers" and parts[2].casefold() == t["folder"].casefold():
                return name
        elif len(parts) == 2 and parts[0].casefold() == t["folder"].casefold():
            return name
    return None


def _as_stored(root: Path, map_path: Path | None, page: str, folder: str) -> str:
    """A page id inside a curated declared folder, spelled the way Manifold stores it: the customer as its
    folder (or the map) spells it, the folder as its declaration spells it, and the file as it is on disk when
    a file of that name is there. A finding may spell any of the three in another letter case. On a filesystem
    that tells Risks from risks (Linux, WSL), using the finding's spelling would make a second customer, a
    second folder or a second page beside the first."""
    parts = page.split("/")
    head = ["customers", canonical_customer(root, map_path, parts[1]), folder] if len(parts) == 4 else [folder]
    name = parts[-1]
    home = Path(root).joinpath(*head)
    if home.is_dir():
        same = sorted(p.name for p in home.iterdir() if p.name.casefold() == name.casefold())
        if same and name not in same:
            name = same[0]
    return "/".join(head + [name])


def _new_curated(f: Finding, name: str, page: str, type_name: str, explicit: str, known: set[str]) -> Finding | Held:
    """A finding for a page that is not there yet, inside a curated declared folder: it will create the page.
    `page` is already spelled as stored (_as_stored), so the page is made under the customer and the folder
    that are there, never beside them."""
    parts = page.split("/")
    stem = parts[-1][:-3]
    if safe_segment(stem) != stem:
        return Held(name, f"malformed: bad page name: {_one_line(parts[-1], 80)}")
    if f.based_on:
        return Held(name, f"target page does not exist: {page} (based_on names a revision, and there is no page yet)")
    home = parts[1] if parts[0] == "customers" else GENERAL
    if home != GENERAL and home.casefold() not in known:
        return Held(name, f"unknown customer: {home}")
    cust = explicit or home
    if cust.casefold() != home.casefold() and not f.cross_customer:
        return Held(name, f"customer mismatch: finding {cust}, page {home}")
    return replace(f, page=page, customer=cust, creates=type_name)


def classify(path: Path, root: Path, known: set[str], types: dict | None = None,
             map_path: Path | None = None) -> Finding | Held:
    path, root = Path(path), Path(root)
    name = path.name
    try:
        fm = _raw_frontmatter(path)
        if fm is None:
            return Held(name, "malformed: no frontmatter")
        if not fm.get("page"):
            return Held(name, "malformed: no page key")
        if fm.get("type", "inbox-finding") != "inbox-finding":
            return Held(name, "malformed: type is not inbox-finding")
        f = read_finding(path, root)
    except Exception:
        return Held(name, "unreadable")

    # normalize_page_id turns "new" into "new.md", so test the raw value first.
    if fm["page"].strip().casefold() in ("new", "new.md"):
        page = "new"
    else:
        page = normalize_page_id(fm["page"])
        if page in ("new", "new.md"):             # "..", "brain/", "./" and the like normalize to nothing
            return Held(name, f"malformed: bad page value: {_one_line(fm['page'], 80)}")
    if not (f.text or "").strip() and not (f.title or "").strip():
        return Held(name, "malformed: no text (half-synced or cut short?)")
    explicit = (fm.get("customer") or "").strip()
    if page == "new":
        cust = explicit or GENERAL
        if cust.casefold() != GENERAL and cust.casefold() not in known:
            return Held(name, f"unknown customer: {cust}")
        return replace(f, page=page, customer=cust)

    home = curated_home(page, types)
    if not page.startswith(MERGEABLE_ROOTS) and home is None:
        return Held(name, f"not a mergeable area: {page}")
    if home is not None:
        page = _as_stored(root, map_path, page, types[home]["folder"])
    target = root / page
    if not target.is_file():
        if home is None:
            return Held(name, f"target page does not exist: {page}")
        return _new_curated(f, name, page, home, explicit, known)
    cust = explicit or _path_customer(page) or GENERAL
    try:
        tpage = parse_page(_decode(target.read_bytes()))
    except Exception:
        return Held(name, f"target page unreadable: {page}")
    tfm = tpage.fm
    fm_cust = str(tfm.get("customer") or "").strip()
    path_cust = _path_customer(page)
    if fm_cust and path_cust and fm_cust.casefold() != path_cust.casefold():
        return Held(name, f"customer mismatch: page folder {path_cust}, page frontmatter {fm_cust}")
    tcust = fm_cust or path_cust or GENERAL
    if cust.casefold() != tcust.casefold() and not f.cross_customer:
        return Held(name, f"customer mismatch: finding {cust}, page {tcust}")
    if f.based_on:
        now_rev = revision(tpage)
        if f.based_on.strip().lower() != now_rev:
            return Held(name, f"page changed since revision {f.based_on}: its Current truth is now revision {now_rev}. "
                              f"Read the page again, then set based_on to {now_rev} or remove the line")
    return replace(f, page=page, customer=cust)


# ---------------------------------------------------------------- merge

SKIP_NAMES = {"readme.md", "_held.md"}
NOTE_STEM_MAX = 70


@dataclass
class MergeAction:
    finding: str             # the inbox file's name
    page: str                # the page id it went to
    kind: str                # "timeline", "duplicate" (the line was already on the page), "note" or "page"
    entry: str = ""          # timeline: the line that was added; duplicate: the line that was already there
    created: bool = False    # note, page: this run created the page
    revision: str = ""       # note, page: the page's revision as created
    archived_as: str = ""    # the file's name inside inbox/_archive
    undone: bool = False


@dataclass
class MergeReport:
    merged: list = field(default_factory=list)
    held: list = field(default_factory=list)
    archived: int = 0
    errors: list = field(default_factory=list)
    actions: list = field(default_factory=list)     # one MergeAction per merged finding
    new_pages: list = field(default_factory=list)   # ids of the notes this run created
    run: str = ""                                   # this run's id, the name of its snapshot folder


def _finding_time(f: Finding, name: str) -> datetime | None:
    m = re.match(r"\s*(\d{4}-\d{2}-\d{2})[ T](\d{1,2}):(\d{2})", f.created or "")
    if m:
        try:
            return datetime.strptime(f"{m.group(1)} {int(m.group(2)):02d}:{m.group(3)}", "%Y-%m-%d %H:%M").replace(tzinfo=tz())
        except ValueError:
            pass
    m = re.match(r"(\d{4}-\d{2}-\d{2})-(\d{2})(\d{2})", name)
    if m:
        try:
            return datetime.strptime(f"{m.group(1)} {m.group(2)}:{m.group(3)}", "%Y-%m-%d %H:%M").replace(tzinfo=tz())
        except ValueError:
            pass
    return None


def _source(f: Finding, name: str) -> str:
    src = _one_line(f.source) or f"inbox {name}"
    return f"external lead, {src}" if f.status == "external lead" else src


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(text.encode("utf-8"))
    os.replace(tmp, path)


def _archive(root: Path, path: Path) -> Path:
    arch = Path(root) / "inbox" / "_archive"
    arch.mkdir(parents=True, exist_ok=True)
    dest = arch / path.name
    n = 2
    while dest.exists():
        dest = arch / f"{path.stem} ({n}){path.suffix}"
        n += 1
    os.rename(path, dest)
    return dest


def _note_page(f: Finding, when: datetime, customer: str, page_type: str = "note") -> Page:
    title = _one_line(f.title) or "Note"
    return Page(fm={"type": page_type, "status": f.status if f.status == "external lead" else "unverified", "customer": customer,
                    "last_active": when.strftime("%Y-%m-%d %H:%M") + tz_suffix(), "redactions": 0},
                title=title, truth=(f.text or "").strip("\n") or title,
                timeline=[timeline_entry(when, "created", _source(f, Path(f.path).name))])


def _note_target(root: Path, folder: str, f: Finding, when: datetime, page: Page, planned: set) -> tuple[Path, bool]:
    """Return (path, already_there). Same text on the same path means a re-run; other text gets a suffix."""
    want = parse_page(render_page(page)).truth
    stem = f"{when.strftime('%Y-%m-%d')} {safe_segment(page.title)}"[:NOTE_STEM_MAX].rstrip(". ")
    n = 1
    while True:
        name = stem + (f" ({n})" if n > 1 else "") + ".md"
        p = Path(root) / "notes" / folder / name
        if p.as_posix() in planned:
            if planned[p.as_posix()] == want:     # an identical finding earlier in this run
                return p, True
            n += 1
            continue
        if not p.exists():
            return p, False
        try:
            if parse_page(_decode(p.read_bytes())).truth == want:
                return p, True
        except Exception:
            pass
        n += 1


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_undone(state_dir) -> dict:
    """{inbox file name: {"sha": ..., "on": date}} for findings taken back with manifold_undo.py."""
    try:
        data = json.loads((Path(state_dir) / "undone.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_undone(state_dir, undone: dict) -> None:
    _atomic_write(Path(state_dir) / "undone.json", json.dumps(undone, indent=1, sort_keys=True) + "\n")


def prune_snapshots(state_dir, days: int, now: datetime) -> int:
    """Remove snapshot folders more than `days` days old. Returns how many went."""
    base = Path(state_dir) / "snapshots"
    if not base.is_dir():
        return 0
    removed = 0
    for d in sorted(base.iterdir()):
        try:
            when = datetime.strptime(d.name[:15], "%Y%m%d-%H%M%S")
        except ValueError:
            continue
        if d.is_dir() and now.replace(tzinfo=None) - when > timedelta(days=max(int(days), 0)):
            shutil.rmtree(d, ignore_errors=True)
            removed += 1
    return removed


def merge_inbox(root: Path, *, map_path: Path | None = None, dry_run: bool = False, state_dir: Path | None = None,
                snapshot_days: int = 14, now: datetime | None = None, types: dict | None = None) -> MergeReport:
    """Fold the inbox into the pages. With state_dir, also keep each touched page as it was and a journal of what
    was done (<state_dir>/snapshots/<run>/), so manifold_undo.py can take a merge back. `types` is the declared
    types (manifold_declare.declared(cfg).types): findings for a curated declared folder merge, and one for a
    page that is not there yet creates it."""
    root = Path(root)
    rep = MergeReport()
    inbox = root / "inbox"
    if not inbox.is_dir():
        return rep
    now = now or datetime.now(tz())
    rep.run = now.strftime("%Y%m%d-%H%M%S")
    if state_dir and not dry_run:
        # Two runs in one second must not share a folder, or the second would replace the first's journal.
        n = 1
        while (Path(state_dir) / "snapshots" / rep.run).exists():
            n += 1
            rep.run = "%s-%d" % (now.strftime("%Y%m%d-%H%M%S"), n)
    journal = Path(state_dir) / "snapshots" / rep.run if state_dir and not dry_run else None
    files = [p for p in sorted(inbox.glob("*.md")) if p.name.lower() not in SKIP_NAMES]
    known = known_customers(root, map_path)
    undone = load_undone(state_dir) if state_dir else {}
    still_undone: dict = {}

    by_page: dict[str, list] = {}
    new_ids: dict[str, str] = {}          # a page this run will create: its id casefolded -> the id as first spelled
    notes: list = []
    for p in files:                       # classify everything before any write
        mark = undone.get(p.name)
        if isinstance(mark, dict):
            try:
                unchanged = mark.get("sha") == _sha(p)
            except OSError:
                unchanged = False
            if unchanged:
                still_undone[p.name] = mark
                rep.held.append(Held(p.name, "undone on %s: edit the file to fix it, or delete it; unchanged, it stays held"
                                     % mark.get("on", "an earlier day")))
                continue
        r = classify(p, root, known, types, map_path)
        if isinstance(r, Held):
            rep.held.append(r)
            continue
        when = _finding_time(r, p.name)
        if when is None:
            rep.held.append(Held(p.name, "malformed: no created date"))
            continue
        if r.page == "new":
            notes.append((p, r, when))
        else:                             # two findings may spell one new page's name in two letter cases
            key = new_ids.setdefault(r.page.casefold(), r.page) if r.creates else r.page
            by_page.setdefault(key, []).append((p, r, when))
    if state_dir and not dry_run and still_undone != undone:
        save_undone(state_dir, still_undone)

    done: list = []                       # (inbox path) whose content is safely on a page
    actions: dict = {}                    # inbox file name -> MergeAction
    for page_id, items in by_page.items():
        target = root / page_id
        entries = []
        made = None                       # the inbox file whose finding created this page, when one did
        try:
            if target.is_file():
                old = _decode(target.read_bytes())
                page = parse_page(old)
            else:                         # a new page in a curated declared folder, from the first finding in inbox file-name order
                old = None
                made, f0, when0 = items[0]
                if not f0.creates:        # a built-in or existing page that is gone now; the finding stays in the inbox
                    raise FileNotFoundError(page_id)
                parts = page_id.split("/")
                cust = canonical_customer(root, map_path, parts[1]) if parts[0] == "customers" else GENERAL
                page = _note_page(f0, when0, cust, f0.creates)
            for p, f, when in items[1:] if made else items:      # oldest first; add_timeline puts each on top
                text = _one_line(f.text) or _one_line(f.title)
                entry = redact_text(timeline_entry(when, text, _source(f, p.name)))
                dup = entry in page.timeline      # add_timeline adds nothing then, so undo must take nothing off
                page = add_timeline(page, entry)
                entries.append((p, entry, dup))
            new = render_page(page)
            if not dry_run and (old is None or new != old.replace("\r\n", "\n")):
                if journal and old is not None:
                    _atomic_write(journal / "pages" / page_id, old)      # the page as it was
                _atomic_write(target, new)
        except Exception as e:
            rep.errors.append(f"{page_id}: {type(e).__name__}: {e}")
            continue
        done += [p for p, _, _ in items]
        if made:
            actions[made.name] = MergeAction(finding=made.name, page=page_id, kind="page", created=True,
                                             revision=revision(parse_page(new)))
            rep.new_pages.append(page_id)
        for p, entry, dup in entries:
            actions[p.name] = MergeAction(finding=p.name, page=page_id, kind="duplicate" if dup else "timeline",
                                          entry=entry)

    planned: dict = {}                    # note path -> truth, for notes planned earlier in this run
    for p, f, when in notes:
        folder = GENERAL if f.customer.casefold() == GENERAL else safe_segment(canonical_customer(root, map_path, f.customer))
        cust = GENERAL if folder == GENERAL else canonical_customer(root, map_path, f.customer)
        page = _note_page(f, when, cust)
        try:
            target, there = _note_target(root, folder, f, when, page, planned)
            rendered = render_page(page)
            planned[target.as_posix()] = parse_page(rendered).truth
            if not there and not dry_run:
                _atomic_write(target, rendered)
        except Exception as e:
            rep.errors.append(f"{p.name}: {type(e).__name__}: {e}")
            continue
        done.append(p)
        rel = target.relative_to(root).as_posix()
        actions[p.name] = MergeAction(finding=p.name, page=rel, kind="note", created=not there,
                                      revision=revision(parse_page(rendered)))
        if not there:
            rep.new_pages.append(rel)

    for p in sorted(done):
        rep.merged.append(p.name)
        act = actions.get(p.name)
        if not dry_run:
            try:
                dest = _archive(root, p)
                rep.archived += 1
                if act:
                    act.archived_as = dest.name
            except Exception as e:
                rep.errors.append(f"archive {p.name}: {type(e).__name__}: {e}")
        if act:
            rep.actions.append(act)
    rep.merged.sort()
    if not dry_run:
        write_held_table(root, rep.held)
        if journal and rep.actions:
            _atomic_write(journal / "journal.json",
                          json.dumps({"run": rep.run, "actions": [asdict(a) for a in rep.actions]}, indent=1) + "\n")
        if state_dir:
            prune_snapshots(state_dir, snapshot_days, now)
    return rep


def _cell(s: str) -> str:
    return _one_line(s).replace("|", "\\|")


def write_held_table(root: Path, held: list) -> None:
    path = Path(root) / "inbox" / "_held.md"
    if not held:
        if path.exists():
            path.unlink()
        return
    text = ("# Held inbox findings\n\n"
            "The nightly merge could not merge these files, so they stay in inbox/ untouched. "
            "Fix the file (or the target page) and the next run merges it. This list is rewritten on every run.\n\n"
            "| File | Reason |\n| --- | --- |\n"
            + "".join(f"| {_cell(h.name)} | {_cell(h.reason)} |\n" for h in held))
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return
    _atomic_write(path, text)
