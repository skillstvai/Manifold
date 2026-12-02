import json
import manifold_lock
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from fixtures.make_catalog import make_catalog
from manifold_pages import Page, render_page

BIN = Path(__file__).resolve().parent.parent / "bin"
SCRIPT = BIN / "manifold-nightly.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "inbox"
PASSAGE = "the migration wave plan keeps finance cutover after quarter close"


class Env:
    def __init__(self, tmp_path, catalog=True, **extra):
        self.tmp = tmp_path
        self.brain = tmp_path / "state"
        self.brain.mkdir(parents=True)
        self.root = tmp_path / "Manifold"
        self.customers = tmp_path / "Documents" / ".Customers"
        self.customers.mkdir(parents=True)
        cat = make_catalog(tmp_path) if catalog else tmp_path / "missing.xlsx"
        self.cfg = self.brain / "config.json"
        cfg = {"brain_dir": str(self.root), "customers_dir": str(self.customers),
               "catalog_path": str(cat), "private_dir": str(tmp_path / "private"),
               "owner_name": "Test Owner", "state_dir": str(self.brain), "d365_org": "https://example.crm.dynamics.com",
               "timezone": "America/New_York", "timezone_label": "ET"}
        cfg.update(extra)
        self.cfg.write_text(json.dumps(cfg))
        self.db = self.brain / "index.db"
        self.log = self.brain / "logs" / "nightly.log"

    def seed(self, findings=True):
        p = self.root / "customers" / "Fabrikam" / "customer.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_page(Page(fm={"type": "customer", "status": "unverified", "customer": "Fabrikam"},
                                      title="Fabrikam", truth=f"- Plan: {PASSAGE}.")), encoding="utf-8")
        if findings:
            self.add_findings()
        return self

    def add_findings(self):
        (self.root / "inbox").mkdir(parents=True, exist_ok=True)
        for f in FIXTURES.glob("*.md"):
            shutil.copy(f, self.root / "inbox" / f.name)

    def run(self, *args):
        env = dict(os.environ, MANIFOLD_CONFIG=str(self.cfg))
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                              timeout=120, env=env)

    def rows(self):
        c = sqlite3.connect(str(self.db))
        try:
            return sorted(r[0] for r in c.execute("SELECT path FROM docs"))
        finally:
            c.close()

    def tree(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob("*") if p.is_file()} \
            if self.root.exists() else {}


def _indexable(root):
    out = []
    for p in root.rglob("*.md"):
        rel = p.relative_to(root)
        if p.name.startswith(("_", "README", ".")) or any(x in ("_import", "_archive") for x in rel.parts):
            continue
        if rel.as_posix().startswith("ops/morning/"):      # written after the reindex; indexed by the next run
            continue
        out.append(rel.as_posix())
    return sorted(out)


def test_missing_brain_dir_exits_2_and_creates_nothing(tmp_path):
    e = Env(tmp_path)
    r = e.run()
    assert r.returncode == 2, r.stdout + r.stderr
    assert not e.root.exists() and not e.db.exists()


def test_empty_brain_dir_exits_2_and_index_untouched(tmp_path):
    e = Env(tmp_path).seed(findings=False)
    assert e.run().returncode == 0
    before = e.rows()
    shutil.rmtree(e.root)
    e.root.mkdir()
    (e.root / "inbox").mkdir()
    (e.root / "inbox" / "README.md").write_text("# Manifold inbox\n")
    r = e.run()
    assert r.returncode == 2, r.stdout + r.stderr
    assert e.rows() == before and before


def test_full_run_merges_catalogs_reindexes_in_order(tmp_path):
    e = Env(tmp_path).seed()
    r = e.run()
    assert r.returncode == 0, r.stdout + r.stderr
    log = e.log.read_text()
    idx = [log.index(k) for k in ("merge:", "catalog:", "documents:", "reindex:", "mirror:", "morning note:")]
    assert idx == sorted(idx), log
    gone = "le" + "ak"                # the removed check, named so this file can say it is absent
    assert gone not in log.lower() and not (e.root / "ops" / (gone + "-check")).exists()
    assert len(list((e.root / "notes" / "_general").glob("*.md"))) == 2
    assert "Fabrikam moved the discovery start" in (e.root / "customers" / "Fabrikam" / "customer.md").read_text()
    assert sorted(p.name for p in (e.root / "inbox" / "_archive").glob("*.md")) == sorted(p.name for p in FIXTURES.glob("*.md"))
    assert list((e.root / "offerings").glob("*.md"))
    assert e.rows() == _indexable(e.root)


def test_failing_catalog_is_logged_and_reindex_still_runs(tmp_path):
    e = Env(tmp_path, catalog=False).seed()
    r = e.run()
    assert r.returncode == 0, r.stdout + r.stderr
    log = e.log.read_text()
    assert "catalog: failed" in log and "reindex:" in log
    assert e.rows() == _indexable(e.root)


def test_shrinking_index_exits_3(tmp_path):
    e = Env(tmp_path).seed(findings=False)
    assert e.run().returncode == 0
    assert e.run().returncode == 0       # the second run indexes the first run's morning note; the count is now stable
    c = sqlite3.connect(str(e.db))
    c.execute("INSERT INTO docs(path,title,customer,body,last_active,status,type,mtime) VALUES (?,?,?,?,?,?,?,?)",
              ("customers/Ghost/customer.md", "Ghost", "Ghost", "gone", "", "", "", 0))
    c.commit()
    c.close()
    r = e.run()
    assert r.returncode == 3, r.stdout + r.stderr
    assert "ERROR" in e.log.read_text()


