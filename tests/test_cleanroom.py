import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_clean_room_run_passes():
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "cleanroom.py")], capture_output=True, text=True,
                       timeout=900)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip().splitlines()[-1] == "CLEANROOM OK"
