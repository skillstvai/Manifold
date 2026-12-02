import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import manifold_scan as scan  # noqa: E402


def test_tracked_files_hold_nothing_denied(capsys):
    """Uses the deny list named by MANIFOLD_DENY_LIST or `git config manifold.denylist` when there is one."""
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    assert scan.main(["--repo", str(ROOT), "--tree-only"]) == 0, capsys.readouterr().out
