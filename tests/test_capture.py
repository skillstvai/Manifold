import gzip
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "bin" / "brain-capture.py"


class Cap:
    def __init__(self, tmp_path, scoped=True, **extra):
        self.tmp = tmp_path
        self.state = tmp_path / "state dir"                       # a space on purpose
        self.store = tmp_path / "OneDrive - Contoso" / "projects"  # a space on purpose
        self.cfg = tmp_path / "cfg.json"
        cfg = {"brain_dir": str(tmp_path / "brain"), "owner_name": "Avery Stone", "timezone": "America/Chicago",
               "state_dir": str(self.state)}
        if scoped:
            cfg["capture_scope"] = [str(self.store)]
        cfg.update(extra)
        self.cfg.write_text(json.dumps(cfg), encoding="utf-8")

    def transcript(self, project="proj-a", sid="abc-123", text='{"type":"user"}\n'):
        d = self.store / project
        d.mkdir(parents=True, exist_ok=True)
        p = d / (sid + ".jsonl")
        p.write_text(text, encoding="utf-8")
        return p

    def run(self, payload, event="sessionend", use_flag=False):
        env = dict(os.environ)
        args = [sys.executable, str(SCRIPT)]
        if use_flag:
            env.pop("MANIFOLD_CONFIG", None)
            args += ["--config", str(self.cfg)]
        else:
            env["MANIFOLD_CONFIG"] = str(self.cfg)
        data = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.run(args + [event], input=data, capture_output=True, text=True, timeout=60, env=env)

    def actions(self):
        log = self.state / "logs" / "capture.log"
        if not log.exists():
            return []
        return [json.loads(ln)["action"] for ln in log.read_text(encoding="utf-8").splitlines()]

    def copies(self):
        return sorted((self.state / "capture").rglob("*.jsonl.gz")) if (self.state / "capture").exists() else []


def payload(tp, sid="abc-123", cwd=""):
    return {"session_id": sid, "transcript_path": str(tp), "cwd": cwd, "reason": "exit"}


def test_off_by_default(tmp_path):
    c = Cap(tmp_path, scoped=False)
    r = c.run(payload(c.transcript()))
    assert r.returncode == 0 and c.copies() == [] and c.actions() == ["skip-capture-off"]


def test_in_scope_transcript_is_copied(tmp_path):
    c = Cap(tmp_path)
    tp = c.transcript(text='{"type":"user","n":1}\n')
    r = c.run(payload(tp), event="precompact")
    assert r.returncode == 0, r.stderr
    (copy,) = c.copies()
    assert copy.parent.name == "abc-123" and copy.name.startswith("precompact-")
    assert gzip.decompress(copy.read_bytes()) == tp.read_bytes()
    assert c.actions() == ["copied"]


def test_out_of_scope_transcript_is_left_alone(tmp_path):
    c = Cap(tmp_path, scoped=False, capture_scope=[str(tmp_path / "some other store")])
    r = c.run(payload(c.transcript()))
    assert r.returncode == 0 and c.copies() == [] and c.actions() == ["skip-outside-capture-scope"]


def test_excluded_project_is_skipped(tmp_path):
    c = Cap(tmp_path, exclude_projects_containing=["-scratch-"])
    r = c.run(payload(c.transcript(project="x-scratch-y")))
    assert r.returncode == 0 and c.copies() == [] and c.actions() == ["skip-summarizer-run"]


def test_summarizer_own_run_is_skipped_by_cwd(tmp_path):
    c = Cap(tmp_path)
    work = c.state / "work"
    work.mkdir(parents=True)
    r = c.run(payload(c.transcript(), cwd=str(work)))
    assert r.returncode == 0 and c.copies() == [] and c.actions() == ["skip-summarizer-run"]


def test_odd_session_id_is_skipped(tmp_path):
    c = Cap(tmp_path)
    r = c.run(payload(c.transcript(), sid="bad id!"))
    assert r.returncode == 0 and c.copies() == [] and c.actions() == ["skip-odd-session-id"]


def test_bad_input_never_blocks(tmp_path):
    c = Cap(tmp_path, scoped=False)
    r = c.run("this is not json")
    assert r.returncode == 0 and c.actions() == ["bad-input"]


def test_missing_config_never_blocks(tmp_path):
    env = dict(os.environ)
    env.pop("MANIFOLD_CONFIG", None)
    r = subprocess.run([sys.executable, str(SCRIPT), "sessionend"], input="{}", capture_output=True, text=True,
                       timeout=60, env=env)
    assert r.returncode == 0 and "MANIFOLD_CONFIG" in r.stderr


def test_config_flag_works_without_the_env(tmp_path):
    c = Cap(tmp_path)
    r = c.run(payload(c.transcript()), use_flag=True)
    assert r.returncode == 0 and len(c.copies()) == 1
