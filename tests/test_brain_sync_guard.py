import os
import subprocess
import sys
from pathlib import Path

SYNC = Path(__file__).resolve().parent.parent / "bin" / "brain-sync.py"


def test_missing_brain_dir_fails_loudly_and_creates_nothing(tmp_path):
    # HOME is a temp dir so the job can never touch the real ~/brain state, logs, or transcripts.
    home = tmp_path / "home"
    (home / "brain").mkdir(parents=True)
    missing = tmp_path / "not-synced-yet"
    env = dict(os.environ, HOME=str(home))
    r = subprocess.run([sys.executable, str(SYNC), "--brain-dir", str(missing), "--quiet-minutes", "0"],
                       capture_output=True, text=True, timeout=60, env=env)
    assert r.returncode != 0
    assert "brain_dir" in (r.stdout + r.stderr)
    assert not missing.exists()
