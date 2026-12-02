import codecs
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import manifold_scan as scan  # noqa: E402

# Assembled at run time so this file passes the scan it tests.
DENIED = "Wingtip" + " Toys"
ALWAYS = codecs.decode("plpybgeba", "rot13")
USER_PATH = "/ho" + "me/alice/notes.txt"
WIN_PATH = "C:" + "\\Users\\" + "alice\\notes.txt"
EMAIL = "alice" + "@" + "wingtip-mail.io"
GUID = "-".join(["3f2504e0", "4f89", "11d3", "9a0c", "0305e82c3301"])
SECRET = "gh" + "p_" + "a1B2c3D4e5F6g7H8i9J0k1L2"


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   check=True, capture_output=True)


@pytest.fixture(autouse=True)
def _no_ambient_list(monkeypatch):
    monkeypatch.delenv("MANIFOLD_DENY_LIST", raising=False)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    (r / "a.txt").write_text("hello\n", encoding="utf-8")
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "first")
    return r


@pytest.fixture
def deny(tmp_path):
    p = tmp_path / "deny.txt"
    p.write_text("# invented\n" + DENIED + "\n", encoding="utf-8")
    return p


def run(repo, deny=None, *extra):
    args = ["--repo", str(repo), *extra]
    if deny is not None:
        args += ["--deny-list", str(deny)]
    return scan.main(args)


def test_clean_repo_passes(repo, deny):
    assert run(repo, deny) == 0


def test_untracked_file_with_deny_entry_fails_and_entry_is_not_printed(repo, deny, capsys):
    (repo / "b.txt").write_text("met " + DENIED + " today\n", encoding="utf-8")
    assert run(repo, deny, "--tree-only") == 1
    out = capsys.readouterr().out
    assert "b.txt:1" in out and "deny-list entry #1" in out
    assert DENIED not in out and DENIED.lower() not in out.lower()


def test_show_prints_the_entry_for_local_use(repo, deny, capsys):
    (repo / "b.txt").write_text(DENIED + "\n", encoding="utf-8")
    assert run(repo, deny, "--tree-only", "--show") == 1
    assert DENIED in capsys.readouterr().out


