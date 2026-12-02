import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import manifold_lock

BIN = Path(__file__).resolve().parent.parent / "bin"
HOLDER = ("import sys, time; sys.path.insert(0, sys.argv[1]); import manifold_lock as L; "
          "fh = L.acquire(sys.argv[2]); print('held' if fh else 'busy', flush=True); time.sleep(float(sys.argv[3]))")


def hold(path, seconds):
    p = subprocess.Popen([sys.executable, "-c", HOLDER, str(BIN), str(path), str(seconds)],
                         stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "held"
    return p


def _excludes_a_second_holder(tmp_path):
    lock = tmp_path / "state dir" / "state.lock"
    p = hold(lock, 30)
    try:
        t0 = time.monotonic()
        assert manifold_lock.acquire(lock, 0) is None            # brain-sync's single try
        assert time.monotonic() - t0 < 1.0
        t0 = time.monotonic()
        assert manifold_lock.acquire(lock, 1.0) is None          # the nightly's wait, then give up
        assert 0.9 <= time.monotonic() - t0 < 4.0
    finally:
        p.kill()
        p.wait()
    fh = manifold_lock.acquire(lock, 5.0)                        # the holder is gone; the lock is free
    assert fh is not None
    manifold_lock.release(fh)


@pytest.mark.skipif(os.name == "nt", reason="the fcntl backend is the POSIX one")
def test_fcntl_backend_excludes_a_second_holder(tmp_path):
    assert manifold_lock.BACKEND == "fcntl"
    _excludes_a_second_holder(tmp_path)


@pytest.mark.skipif(os.name != "nt", reason="the msvcrt backend is the Windows one")
def test_msvcrt_backend_excludes_a_second_holder(tmp_path):
    assert manifold_lock.BACKEND == "msvcrt"
    _excludes_a_second_holder(tmp_path)


def test_release_lets_the_next_holder_in(tmp_path):
    lock = tmp_path / "state.lock"
    a = manifold_lock.acquire(lock)
    assert a is not None and manifold_lock.acquire(lock, 0) is None
    manifold_lock.release(a)
    b = manifold_lock.acquire(lock, 0)
    assert b is not None
    manifold_lock.release(b)


def test_waiter_gets_the_lock_when_the_holder_finishes(tmp_path):
    lock = tmp_path / "state.lock"
    p = hold(lock, 1.5)
    try:
        fh = manifold_lock.acquire(lock, 20)
        assert fh is not None
        manifold_lock.release(fh)
    finally:
        p.wait()