def test_lock_held_waits_then_gives_up(tmp_path):
    e = Env(tmp_path).seed()
    before = e.tree()
    held = manifold_lock.acquire(e.brain / "state.lock")
    try:
        r = e.run("--lock-wait-seconds", "1")
    finally:
        manifold_lock.release(held)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "another run is active" in e.log.read_text()
    assert e.tree() == before and not e.db.exists()


def test_dry_run_changes_nothing(tmp_path):
    e = Env(tmp_path).seed(findings=False)
    assert e.run().returncode == 0
    e.add_findings()
    before_tree, before_db = e.tree(), e.db.read_bytes()
    r = e.run("--dry-run")
    assert r.returncode == 0, r.stdout + r.stderr
    assert e.tree() == before_tree and e.db.read_bytes() == before_db
    assert "would merge 3" in e.log.read_text()


def test_rerun_after_miss_catches_up(tmp_path):
    e = Env(tmp_path).seed(findings=False)
    assert e.run().returncode == 0
    e.add_findings()                      # findings that piled up over a missed night
    assert e.run().returncode == 0
    assert not [p for p in (e.root / "inbox").glob("*.md")]
    assert len(list((e.root / "inbox" / "_archive").glob("*.md"))) == 3


def test_the_nightly_run_keeps_a_journal_for_undo(tmp_path):
    e = Env(tmp_path).seed()
    assert e.run().returncode == 0
    (run,) = (e.brain / "snapshots").iterdir()
    actions = json.loads((run / "journal.json").read_text(encoding="utf-8"))["actions"]
    assert sorted(a["kind"] for a in actions) == ["note", "note", "timeline"]
    assert (run / "pages" / "customers" / "Fabrikam" / "customer.md").exists()


def test_a_dry_run_keeps_no_journal(tmp_path):
    e = Env(tmp_path).seed()
    assert e.run("--dry-run").returncode == 0
    assert not (e.brain / "snapshots").exists()


def _today():
    return datetime.now(ZoneInfo("America/New_York")).date().isoformat()


def test_the_run_writes_a_morning_note_with_what_it_did(tmp_path):
    e = Env(tmp_path).seed()
    page = e.root / "customers" / "Fabrikam" / "customer.md"
    page.write_text(page.read_text(encoding="utf-8").replace("- Plan:", "- Sponsor: [[people/sam-doe]].\n- Plan:"),
                    encoding="utf-8")
    assert e.run().returncode == 0
    note = (e.root / "ops" / "morning" / (_today() + ".md")).read_text(encoding="utf-8")
    assert "### Findings merged (3)" in note and "### Findings held (0)" in note and "### New pages (2)" in note
    assert "customers/Fabrikam/customer.md links to people/sam-doe.md, which is not a page" in note
    assert "morning note: ops/morning/%s.md" % _today() in e.log.read_text()


def test_documents_in_the_customer_folders_get_stubs_the_same_night(tmp_path):
    e = Env(tmp_path).seed(findings=False)
    d = e.customers / "Fabrikam" / "Fabrikam rollout plan.docx"
    d.parent.mkdir(parents=True)
    d.write_bytes(b"only the name is read")
    assert e.run().returncode == 0
    (stub,) = (e.root / "documents").glob("*.md")
    rel = stub.relative_to(e.root).as_posix()
    assert rel in e.rows()                                   # indexed in the same run
    assert "documents: created 1, updated 0, unchanged 0, missing 0, warnings 0" in e.log.read_text()
    assert rel in (e.root / "ops" / "morning" / (_today() + ".md")).read_text(encoding="utf-8")


def test_the_mirror_stage_is_off_until_mirror_dir_is_set(tmp_path):
    e = Env(tmp_path).seed(findings=False)
    assert e.run().returncode == 0
    assert "mirror: off (mirror_dir is not set)" in e.log.read_text()


def test_the_mirror_stage_writes_a_docx_per_page(tmp_path):
    pytest.importorskip("docx")
    mirror = tmp_path / "Mirror"
    e = Env(tmp_path, mirror_dir=str(mirror)).seed()
    assert e.run().returncode == 0
    names = sorted(p.name for p in mirror.iterdir())
    assert "customers ~ Fabrikam ~ customer.md.docx" in names
    assert not [n for n in names if n.startswith(("inbox", "ops"))]
    assert "mirror: written %d, unchanged 0, removed 0, errors 0" % len(names) in e.log.read_text()
    assert e.run().returncode == 0
    assert "mirror: written 0, unchanged %d, removed 0, errors 0" % len(names) in e.log.read_text()


def test_a_missing_python_docx_is_logged_and_the_run_still_ends_well(tmp_path):
    poison = tmp_path / "poison"
    poison.mkdir()
    (poison / "docx.py").write_text('raise ImportError("python-docx is not installed here")\n', encoding="utf-8")
    e = Env(tmp_path, mirror_dir=str(tmp_path / "Mirror")).seed(findings=False)
    env = dict(os.environ, MANIFOLD_CONFIG=str(e.cfg), PYTHONPATH=str(poison))
    r = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True, timeout=120, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    log = e.log.read_text()
    assert "mirror: failed (ImportError" in log and "morning note: ops/morning/" in log
