import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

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


# ---------------------------------------------------------------- declared sources and types

def ready(tmp_path, **extra):
    """A config whose Work IQ side is in order, so the exit code speaks for the declarations alone."""
    return cfg(claude(tmp_path, {"workiq": WORKIQ}, BOTH), **extra)


def test_the_doctor_lists_the_declared_sources_and_types(tmp_path):
    book = tmp_path / "Field Guide.xlsx"
    book.write_bytes(b"x")
    (tmp_path / "orders").mkdir()
    sources = {"guide": {"kind": "xlsx-sheet", "path": str(book)},
               "orders": {"kind": "json-files", "folder": str(tmp_path / "orders")},
               "venues": {"kind": "csv", "path": str(tmp_path / "venues.csv")}}
    types = {"kit": {"source": "guide", "sheet": "Kits", "folder": "kits", "id": "kit_id"},
             "order": {"source": "orders", "folder": "orders", "id": "order_id"},
             "decision": {"folder": "decisions"}, "risk": {"folder": "risks", "scope": "customer"}}
    lines, code = doctor.report(ready(tmp_path, sources=sources, types=types), environ={})
    assert code == 0
    for line in ("source guide (xlsx-sheet): %s (found)" % book,
                 "source orders (json-files): %s (found)" % (tmp_path / "orders"),
                 "source venues (csv): %s (NOT FOUND; is it synced?)" % (tmp_path / "venues.csv"),
                 "type offering: off (its source catalog is not declared)",
                 "type problem: off (its source catalog is not declared)",
                 "type kit: generated from source guide, sheet Kits, into kits/",
                 "type order: generated from source orders, into orders/",
                 "type decision: curated, in decisions/",
                 "type risk: curated, in customers/<customer>/risks/"):
        assert line in lines, line
    assert not [ln for ln in lines if ln.startswith("refused:")]


def test_with_nothing_declared_the_doctor_says_so_and_is_not_bothered(tmp_path):
    lines, code = doctor.report(ready(tmp_path, types={"offering": None, "problem": None}), environ={})
    assert code == 0 and "sources: none declared" in lines and "types: none declared" in lines


def test_the_doctor_refuses_a_declared_folder_that_is_a_built_in_folder(tmp_path):
    lines, code = doctor.report(ready(tmp_path, types={"contact": {"folder": "people"}}), environ={})
    assert code == 1 and "refused: type contact: folder people is a built-in folder" in lines


@pytest.mark.parametrize("extra, says", [
    ({"types": {"person": {"folder": "staff"}}}, "refused: type person: person is a built-in type"),
    ({"types": {"a": {"folder": "shared"}, "b": {"folder": "shared"}}}, "refused: type a: folder shared is also the folder of b"),
    ({"types": {"service": {"folder": "offerings"}}}, "refused: type service: folder offerings is also the folder of offering"),
    ({"sources": {"g": {"kind": "csv", "path": "x.csv"}},
      "types": {"kit": {"source": "g", "folder": "kits", "id": "kit_id", "links": {"tool_ids": "tool"}}}},
     "refused: type kit: links.tool_ids names tool, which is not a declared type"),
    ({"types": {"decision": {"folder": "decisions", "colour": "blue"}}},
     "refused: type decision: unknown key(s) for a curated type: colour"),
    ({"sources": {"g": {"kind": "csv", "path": "x.csv", "sheet": "A"}}},
     "refused: source g: unknown key(s) for a csv source: sheet"),
])
def test_the_doctor_refuses(tmp_path, extra, says):
    lines, code = doctor.report(ready(tmp_path, **extra), environ={})
    assert code == 1 and says in lines


def test_the_doctor_notes_the_old_catalog_keys(tmp_path):
    lines, code = doctor.report(ready(tmp_path, catalog_path=str(tmp_path / "c.xlsx"),
                                      catalog_map={"restricted_tag": "x"}), environ={})
    assert code == 0
    assert "note: " + doctor.manifold_declare.LEGACY_NOTICE in lines
    assert "note: catalog_map.restricted_tag is not read in v1.2 and is ignored" in lines
    assert "source catalog (xlsx-sheet): %s (NOT FOUND; is it synced?)" % (tmp_path / "c.xlsx") in lines
    assert "type offering: generated from source catalog, sheet Offers, into offerings/" in lines


def test_a_refused_declaration_fails_the_command(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    folder = claude(tmp_path, {"workiq": WORKIQ}, BOTH)
    path = tmp_path / "doctor declared.json"
    path.write_text(json.dumps(cfg(folder, brain_dir=str(lib), state_dir=str(tmp_path / "state"),
                                   types={"contact": {"folder": "people"}})), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("MANIFOLD_CONFIG", "CLAUDE_CONFIG_DIR")}
    r = subprocess.run([sys.executable, str(BIN / "manifold_doctor.py"), "--config", str(path)],
                       capture_output=True, text=True, timeout=60, env=env)
    assert r.returncode == 1 and "refused: type contact: folder people is a built-in folder" in r.stdout
