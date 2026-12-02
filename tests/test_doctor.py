import json
import os
import subprocess
import sys
from pathlib import Path

import manifold_doctor as doctor

BIN = Path(__file__).resolve().parent.parent / "bin"
WORKIQ = {"type": "stdio", "command": "npx", "args": ["-y", "@microsoft/workiq", "mcp"], "env": {}}
BOTH = ["mcp__workiq__ask", "mcp__workiq__list_agents"]


def claude(tmp_path, servers=None, allow=None, name="claude config"):
    folder = tmp_path / name
    folder.mkdir(parents=True, exist_ok=True)
    if servers is not None:
        (folder / ".claude.json").write_text(json.dumps({"mcpServers": servers, "other": 1}), encoding="utf-8")
    if allow is not None:
        (folder / "settings.json").write_text(json.dumps({"permissions": {"allow": allow}}), encoding="utf-8")
    return folder


def cfg(folder=None, **extra):
    out = {"brain_dir": "x", "owner_name": "Avery Stone", "timezone": "America/Chicago"}
    if folder is not None:
        out["claude_config_dir"] = str(folder)
    out.update(extra)
    return out


def test_registered_and_both_tools_pre_approved_is_ok(tmp_path):
    got = doctor.check_workiq(cfg(claude(tmp_path, {"manifold": {"command": "python"}, "workiq": WORKIQ}, BOTH)), environ={})
    assert got["ok"] and got["name"] == "workiq" and got["approved"] == {"ask": True, "list_agents": True}
    assert got["extra"] == [] and got["whole_server"] is False


def test_not_registered(tmp_path):
    got = doctor.check_workiq(cfg(claude(tmp_path, {"manifold": {"command": "python"}}, BOTH)), environ={})
    assert not got["ok"] and got["name"] is None


def test_registered_but_one_tool_not_approved(tmp_path):
    got = doctor.check_workiq(cfg(claude(tmp_path, {"workiq": WORKIQ}, ["mcp__workiq__ask"])), environ={})
    assert not got["ok"] and got["approved"] == {"ask": True, "list_agents": False}


def test_the_server_is_found_whatever_it_is_called(tmp_path):
    wrapped = {"type": "stdio", "command": "cmd", "args": ["/c", "npx", "-y", "@microsoft/workiq", "mcp"], "env": {}}
    for name, server in (("m365", WORKIQ), ("wiq", {"command": "workiq", "args": ["mcp"]}), ("win", wrapped),
                         ("cloud", {"type": "http", "url": "https://workiq.svc.cloud.microsoft/mcp"})):
        allow = ["mcp__%s__ask" % name, "mcp__%s__list_agents" % name]
        got = doctor.check_workiq(cfg(claude(tmp_path, {name: server}, allow, name="cfg " + name)), environ={})
        assert got["ok"] and got["name"] == name, name


def test_approving_more_than_the_two_read_tools_is_reported(tmp_path):
    got = doctor.check_workiq(cfg(claude(tmp_path, {"workiq": WORKIQ}, BOTH + ["mcp__workiq__create"])), environ={})
    assert got["ok"] and got["extra"] == ["mcp__workiq__create"]
    whole = doctor.check_workiq(cfg(claude(tmp_path, {"workiq": WORKIQ}, ["mcp__workiq"], name="whole")), environ={})
    assert whole["ok"] and whole["whole_server"] is True


def test_the_claude_config_dir_variable_is_used_when_the_config_names_none(tmp_path):
    folder = claude(tmp_path, {"workiq": WORKIQ}, BOTH)
    got = doctor.check_workiq(cfg(), environ={"CLAUDE_CONFIG_DIR": str(folder)})
    assert got["ok"] and got["servers_file"] == folder / ".claude.json" and got["settings_file"] == folder / "settings.json"


def test_with_no_config_folder_the_home_folder_is_read(tmp_path):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude.json").write_text(json.dumps({"mcpServers": {"workiq": WORKIQ}}), encoding="utf-8")
    (home / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"allow": BOTH}}), encoding="utf-8")
    got = doctor.check_workiq(cfg(), environ={}, home=home)
    assert got["ok"] and got["servers_file"] == home / ".claude.json"
    assert got["settings_file"] == home / ".claude" / "settings.json"


def test_a_missing_or_broken_file_is_named(tmp_path):
    folder = claude(tmp_path)
    got = doctor.check_workiq(cfg(folder), environ={})
    assert not got["ok"] and got["servers_problem"] == "not found" and got["settings_problem"] == "not found"
    (folder / ".claude.json").write_text("{not json", encoding="utf-8")
    assert "could not be read" in doctor.check_workiq(cfg(folder), environ={})["servers_problem"]


def test_the_report_says_what_to_do_and_that_keyword_search_still_works(tmp_path):
    lines, code = doctor.report(cfg(claude(tmp_path, {}, [])), environ={})
    text = "\n".join(lines)
    assert code == 1 and "Work IQ: not registered" in text and "Keyword search works without it" in text
    assert "docs/setup.md" in text and "does not call Work IQ" in text
    lines, code = doctor.report(cfg(claude(tmp_path, {"workiq": WORKIQ}, BOTH, name="ok")), environ={})
    assert code == 0 and 'Work IQ: registered as "workiq"' in "\n".join(lines)
    assert "ask and list_agents are pre-approved" in "\n".join(lines)


def test_the_doctor_only_reads_files():
    source = (BIN / "manifold_doctor.py").read_text(encoding="utf-8")
    assert "subprocess" not in source and "socket" not in source and "urllib" not in source


def test_the_command_runs_and_its_exit_code_says_which(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    folder = claude(tmp_path, {"workiq": WORKIQ}, ["mcp__workiq__ask"])
    path = tmp_path / "doctor config.json"
    path.write_text(json.dumps(cfg(folder, brain_dir=str(lib), state_dir=str(tmp_path / "state"),
                                   mirror_dir=str(tmp_path / "Mirror"))), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("MANIFOLD_CONFIG", "CLAUDE_CONFIG_DIR")}

    def run():
        return subprocess.run([sys.executable, str(BIN / "manifold_doctor.py"), "--config", str(path)],
                              capture_output=True, text=True, timeout=60, env=env)

    r = run()
    assert r.returncode == 1, r.stdout + r.stderr
    assert "list_agents is not pre-approved" in r.stdout and "library: %s (found)" % lib in r.stdout
    assert "mirror: %s (not there yet" % (tmp_path / "Mirror") in r.stdout
    (folder / "settings.json").write_text(json.dumps({"permissions": {"allow": BOTH}}), encoding="utf-8")
    r = run()
    assert r.returncode == 0 and r.stdout.strip().splitlines()[-1].startswith("The doctor does not call Work IQ")
    bad = subprocess.run([sys.executable, str(BIN / "manifold_doctor.py"), "--config", str(tmp_path / "nope.json")],
                         capture_output=True, text=True, timeout=60, env=env)
    assert bad.returncode == 2
