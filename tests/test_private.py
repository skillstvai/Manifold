from pathlib import Path

from manifold_private import POINTER, fence_people, private_path, split_rapport

PAGE = """---
type: person
status: unverified
customer: _general
email: casey.novak@example.com
company: Contoso
rapport: true
aliases: [Casey Novak]
---

# Casey Novak

## Current truth
- Role: M365 Solution Architect. Company: Contoso.

## Rapport notes
Personal brain only. Never copy into a shared brain, drafts to others, or customer documents.

- 2026-11-20 (source: d): likes hiking

<!-- timeline -->
## Timeline
Append-only. Newest entry on top.
- 2026-11-24 17:27: imported (source: x)
"""


def _setup(tmp_path):
    root, pdir = tmp_path / "brain", tmp_path / "private"
    (root / "people").mkdir(parents=True)
    (root / "people" / "casey-novak.md").write_text(PAGE)
    return root, pdir


def test_split_removes_notes_and_flags_private():
    public, body = split_rapport(PAGE)
    assert "likes hiking" not in public and "Personal brain only" not in public
    assert POINTER in public and "rapport: private" in public
    assert "## Current truth" in public and "<!-- timeline -->" in public and "## Timeline" in public
    assert "likes hiking" in body


def test_fence_moves_notes_out_of_shared_folder(tmp_path):
    root, pdir = _setup(tmp_path)
    rep = fence_people(root, pdir)
    assert rep["moved"] == ["casey-novak.md"]
    assert "likes hiking" not in (root / "people/casey-novak.md").read_text()
    priv = private_path(pdir, "casey-novak").read_text()
    assert "likes hiking" in priv and "type: person-private" in priv
    assert not any("likes hiking" in p.read_text() for p in root.rglob("*.md"))


def test_fence_is_idempotent_and_never_loses_notes(tmp_path):
    root, pdir = _setup(tmp_path)
    fence_people(root, pdir)
    before = private_path(pdir, "casey-novak").read_text()
    rep = fence_people(root, pdir)
    assert rep["moved"] == [] and rep["already"] == ["casey-novak.md"]
    assert private_path(pdir, "casey-novak").read_text() == before


def test_fence_appends_new_notes_to_existing_private_file(tmp_path):
    root, pdir = _setup(tmp_path)
    fence_people(root, pdir)
    page = (root / "people/casey-novak.md").read_text().replace(
        POINTER, POINTER + "\n\n- 2026-11-25 (source: e): new note")
    (root / "people/casey-novak.md").write_text(page)
    fence_people(root, pdir)
    priv = private_path(pdir, "casey-novak").read_text()
    assert "likes hiking" in priv and "new note" in priv
    assert "new note" not in (root / "people/casey-novak.md").read_text()
