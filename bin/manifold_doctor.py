#!/usr/bin/env python3
"""manifold-doctor: is this instance set up, and is Work IQ registered beside it?

  python bin/manifold_doctor.py --config <config>

Reads the config and the two Claude Code files that hold user-level settings, and reports:
  - whether the library folder is there, and the mirror folder when mirror_dir is set;
  - the declared sources and types: whether each source's file or folder is there, and every declaration
    that is refused (a built-in or shared name or folder, a link to a type that is not declared, an unknown key);
  - whether a Work IQ MCP server is registered for every project (user scope);
  - whether its ask and list_agents tools are pre-approved, and whether anything more is.
It reads files only. It never starts Work IQ and never asks it anything: the live test question is a step on
the setup page, because only you, signed in, can ask it.

Where it looks: <claude_config_dir>/.claude.json and <claude_config_dir>/settings.json when the config (or the
CLAUDE_CONFIG_DIR variable) names a Claude config folder; otherwise .claude.json and .claude/settings.json in
your home folder. A server registered for one project only is not seen.
Exit codes: 0 Work IQ is registered, both tools are pre-approved and no declaration is refused, 1 something is
missing or a declaration is refused, 2 the config could not be read.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import manifold_config  # noqa: E402
import manifold_declare  # noqa: E402

NEEDED = ("ask", "list_agents")


def claude_files(cfg: dict, environ=None, home=None) -> tuple:
    """(the file that holds user-level MCP servers, the user settings file)."""
    environ = os.environ if environ is None else environ
    folder = cfg.get("claude_config_dir") or environ.get("CLAUDE_CONFIG_DIR")
    if folder:
        folder = Path(manifold_config.expand(folder))
        return folder / ".claude.json", folder / "settings.json"
    home = Path(home) if home is not None else Path.home()
    return home / ".claude.json", home / ".claude" / "settings.json"


def _read_json(path: Path) -> tuple:
    """(data, problem). data is {} when the file cannot be used; problem says why, or is empty."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}, "not found"
    except (OSError, ValueError) as e:
        return {}, "could not be read (%s)" % type(e).__name__
    return (data, "") if isinstance(data, dict) else ({}, "does not hold a JSON object")


def find_workiq(servers) -> str | None:
    """The name Work IQ is registered under, whatever the owner called it."""
    for name, s in (servers or {}).items():
        if not isinstance(s, dict):
            continue
        words = [str(s.get("command") or "")] + [str(a) for a in (s.get("args") or [])] + [str(s.get("url") or "")]
        joined = " ".join(words).lower()
        if "@microsoft/workiq" in joined or "workiq" in Path(words[0]).stem.lower() or "workiq." in joined:
            return name
    return None


def check_workiq(cfg: dict, environ=None, home=None) -> dict:
    servers_file, settings_file = claude_files(cfg, environ, home)
    servers, servers_problem = _read_json(servers_file)
    settings, settings_problem = _read_json(settings_file)
    name = find_workiq(servers.get("mcpServers"))
    allow = [str(a) for a in ((settings.get("permissions") or {}).get("allow") or [])]
    out = {"servers_file": servers_file, "settings_file": settings_file, "servers_problem": servers_problem,
           "settings_problem": settings_problem, "name": name, "approved": {}, "whole_server": False, "extra": []}
    if name:
        prefix = "mcp__%s" % name
        out["whole_server"] = prefix in allow or prefix + "__*" in allow
        out["approved"] = {t: out["whole_server"] or "%s__%s" % (prefix, t) in allow for t in NEEDED}
        out["extra"] = sorted(a for a in allow if a.startswith(prefix + "__") and a != prefix + "__*"
                              and a[len(prefix) + 2:] not in NEEDED)
    out["ok"] = bool(name) and all(out["approved"].get(t) for t in NEEDED)
    return out