def test_entry_removed_later_still_fails_on_history(repo, deny):
    (repo / "b.txt").write_text(DENIED + "\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "add b")
    git(repo, "rm", "-q", "b.txt")
    git(repo, "commit", "-q", "-m", "remove b")
    assert run(repo, deny, "--tree-only") == 0
    assert run(repo, deny) == 1
    assert run(repo, deny, "--history-only") == 1


def test_commit_message_is_scanned(repo, deny):
    (repo / "c.txt").write_text("fine\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "notes for " + DENIED)
    assert run(repo, deny, "--tree-only") == 0
    assert run(repo, deny) == 1


def test_annotated_tag_message_is_scanned(repo, deny):
    git(repo, "tag", "-a", "v1.0.0", "-m", "First release, with thanks to " + DENIED)
    assert run(repo, deny, "--tree-only") == 0
    assert run(repo, deny, "--history-only") == 1


def test_tag_name_is_scanned(repo, deny):
    git(repo, "tag", "release-" + DENIED.lower().replace(" ", "-"))
    assert run(repo, deny, "--history-only") == 1


def test_a_clean_annotated_tag_passes(repo, deny):
    git(repo, "tag", "-a", "v1.0.0", "-m", "First release")
    git(repo, "tag", "v1.0.0-light")
    assert run(repo, deny) == 0


def test_file_name_is_scanned(repo, deny):
    (repo / (DENIED.lower().replace(" ", "-") + "-start-date.md")).write_text("x\n", encoding="utf-8")
    assert run(repo, deny, "--tree-only") == 1


@pytest.mark.parametrize("form", [DENIED.lower(), DENIED.upper(), DENIED.replace(" ", "-").lower(),
                                  DENIED.replace(" ", ""), DENIED.replace(" ", "_")])
def test_spelling_variants_match(repo, deny, form):
    (repo / "b.txt").write_text("x " + form + " y\n", encoding="utf-8")
    assert run(repo, deny, "--tree-only") == 1


def test_short_entry_matches_whole_words_only(repo, tmp_path):
    p = tmp_path / "short.txt"
    p.write_text("Acme\n", encoding="utf-8")
    (repo / "b.txt").write_text("acmeology is fine\n", encoding="utf-8")
    assert run(repo, p, "--tree-only") == 0
    (repo / "b.txt").write_text("call Acme today\n", encoding="utf-8")
    assert run(repo, p, "--tree-only") == 1


def test_always_denied_term_needs_no_list(repo, capsys):
    (repo / "b.txt").write_text("built at " + ALWAYS.capitalize() + " Inc\n", encoding="utf-8")
    assert run(repo, None, "--tree-only") == 1
    out = capsys.readouterr().out
    assert "always-denied term #1" in out and ALWAYS not in out.lower()


@pytest.mark.parametrize("sample,kind", [(USER_PATH, "user-path"), (WIN_PATH, "user-path"), (EMAIL, "email"),
                                         (GUID, "guid"), (SECRET, "secret")])
def test_generic_shapes_fail(repo, capsys, sample, kind):
    (repo / "b.txt").write_text("value: " + sample + "\n", encoding="utf-8")
    assert run(repo, None, "--tree-only") == 1
    assert "[%s]" % kind in capsys.readouterr().out


@pytest.mark.parametrize("sample", ["/ho" + "me/you/brain", "C:" + "\\Users\\" + "you\\Manifold",
                                    "sam" + "@" + "example.com", "00000000-0000-0000-0000-000000000042",
                                    "noreply" + "@" + "anthropic.com"])
def test_allowed_forms_pass(repo, sample):
    (repo / "b.txt").write_text("value: " + sample + "\n", encoding="utf-8")
    assert run(repo, None, "--tree-only") == 0


def test_binary_file_fails_unless_it_is_an_image(repo):
    (repo / "x.docx").write_bytes(b"PK\x03\x04\x00\x00binary")
    assert run(repo, None, "--tree-only") == 1
    (repo / "x.docx").unlink()
    (repo / "logo.png").write_bytes(b"\x89PNG\x00\x00binary")
    assert run(repo, None, "--tree-only") == 0


def test_missing_deny_list_is_an_error_not_a_pass(repo, tmp_path):
    assert run(repo, tmp_path / "nope.txt") == 2


def test_deny_list_from_git_config(repo, deny):
    (repo / "b.txt").write_text(DENIED + "\n", encoding="utf-8")
    git(repo, "config", "manifold.denylist", str(deny))
    assert run(repo, None, "--tree-only") == 1


def _stub(d, name, body):
    p = d / name
    p.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8", newline="\n")
    p.chmod(0o755)


@pytest.fixture
def stubs(tmp_path):
    """A folder for stand-in interpreters, first on PATH. The stand-ins record how the hook called them."""
    d = tmp_path / "stub bin"
    d.mkdir()
    real = Path(sys.executable).as_posix()
    called = tmp_path / "called.txt"
    run_hook = lambda: subprocess.run(["sh", str(ROOT / "tools" / "hooks" / "pre-push")], capture_output=True, text=True,
                                      cwd=str(ROOT), timeout=60,
                                      env=dict(os.environ, PATH=str(d) + os.pathsep + os.environ.get("PATH", "")))
    working = 'if [ "$1" = "-c" ]; then exec "%s" "$@"; fi\necho "%s $*" > "%s"' % (real, "%s", called.as_posix())
    return d, called, run_hook, working


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh, as git runs the hook")
def test_pre_push_skips_a_python3_that_is_on_path_but_does_not_run(stubs):
    d, called, run_hook, working = stubs
    _stub(d, "python3", "exit 49")                       # what the Microsoft Store stub does: on PATH, fails
    _stub(d, "python", working % "python")
    r = run_hook()
    assert r.returncode == 0, r.stdout + r.stderr
    assert called.read_text(encoding="utf-8").strip().startswith("python ")
    assert called.read_text(encoding="utf-8").strip().endswith("/tools/scan-before-push")


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs sh, as git runs the hook")
def test_pre_push_uses_python3_when_it_runs(stubs):
    d, called, run_hook, working = stubs
    _stub(d, "python3", working % "python3")
    r = run_hook()
    assert r.returncode == 0, r.stdout + r.stderr
    assert called.read_text(encoding="utf-8").strip().startswith("python3 ")
