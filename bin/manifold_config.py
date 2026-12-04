"""Manifold settings: one JSON file, named by the MANIFOLD_CONFIG environment variable.

Required: brain_dir, owner_name, timezone. Everything else has a default, and every optional
adapter (customer folders and the customer map, D365 seeding, declared sources and types, session summaries,
transcript capture) is off until its key is set.
"""
from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path
from zoneinfo import ZoneInfo

import manifold_declare
from manifold_texts import DEFAULT_TEXTS

REQUIRED = ("brain_dir", "owner_name", "timezone")

DEFAULTS = {
    "org_name": "your organization",     # fills {org_name}
    "timezone_label": "",                # written after local times, for example "ET"; empty writes none
    "state_dir": None,                   # state.json, index.db, capture/, logs/, work/; default ~/.manifold
    "private_dir": None,                 # rapport notes; default <state_dir>/private
    "mirror_dir": None,                  # adapter: the folder that receives a .docx copy of each page, for Work IQ
    "snapshot_days": 14,                 # how long the merge keeps its pre-merge copies of pages, for undo
    "customers_dir": None,               # adapter: customer folders: seeding and the Documents register
    "customer_map_path": None,           # adapter: the customer map (a path, never a file in this repo)
    "document_kinds": {},                # kind name -> regular expressions matched against a file name in the customer folders
    "d365_org": None,                    # adapter: D365 seeding, for example https://example.crm.dynamics.com
    "role_field": "owner_role",          # the D365 export field holding the owner's role on an opportunity
    "known_domains": {},                 # customer folder name -> list of email domains, used by --propose-map
    "sources": {},                       # adapter: data files that generated types read (manifold_declare)
    "types": {},                         # adapter: your own page types, generated or curated (manifold_declare)
    "catalog_path": None,                # until v1.3.0: read as the source "catalog"; use sources instead
    "catalog_map": {},                   # until v1.3.0: laid over the offering and problem types; use types instead
    "stores": [],                        # adapter: Claude Code transcript folders to summarize (brain-sync)
    "capture_scope": [],                 # adapter: transcript folders brain-capture may copy from; empty is off
    "exclude_projects_containing": [],   # project-folder fragments never summarized or captured
    "archive_dir": None,                 # where brain-sync keeps .gz copies of transcripts; unset skips the archive
    "claude_config_dir": None,           # CLAUDE_CONFIG_DIR for the summarizer's `claude -p` call
    "claude_bin": None,                  # full path to the claude executable; default is a PATH lookup
    "model": "haiku",
    "quiet_minutes": 30,
    "max_condensed_chars": 70000,
    "min_user_turns": 2,
    "claude_timeout_seconds": 400,
    "max_attempts": 3,
    "texts": {},                         # overrides for manifold_texts.DEFAULT_TEXTS
}

KNOWN_KEYS = REQUIRED + tuple(DEFAULTS)
PATH_KEYS = ("brain_dir", "state_dir", "private_dir", "mirror_dir", "customers_dir", "customer_map_path", "catalog_path",
             "archive_dir", "claude_config_dir", "claude_bin")


class ConfigError(Exception):
    """The config file is missing, unreadable, or lacks a required key."""


def expand(value) -> str:
    return os.path.expandvars(os.path.expanduser(str(value)))


def config_path() -> Path:
    env = os.environ.get("MANIFOLD_CONFIG")
    if not env:
        raise ConfigError("MANIFOLD_CONFIG is not set. Point it at your config file, or pass --config PATH "
                          "(see docs/setup.md).")
    return Path(expand(env))


def load_config(path: Path | None = None) -> dict:
    p = Path(path) if path is not None else config_path()
    try:
        raw = json.loads(p.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise ConfigError("config file not found: %s" % p) from None
    except ValueError as e:
        raise ConfigError("config file is not valid JSON: %s (%s)" % (p, e)) from None
    if not isinstance(raw, dict):
        raise ConfigError("config file must hold one JSON object: %s" % p)
    missing = [k for k in REQUIRED if not str(raw.get(k) or "").strip()]
    if missing:
        raise ConfigError("config %s is missing required key(s): %s. Required keys: %s."
                          % (p, ", ".join(missing), ", ".join(REQUIRED)))
    try:
        ZoneInfo(str(raw["timezone"]))
    except Exception:
        raise ConfigError("config %s: timezone %r is not a known IANA timezone such as America/Chicago "
                          "(on Windows, install the tzdata package)" % (p, raw["timezone"])) from None
    cfg = copy.deepcopy(DEFAULTS)
    cfg.update(raw)
    for k in PATH_KEYS:
        if cfg.get(k):
            cfg[k] = expand(cfg[k])
    if isinstance(cfg.get("sources"), dict):
        for conf in cfg["sources"].values():
            for k in ("path", "folder"):
                if isinstance(conf, dict) and conf.get(k):
                    conf[k] = expand(conf[k])
    return cfg


def state_dir(cfg: dict) -> Path:
    return Path(cfg["state_dir"]) if cfg.get("state_dir") else Path.home() / ".manifold"


def tz(cfg: dict | None = None) -> ZoneInfo:
    return ZoneInfo(str((cfg if cfg is not None else load_config())["timezone"]))


def tz_suffix(cfg: dict | None = None) -> str:
    label = str((cfg if cfg is not None else load_config()).get("timezone_label") or "").strip()
    return " " + label if label else ""


def text(cfg: dict, name: str) -> str:
    template = (cfg.get("texts") or {}).get(name) or DEFAULT_TEXTS[name]
    if "{page_types}" in template:
        names = manifold_declare.page_types(cfg)
        template = template.replace("{page_types}", ", ".join(names[:-1]) + " and " + names[-1])
    return (template.replace("{owner_name}", str(cfg["owner_name"]))
                    .replace("{org_name}", str(cfg.get("org_name") or DEFAULTS["org_name"])))


def store_list(cfg: dict) -> list:
    """[(label, folder)] for every transcript store. A bare path gets the label "default"."""
    out = []
    for s in cfg.get("stores") or []:
        if isinstance(s, dict):
            out.append((str(s.get("label") or "default"), Path(expand(s["path"]))))
        else:
            out.append(("default", Path(expand(s))))
    return out


def summarizer_excludes(cfg: dict) -> list:
    """Project-folder fragments to leave alone: the configured list plus the summarizer's own work folder."""
    own = re.sub(r"[^A-Za-z0-9]", "-", str(state_dir(cfg) / "work"))
    return list(cfg.get("exclude_projects_containing") or []) + [own]


def apply_cli_config(argv: list) -> list:
    """Honor `--config PATH` (or --config=PATH) by setting MANIFOLD_CONFIG; return argv without it."""
    out, i = [], 0
    while i < len(argv):
        a = argv[i]
        if a == "--config" and i + 1 < len(argv):
            os.environ["MANIFOLD_CONFIG"] = argv[i + 1]
            i += 2
            continue
        if a.startswith("--config="):
            os.environ["MANIFOLD_CONFIG"] = a.split("=", 1)[1]
            i += 1
            continue
        out.append(a)
        i += 1
    return out