def check_declarations(cfg: dict) -> tuple:
    """(lines to print about the declared sources and types, how many declarations are refused)."""
    d = manifold_declare.declared(cfg)
    lines = []
    for name, conf in d.sources.items():
        where = Path(str(conf.get("path") or conf.get("folder")))
        there = where.is_dir() if conf["kind"] == "json-files" else where.is_file()
        lines.append("source %s (%s): %s (%s)" % (name, conf["kind"], where, "found" if there else "NOT FOUND; is it synced?"))
    if not d.sources:
        lines.append("sources: none declared")
    for name, t in d.types.items():
        if t["kind"] == "curated":
            home = "customers/<customer>/%s/" % t["folder"] if t["scope"] == "customer" else "%s/" % t["folder"]
            lines.append("type %s: curated, in %s" % (name, home))
        elif t["active"]:
            sheet = ", sheet %s" % t["sheet"] if t.get("sheet") else ""
            lines.append("type %s: generated from source %s%s, into %s/" % (name, t["source"], sheet, t["folder"]))
        else:
            lines.append("type %s: off (its source %s is not declared)" % (name, t["source"]))
    if not d.types:
        lines.append("types: none declared")
    lines += ["refused: %s" % p for p in d.problems]
    lines += ["note: %s" % n for n in d.notices]
    return lines, len(d.problems)


def report(cfg: dict, environ=None, home=None) -> tuple:
    """(lines to print, exit code)."""
    lines = []
    lib = Path(str(cfg.get("brain_dir") or ""))
    lines.append("library: %s (%s)" % (lib, "found" if lib.is_dir() else "NOT FOUND; is it synced?"))
    if cfg.get("mirror_dir"):
        mirror = Path(cfg["mirror_dir"])
        if mirror.is_dir():
            lines.append("mirror: %s (%d .docx files)" % (mirror, len(list(mirror.glob("*.docx")))))
        else:
            lines.append("mirror: %s (not there yet; the nightly job creates it)" % mirror)
    else:
        lines.append("mirror: off (mirror_dir is not set). Work IQ reads Markdown by keyword only, so set it for semantic search.")
    declared_lines, refused = check_declarations(cfg)
    lines += declared_lines
    w = check_workiq(cfg, environ, home)
    for label, path, problem in (("servers", w["servers_file"], w["servers_problem"]),
                                 ("settings", w["settings_file"], w["settings_problem"])):
        lines.append("Claude Code %s file: %s%s" % (label, path, " (%s)" % problem if problem else ""))
    if not w["name"]:
        lines.append("Work IQ: not registered for every project. Keyword search works without it; semantic search does not. "
                     "See docs/setup.md, \"Work IQ\".")
    else:
        lines.append('Work IQ: registered as "%s"' % w["name"])
        missing = [t for t in NEEDED if not w["approved"].get(t)]
        if missing:
            lines.append("Work IQ: %s %s not pre-approved, so Claude Code will stop and ask each time. Add %s to "
                         "permissions.allow in the settings file." % (
                             " and ".join(missing), "is" if len(missing) == 1 else "are",
                             ", ".join("mcp__%s__%s" % (w["name"], t) for t in missing)))
        else:
            lines.append("Work IQ: ask and list_agents are pre-approved")
        if w["whole_server"] or w["extra"]:
            lines.append("Work IQ: more than ask and list_agents is pre-approved (%s). Manifold only reads through "
                         "Work IQ; approve the two read tools and nothing else."
                         % (", ".join(w["extra"]) or "the whole server"))
    lines.append("The doctor does not call Work IQ. To finish, ask one live question: docs/setup.md, \"Work IQ\".")
    return lines, 0 if w["ok"] and not refused else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Check this Manifold instance and whether Work IQ is registered beside it.")
    ap.parse_args(manifold_config.apply_cli_config(list(sys.argv[1:] if argv is None else argv)))
    try:
        cfg = manifold_config.load_config()
    except manifold_config.ConfigError as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 2
    lines, code = report(cfg)
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
