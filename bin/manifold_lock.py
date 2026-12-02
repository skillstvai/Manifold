"""One exclusive lock on a file, the same on every platform: msvcrt on Windows, fcntl elsewhere.

acquire() returns an open handle that holds the lock, or None when another holder kept it for the
whole wait. The lock is released by release(), or by the operating system when the process ends.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

if os.name == "nt":
    import msvcrt

    BACKEND = "msvcrt"

    def _try_lock(fh) -> bool:
        try:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False

    def _unlock(fh) -> None:
        try:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
else:
    import fcntl

    BACKEND = "fcntl"

    def _try_lock(fh) -> bool:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def _unlock(fh) -> None:
        try:
            fcntl.flock(fh, fcntl.LOCK_UN)
        except OSError:
            pass


def acquire(path, wait_seconds: float = 0.0):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(path, "a+", encoding="utf-8")
    deadline = time.monotonic() + max(0.0, wait_seconds)
    while True:
        if _try_lock(fh):
            return fh
        if time.monotonic() >= deadline:
            fh.close()
            return None
        time.sleep(min(5.0, max(0.1, deadline - time.monotonic())))


def release(fh) -> None:
    if fh is None:
        return
    _unlock(fh)
    fh.close()
