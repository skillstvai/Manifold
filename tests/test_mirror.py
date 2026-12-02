import importlib.util
import os
from pathlib import Path

import pytest

docx = pytest.importorskip("docx")

from manifold_mirror import mirror_name, page_id_from_mirror_name, sync_mirror  # noqa: E402
from manifold_pages import Page, render_page  # noqa: E402

CUSTOMER = "customers/Contoso Ltd/customer.md"
NOTE = "notes/_general/a.md"


def page(root, rel, title="A page", truth="- A fact.", **fm):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(render_page(Page(fm={"type": "note", "status": "unverified", "customer": "_general", **fm},
                                  title=title, truth=truth,
                                  timeline=["- 2026-01-12 10:00: created (source: example)"])), encoding="utf-8")
    return p


@pytest.fixture
def lib(brain_root):
    page(brain_root, CUSTOMER, title="Contoso Ltd", truth="- Industry: regional retailer.\n- Seats: 900.",
         type="customer", customer="Contoso Ltd", status="verified", last_active="2026-01-12 10:00 ET")
    page(brain_root, NOTE)
    for skipped in ("inbox/2026-01-12-100000-chat-x.md", "inbox/_archive/y.md", "_import/z.md",
                    "ops/morning/2026-01-12.md", "people/_draft.md", "README.md"):
        page(brain_root, skipped)
    return brain_root


@pytest.fixture
def dirs(tmp_path):
    return tmp_path / "Mirror", tmp_path / "state"


def names(mirror):
    return sorted(p.name for p in mirror.iterdir())


def test_one_docx_per_page_named_by_its_id(lib, dirs):
    mirror, state = dirs
    rep = sync_mirror(lib, mirror, state)
    assert names(mirror) == ["customers ~ Contoso Ltd ~ customer.md.docx", "notes ~ _general ~ a.md.docx"]
    assert sorted(rep.written) == [CUSTOMER, NOTE] and rep.errors == [] and rep.removed == []


def test_the_id_is_in_the_properties_and_the_first_line(lib, dirs):
    mirror, state = dirs
    sync_mirror(lib, mirror, state)
    d = docx.Document(str(mirror / mirror_name(CUSTOMER)))
    assert d.core_properties.identifier == CUSTOMER and d.core_properties.title == "Contoso Ltd"
    assert d.core_properties.subject == "customer" and "Contoso Ltd" in d.core_properties.keywords
    text = [p.text for p in d.paragraphs]
    assert text[0] == "Contoso Ltd" and text[1] == "Manifold page id: " + CUSTOMER
    assert text[2] == "type: customer | level: verified | customer: Contoso Ltd | last active: 2026-01-12 10:00 ET"
    assert "- Industry: regional retailer." in text and "- Seats: 900." in text
    assert "- 2026-01-12 10:00: created (source: example)" in text


def test_a_private_folder_inside_the_library_is_skipped(lib, dirs):
    mirror, state = dirs
    page(lib, "private-notes/people-private/casey-novak.md", title="Casey Novak: rapport notes")
    sync_mirror(lib, mirror, state, private=lib / "private-notes")
    assert not [n for n in names(mirror) if "casey" in n]


def test_unchanged_pages_are_not_written_again(lib, dirs):
    mirror, state = dirs
    sync_mirror(lib, mirror, state)
    stamps = {p.name: p.stat().st_mtime_ns for p in mirror.iterdir()}
    rep = sync_mirror(lib, mirror, state)
    assert rep.written == [] and rep.unchanged == 2
    assert {p.name: p.stat().st_mtime_ns for p in mirror.iterdir()} == stamps


def test_only_the_changed_page_is_written_again(lib, dirs):
    mirror, state = dirs
    sync_mirror(lib, mirror, state)
    page(lib, NOTE, truth="- A different fact.")
    rep = sync_mirror(lib, mirror, state)
    assert rep.written == [NOTE] and rep.unchanged == 1
    assert "- A different fact." in [p.text for p in docx.Document(str(mirror / mirror_name(NOTE))).paragraphs]


def test_a_mirror_file_that_went_missing_is_written_again(lib, dirs):
    mirror, state = dirs
    sync_mirror(lib, mirror, state)
    (mirror / mirror_name(NOTE)).unlink()
    assert sync_mirror(lib, mirror, state).written == [NOTE]


def test_a_removed_page_takes_its_mirror_file_and_nothing_else(lib, dirs):
    mirror, state = dirs
    sync_mirror(lib, mirror, state)
    (mirror / "kept by someone else.docx").write_bytes(b"x")
    (lib / NOTE).unlink()
    rep = sync_mirror(lib, mirror, state)
    assert rep.removed == [NOTE]
    assert names(mirror) == ["customers ~ Contoso Ltd ~ customer.md.docx", "kept by someone else.docx"]


def test_most_pages_vanishing_at_once_is_refused(lib, dirs):
    mirror, state = dirs
    extra = ["notes/_general/n%d.md" % i for i in range(4)]
    for rel in extra:
        page(lib, rel)
    sync_mirror(lib, mirror, state)                               # six mirror files
    for rel in extra:
        (lib / rel).unlink()
    rep = sync_mirror(lib, mirror, state)
    assert rep.removed == [] and len(names(mirror)) == 6 and any("refused to remove 4 of 6" in w for w in rep.warnings)


def test_control_characters_do_not_stop_a_page(lib, dirs):
    mirror, state = dirs
    page(lib, "notes/_general/odd.md", truth="- A fact with a stray \x0b character.")
    rep = sync_mirror(lib, mirror, state)
    assert rep.errors == [] and "notes/_general/odd.md" in rep.written


def test_a_mirror_name_gives_the_id_back():
    assert page_id_from_mirror_name(mirror_name(CUSTOMER)) == CUSTOMER
    assert page_id_from_mirror_name("C:\\Sync\\Mirror\\" + mirror_name(NOTE)) == NOTE
    link = "https://contoso.example/sites/m/Mirror/customers%20~%20Contoso%20Ltd%20~%20customer.md.docx?web=1"
    assert page_id_from_mirror_name(link) == CUSTOMER


def test_get_takes_a_mirror_file_name(lib, tmp_path):
    spec = importlib.util.spec_from_file_location(
        "brain_mcp_mirror_test", str(Path(__file__).resolve().parent.parent / "bin" / "brain-mcp.py"))
    mcp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mcp)
    mcp.DB = tmp_path / "index.db"
    out = mcp.tool_get({"id": "customers ~ Contoso Ltd ~ customer.md.docx"})
    assert out.split("\n")[0] == "[Manifold page] id: " + CUSTOMER and "- Seats: 900." in out


def test_the_mirror_module_loads_without_python_docx(tmp_path):
    """A config with no mirror_dir never needs python-docx: the module must import with it poisoned."""
    import subprocess
    import sys
    poison = tmp_path / "poison"
    poison.mkdir()
    (poison / "docx.py").write_text('raise ImportError("python-docx is not installed here")\n', encoding="utf-8")
    bin_dir = Path(__file__).resolve().parent.parent / "bin"
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(poison), str(bin_dir)]))
    r = subprocess.run([sys.executable, "-c", "import manifold_mirror; print(manifold_mirror.mirror_name('a/b.md'))"],
                       capture_output=True, text=True, timeout=60, env=env)
    assert r.returncode == 0 and r.stdout.strip() == "a ~ b.md.docx", r.stdout + r.stderr
