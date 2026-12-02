import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parent.parent / "bin"
FAKE = r'''
import json, os, sys, time
if os.environ.get("FAKE_CLAUDE_SLEEP"):
    time.sleep(float(os.environ["FAKE_CLAUDE_SLEEP"]))
data = sys.stdin.buffer.read().decode("utf-8")
with open(os.environ["FAKE_CLAUDE_OUT"], "w", encoding="utf-8") as fh:
    json.dump({"args": sys.argv[1:], "stdin_tail": data[-12:], "config_dir": os.environ.get("CLAUDE_CONFIG_DIR"),
               "cwd": os.getcwd()}, fh)
sys.stdout.buffer.write("# Café notes\n## Compiled summary\nok\n".encode("utf-8"))
'''
EXPECTED_ARGS = ["-p", "--model", "haiku", "--output-format", "text", "--tools", "",
                 "--no-session-persistence", "--disable-slash-commands"]


def make_fake(tmp_path):
    """A stand-in `claude` in a folder with a space in its name: a .cmd shim on Windows, a shell shim elsewhere."""
    d = tmp_path / "fake bin"
    d.mkdir()
    script = d / "fake_claude.py"
    script.write_text(FAKE, encoding="utf-8")
    if os.name == "nt":
        exe = d / "claude.cmd"
        exe.write_text('@"%s" "%s" %%*\r\n' % (sys.executable, script), encoding="utf-8")
    else:
        exe = d / "claude"
        exe.write_text('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, script), encoding="utf-8")
        exe.chmod(0o755)
    return d, exe


@pytest.fixture
def sync(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))            # so a real ~/.local/bin/claude is never picked up
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("FAKE_CLAUDE_OUT", str(tmp_path / "seen.json"))
    monkeypatch.delenv("FAKE_CLAUDE_SLEEP", raising=False)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)

    def load(**extra):
        cfg = {"brain_dir": str(tmp_path / "lib"), "owner_name": "Avery Stone", "timezone": "America/Chicago",
               "state_dir": str(tmp_path / "state dir")}
        cfg.update(extra)
        p = tmp_path / "sync.json"
        p.write_text(json.dumps(cfg), encoding="utf-8")
        monkeypatch.setenv("MANIFOLD_CONFIG", str(p))
        spec = importlib.util.spec_from_file_location("brain_sync_under_test", str(BIN / "brain-sync.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        loaded = mod.manifold_config.load_config()
        mod._bind(loaded)
        return mod, loaded
    return load


def seen(tmp_path):
    return json.loads((tmp_path / "seen.json").read_text(encoding="utf-8"))


def test_claude_is_found_on_path_and_gets_every_argument(tmp_path, monkeypatch, sync):
    d, _ = make_fake(tmp_path)
    monkeypatch.setenv("PATH", str(d) + os.pathsep + os.environ.get("PATH", ""))
    mod, cfg = sync(claude_config_dir=str(tmp_path / "claude cfg"))
    out = mod.run_claude(cfg, "turn text café end-of-input")
    assert out.startswith("# Café notes") and "## Compiled summary" in out
    got = seen(tmp_path)
    assert got["args"] == EXPECTED_ARGS                      # the empty --tools value survives the shim
    assert got["stdin_tail"] == "end-of-input"
    assert got["config_dir"] == str(tmp_path / "claude cfg")
    assert Path(got["cwd"]).resolve() == (tmp_path / "state dir" / "work").resolve()


def test_claude_bin_in_the_config_wins(tmp_path, monkeypatch, sync):
    _, exe = make_fake(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    mod, cfg = sync(claude_bin=str(exe))
    assert mod.run_claude(cfg, "x").startswith("# Caf")
    assert seen(tmp_path)["config_dir"] is None              # not set unless claude_config_dir is


def test_missing_claude_is_a_clear_error(tmp_path, monkeypatch, sync):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    mod, cfg = sync()
    with pytest.raises(RuntimeError, match="claude_bin"):
        mod.run_claude(cfg, "x")


def test_timeout_is_enforced(tmp_path, monkeypatch, sync):
    _, exe = make_fake(tmp_path)
    monkeypatch.setenv("FAKE_CLAUDE_SLEEP", "6")
    mod, cfg = sync(claude_bin=str(exe), claude_timeout_seconds=1)
    t0 = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        mod.run_claude(cfg, "x")
    assert time.monotonic() - t0 < 4                         # the stand-in was stopped, not waited out (6s)


ENV_DUMP = r'''
with open(os.environ["FAKE_CLAUDE_OUT"] + ".env", "w", encoding="utf-8") as fh:
    json.dump(sorted(k for k in os.environ if k.upper().startswith(("CLAUDE", "ANTHROPIC"))), fh)
'''


def test_signed_in_check_leaves_a_parent_sessions_variables_out(tmp_path):
    """tools/check_claude.py --signed-in, run from inside a Claude Code session: the nested claude -p must not
    see that session's variables, but keeps the config folder and the API key."""
    d, _ = make_fake(tmp_path)
    (d / "fake_claude.py").write_text(FAKE + ENV_DUMP, encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("CLAUDE", "ANTHROPIC", "MANIFOLD"))}
    env.update(PATH=str(d) + os.pathsep + os.environ.get("PATH", ""), HOME=str(home), USERPROFILE=str(home),
               FAKE_CLAUDE_OUT=str(tmp_path / "seen.json"), CLAUDECODE="1", CLAUDE_CODE_ENTRYPOINT="cli",
               CLAUDE_CODE_SSE_PORT="1", CLAUDE_PROJECT_DIR=str(tmp_path), CLAUDE_CONFIG_DIR=str(tmp_path / "claude cfg"),
               ANTHROPIC_API_KEY="invented-key")
    r = subprocess.run([sys.executable, str(BIN.parent / "tools" / "check_claude.py"), "--signed-in"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, env=env)
    assert r.returncode == 0 and "CLAUDE CHECK OK" in r.stdout, r.stdout + r.stderr
    assert json.loads((tmp_path / "seen.json.env").read_text(encoding="utf-8")) == ["ANTHROPIC_API_KEY", "CLAUDE_CONFIG_DIR"]
    assert "left out of the signed-in call: 4 variable(s)" in r.stdout
    assert seen(tmp_path)["config_dir"] == str(tmp_path / "claude cfg")
