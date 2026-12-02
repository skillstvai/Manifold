#!/usr/bin/env python3
"""manifold-nightly: fold inbox findings into Manifold, then regenerate the catalog and reindex.

Stages, in order: preflight, merge, catalog, documents, reindex, index-count guard, mirror, morning note.
Takes Brain Sync's lock (<state_dir>/state.lock) so the two jobs never write at once.
No AI calls, no spend. Exit codes: 0 ran (or another run held the lock), 2 preflight refused, 3 index shrank.
"""
from __future__ import annotations

import argparse
import importlib.util
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

BIN = Path(__file__).resolve().parent
sys.path.insert(0, str(BIN))

from manifold_pages import load_config  # noqa: E402
import manifold_config  # noqa: E402
import manifold_lock  # noqa: E402

STATE = None      # the state folder; set by _bind() from the config
TZ = None
LOG = None


def _bind(cfg) -> None:
    global STATE, TZ, LOG
    STATE = manifold_config.state_dir(cfg)
    TZ = manifold_config.tz(cfg)
    LOG = STATE / "logs" / "nightly.log"


def log(msg: str) -> None:
    line = "%s %s" % (datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line)
    if LOG is None:
        return
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass


def _indexable_page(root: Path, p: Path) -> bool:
    if p.name.startswith(("_", "README", ".")) or ".tmp" in p.name:
        return False
    parts = p.relative_to(root).parts
    return not any(x in ("_import", "_archive", "inbox") for x in parts)


def preflight(root: Path) -> None:
    """Refuse to run when brain_dir is missing or holds no page (OneDrive not synced)."""
    root = Path(root)
    if not root.is_dir():
        log("ERROR preflight: brain_dir does not exist: %s (is the OneDrive shortcut synced?). Nothing was written." % root)
        raise SystemExit(2)
    if not any(_indexable_page(root, p) for p in root.rglob("*.md")):
        log("ERROR preflight: brain_dir has no pages: %s (not synced yet?). Nothing was written." % root)
        raise SystemExit(2)


def index_count(db_path: Path) -> int:
    """Shared index rows, leaving out private/ and inbox/ (inbox rows leave the index when findings are archived)."""
    db_path = Path(db_path)
    if not db_path.exists():
        return 0
    c = sqlite3.connect(str(db_path), timeout=30)
    try:
        return c.execute("SELECT count(*) FROM docs WHERE path NOT LIKE 'private/%' AND path NOT LIKE 'inbox/%'").fetchone()[0]
    except sqlite3.OperationalError:
        return 0
    finally:
        c.close()


def _load_mcp():
    spec = importlib.util.spec_from_file_location("brain_mcp_nightly", str(BIN / "brain-mcp.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="list what would merge and what is held; write nothing")
    ap.add_argument("--lock-wait-seconds", type=float, default=600)
    a = ap.parse_args(manifold_config.apply_cli_config(sys.argv[1:]))

    try:
        cfg = load_config()
    except manifold_config.ConfigError as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 2
    _bind(cfg)
    root = Path(cfg["brain_dir"])
    try:
        preflight(root)
    except SystemExit as e:
        return int(e.code)

    lock = manifold_lock.acquire(STATE / "state.lock", a.lock_wait_seconds)
    if lock is None:
        log("another run is active (state.lock held for %ss); exiting without changes" % a.lock_wait_seconds)
        return 0

    import manifold_merge
    map_path = Path(cfg["customer_map_path"]) if cfg.get("customer_map_path") else None
    try:
        if a.dry_run:
            rep = manifold_merge.merge_inbox(root, map_path=map_path, dry_run=True)
            log("dry run: would merge %d, held %d" % (len(rep.merged), len(rep.held)))
            for n in rep.merged:
                log("  would merge: %s" % n)
            for h in rep.held:
                log("  held: %s (%s)" % (h.name, h.reason))
            return 0

        mcp = _load_mcp()
        before = index_count(mcp.DB)
        now = datetime.now(TZ)

        rep = manifold_merge.merge_inbox(root, map_path=map_path, state_dir=STATE,
                                         snapshot_days=int(cfg.get("snapshot_days") or 14), now=now)
        log("merge: merged %d, held %d, archived %d, errors %d" % (len(rep.merged), len(rep.held), rep.archived, len(rep.errors)))
        for h in rep.held:
            log("  held: %s (%s)" % (h.name, h.reason))
        for err in rep.errors:
            log("  ERROR merge: %s" % err)

        if cfg.get("catalog_path"):
            try:
                import manifold_catalog
                cr = manifold_catalog.generate(root, Path(cfg["catalog_path"]))
                log("catalog: written %d, unchanged %d, tombstoned %d, warnings %d"
                    % (len(cr.written), cr.unchanged, len(cr.tombstoned), len(cr.warnings)))
            except Exception as e:
                log("catalog: failed (%s: %s); continuing" % (type(e).__name__, e))
        else:
            log("catalog: off (catalog_path is not set)")

        new_pages = list(rep.new_pages)
        if cfg.get("customers_dir"):
            try:
                import manifold_documents
                dr = manifold_documents.register_documents(root, Path(cfg["customers_dir"]),
                                                           cfg.get("document_kinds") or {}, now)
                log("documents: created %d, updated %d, unchanged %d, missing %d, warnings %d"
                    % (len(dr.created), len(dr.updated), dr.unchanged, len(dr.missing), len(dr.warnings)))
                for w in dr.warnings:
                    log("  documents: %s" % w)
                new_pages += dr.created
            except Exception as e:
                log("documents: failed (%s: %s); continuing" % (type(e).__name__, e))
        else:
            log("documents: off (customers_dir is not set)")

        try:
            n = mcp.reindex(force=False)
        except Exception as e:
            log("ERROR reindex: refused (%s). Index left untouched." % e)
            return 3
        after = index_count(mcp.DB)
        log("reindex: updated %d, index count %d (before %d)" % (n, after, before))
        if after < before:
            log("ERROR index shrank from %d to %d rows. Stopping here. Check brain_dir sync." % (before, after))
            return 3

        if cfg.get("mirror_dir"):
            try:
                import manifold_mirror
                from manifold_private import private_dir
                mr = manifold_mirror.sync_mirror(root, Path(cfg["mirror_dir"]), STATE, private=private_dir(cfg))
                log("mirror: written %d, unchanged %d, removed %d, errors %d"
                    % (len(mr.written), mr.unchanged, len(mr.removed), len(mr.errors)))
                for line in mr.errors + mr.warnings:
                    log("  mirror: %s" % line)
            except Exception as e:
                log("mirror: failed (%s: %s); run result unchanged" % (type(e).__name__, e))
        else:
            log("mirror: off (mirror_dir is not set)")

        try:
            import manifold_morning
            note = manifold_morning.write_morning_note(root, now, actions=rep.actions, held=rep.held,
                                                       new_pages=new_pages, unresolved=mcp.unresolved_links(),
                                                       index_before=before, index_after=after)
            log("morning note: %s" % note.relative_to(root).as_posix())
        except Exception as e:
            log("morning note: failed (%s: %s); run result unchanged" % (type(e).__name__, e))
        return 0
    finally:
        manifold_lock.release(lock)


if __name__ == "__main__":
    sys.exit(main())
