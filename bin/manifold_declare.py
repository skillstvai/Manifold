"""Declared sources and types: what the config's `sources` and `types` keys mean.

A source names a data file. A type with a `source` is generated: its pages are rewritten from that source's
rows. A type without one is curated: its pages are written by hand and grown from inbox findings.
Offering and problem are declarations like any other; they ship here as defaults, and an instance may
override either one or remove it (set it to null).

declared(cfg) reads a config and returns the sources and types that hold up, with a reason for each one that
does not. It reads nothing but the config, and it never raises on a bad declaration.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field

BUILTIN_TYPES = ("customer", "engagement", "person", "person-private", "pattern", "note", "document",
                 "claude-code-session", "inbox-finding", "morning-note")
BUILTIN_FOLDERS = ("customers", "engagements", "people", "people-private", "patterns", "notes", "documents",
                   "sessions", "inbox", "ops", "private", "_import", "_archive")
# The built-in types a search can be narrowed to, in the order they are listed to a model.
SEARCHABLE_BUILTINS = ("customer", "engagement", "person", "pattern", "document", "note")

SOURCE_KEYS = {"xlsx-sheet": ("kind", "path"),
               "json-files": ("kind", "folder", "pattern", "records", "stale_days"),
               "csv": ("kind", "path")}
SOURCE_REQUIRED = {"xlsx-sheet": ("path",), "json-files": ("folder",), "csv": ("path",)}
TOMBSTONE_DEFAULT = {"xlsx-sheet": True, "csv": True, "json-files": False}

GENERATED_KEYS = ("source", "sheet", "folder", "id", "title", "aliases", "fields", "links", "customer_field",
                  "tombstone", "embed", "review_fields", "front_matter", "verified_when", "title_from_id",
                  "boilerplate", "named_by")
CURATED_KEYS = ("folder", "scope")
EMBED_KEYS = ("source", "sheet", "id", "show", "label")
# Front-matter keys the generator writes itself; `front_matter` may not name them.
OWN_FRONT_MATTER = ("type", "status", "customer", "generated", "aliases", "source_as_of", "updated", "last_active",
                    "tombstoned")

_NAME = re.compile(r"[a-z][a-z0-9-]*")
_FOLDER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9 _-]*[A-Za-z0-9_-])?")
# Windows refuses these as names (manifold_pages.RESERVED lists the same set; it cannot be imported from here).
_DEVICE = {"CON", "PRN", "AUX", "NUL"} | {"COM%d" % i for i in range(1, 10)} | {"LPT%d" % i for i in range(1, 10)}

_LINKS = {"starts_with": "offering", "leads_to": "offering", "pairs_with": "offering", "components": "offering",
          "start_offer_ids": "offering", "scale_offer_ids": "offering", "problem_ids": "problem"}
_SHARED = {"links": _LINKS,
           "embed": {"proof_ids": {"sheet": "Proof", "id": "proof_id", "show": "statement", "label": "proof"}},
           "review_fields": ["status", "last_validated", "validated_by", "open_issues"],
           "front_matter": {"group": "group", "review_status": "status"},
           "verified_when": {"field": "status", "value": "reviewed"},
           "boilerplate": "catalog_boilerplate"}
DEFAULT_TYPES = {
    "offering": {"source": "catalog", "sheet": "Offers", "folder": "offerings", "id": "offer_id", "title": "name",
                 "aliases": ["name", "short_name"], **_SHARED, "named_by": ["offers"]},
    "problem": {"source": "catalog", "sheet": "Problems", "folder": "problems", "id": "problem_id",
                "title_from_id": True, "aliases": ["problem_id"], **_SHARED},
}
LEGACY_SOURCE = "catalog"
# The parts of catalog_map that still mean something, and where each one goes in the two default declarations.
_MAP_SHEETS = ("offers", "problems", "proof")
_MAP_COLUMNS = ("offer_id", "problem_id", "proof_id", "name", "short_name", "group", "status", "proof_ids",
                "statement")
_MAP_LISTS = ("offer_links", "problem_links", "review_fields")
LEGACY_NOTICE = ("catalog_path and catalog_map are read as the source \"catalog\" and the offering and problem "
                 "types; they are removed in v1.3.0 (docs/setup.md, \"Moving from catalog_map\")")


@dataclass
class Declared:
    sources: dict = field(default_factory=dict)     # name -> source config, for the sources that hold up
    types: dict = field(default_factory=dict)       # name -> declaration, with "kind" and "active" added
    problems: list = field(default_factory=list)    # one line per refused source or type, with the reason
    notices: list = field(default_factory=list)     # one line per thing translated or ignored from the old keys

    def generated(self) -> list:
        """[(name, declaration)] for the generated types whose source is declared."""
        return [(n, t) for n, t in self.types.items() if t["kind"] == "generated" and t["active"]]

    def curated(self) -> list:
        return [(n, t) for n, t in self.types.items() if t["kind"] == "curated"]


def _strs(value) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v for v in value)


def translate_catalog_map(cmap) -> tuple:
    """(the default offering and problem declarations with catalog_map laid over them, notices)."""
    types, notices = copy.deepcopy(DEFAULT_TYPES), []
    if not isinstance(cmap, dict):
        return types, ["catalog_map is not an object and is ignored"] if cmap else []
    sheets = dict(zip(_MAP_SHEETS, ("Offers", "Problems", "Proof")))
    col = {c: c for c in _MAP_COLUMNS}
    lists = {"offer_links": [k for k, v in _LINKS.items() if v == "offering"],
             "problem_links": [k for k, v in _LINKS.items() if v == "problem"],
             "review_fields": list(_SHARED["review_fields"])}
    for key, value in cmap.items():
        if key in ("sheets", "columns") and isinstance(value, dict):
            known, into = (_MAP_SHEETS, sheets) if key == "sheets" else (_MAP_COLUMNS, col)
            for k, v in value.items():
                if k in known:
                    into[k] = str(v)
                else:
                    notices.append("catalog_map.%s.%s is not read in v1.2 and is ignored" % (key, k))
        elif key in _MAP_LISTS and isinstance(value, list):
            lists[key] = [str(v) for v in value]
        else:
            notices.append("catalog_map.%s is not read in v1.2 and is ignored" % key)
    links = {**{f: "offering" for f in lists["offer_links"]}, **{f: "problem" for f in lists["problem_links"]}}
    shared = {"links": links,
              "embed": {col["proof_ids"]: {"sheet": sheets["proof"], "id": col["proof_id"], "show": col["statement"],
                                           "label": "proof"}},
              "review_fields": lists["review_fields"],
              "front_matter": {col["group"]: col["group"], "review_status": col["status"]},
              "verified_when": {"field": col["status"], "value": "reviewed"}}
    types["offering"].update(copy.deepcopy(shared), sheet=sheets["offers"], id=col["offer_id"], title=col["name"],
                             aliases=[col["name"], col["short_name"]])
    types["problem"].update(copy.deepcopy(shared), sheet=sheets["problems"], id=col["problem_id"],
                            aliases=[col["problem_id"]])
    return types, notices


def _check_source(name, conf) -> str:
    """Why this source is refused, or an empty string."""
    if not isinstance(conf, dict):
        return "it is not an object"
    kind = conf.get("kind")
    if not isinstance(kind, str) or kind not in SOURCE_KEYS:
        return "kind %r is not one of %s" % (kind, ", ".join(SOURCE_KEYS))
    unknown = sorted(set(conf) - set(SOURCE_KEYS[kind]))
    if unknown:
        return "unknown key(s) for a %s source: %s" % (kind, ", ".join(unknown))
    missing = [k for k in SOURCE_REQUIRED[kind] if not str(conf.get(k) or "").strip()]
    if missing:
        return "a %s source needs %s" % (kind, ", ".join(missing))
    days = conf.get("stale_days", 7)
    if isinstance(days, bool) or not isinstance(days, int) or days < 0:
        return "stale_days must be a whole number of days"
    return ""


def _check_embed(embed, t, sources) -> str:
    if not isinstance(embed, dict):
        return "embed must be an object of field to {sheet, id, show}"
    for fname, e in embed.items():
        if not isinstance(e, dict):
            return "embed.%s must be an object" % fname
        unknown = sorted(set(e) - set(EMBED_KEYS))
        if unknown:
            return "embed.%s: unknown key(s) %s" % (fname, ", ".join(unknown))
        if not e.get("id") or not e.get("show"):
            return "embed.%s needs id and show" % fname
        src = e.get("source") or t["source"]
        if not isinstance(src, str):
            return "embed.%s: source must be a source name" % fname
        if src in sources:
            if sources[src]["kind"] == "xlsx-sheet" and not e.get("sheet"):
                return "embed.%s reads a workbook, so it needs a sheet" % fname
        elif e.get("source"):
            return "embed.%s: source %s is not declared" % (fname, src)
    return ""


def _check_type(name, t, sources, is_default) -> str:
    """Why this declaration is refused, or an empty string. Links are checked afterwards, across all types."""
    if not _NAME.fullmatch(name):
        return "a type name is lower-case letters, digits and hyphens, starting with a letter"
    if name in BUILTIN_TYPES:
        return "%s is a built-in type" % name
    if not isinstance(t, dict):
        return "it is not an object"
    generated = "source" in t
    unknown = sorted(set(t) - set(GENERATED_KEYS if generated else CURATED_KEYS))
    if unknown:
        return "unknown key(s) for a %s type: %s" % ("generated" if generated else "curated", ", ".join(unknown))
    folder = t.get("folder")
    if not isinstance(folder, str) or not _FOLDER.fullmatch(folder) or folder.upper() in _DEVICE:
        return "folder must be one folder name (letters, digits, spaces, - and _)"
    if folder.casefold() in BUILTIN_FOLDERS:
        return "folder %s is a built-in folder" % folder
    if not generated:
        if t.get("scope", "general") not in ("general", "customer"):
            return "scope must be general or customer"
        return ""
    src = t["source"]
    if not isinstance(src, str):
        return "source must be the name of a declared source"
    if src not in sources:
        return "" if is_default else "source %s is not declared" % src
    kind = sources[src]["kind"]
    if not isinstance(t.get("id"), str) or not t["id"]:
        return "a generated type needs id, the field that identifies a row"
    if t["id"] in OWN_FRONT_MATTER:
        return "id %s is a front-matter key Manifold writes itself; rename the field in the source" % t["id"]
    if kind == "xlsx-sheet" and not t.get("sheet"):
        return "source %s is a workbook, so the type needs a sheet" % src
    if kind != "xlsx-sheet" and "sheet" in t:
        return "sheet is only for a workbook source; %s is %s" % (src, kind)
    for key in ("title", "customer_field", "boilerplate"):
        if key in t and (not isinstance(t[key], str) or not t[key]):
            return "%s must be a field name" % key if key != "boilerplate" else "boilerplate must be text"
    for key in ("aliases", "fields", "review_fields", "named_by"):
        if key in t and not _strs(t[key]):
            return "%s must be a list of names" % key
    if "title_from_id" in t and not isinstance(t["title_from_id"], bool):
        return "title_from_id must be true or false"
    if "tombstone" in t and t["tombstone"] not in ("on", "off", True, False):
        return "tombstone must be on or off"
    links = t.get("links", {})
    if not isinstance(links, dict) or not all(isinstance(v, str) for v in links.values()):
        return "links must be an object of field to type name"
    fm = t.get("front_matter", {})
    if isinstance(fm, list):
        fm = {k: k for k in fm} if _strs(fm) else None
    if not isinstance(fm, dict) or not all(isinstance(v, str) and v for v in fm.values()):
        return "front_matter must be a list of fields, or an object of front-matter key to field"
    taken = sorted(k for k in fm if k in OWN_FRONT_MATTER or k == t["id"])
    if taken:
        return "front_matter may not use the key(s) %s" % ", ".join(taken)
    when = t.get("verified_when")
    if when is not None and not (isinstance(when, dict) and set(when) == {"field", "value"}):
        return "verified_when must be an object with field and value"
    if "embed" in t:
        return _check_embed(t["embed"], t, sources)
    return ""


def declared(cfg: dict) -> Declared:
    out = Declared()
    raw_sources = cfg.get("sources") or {}
    if not isinstance(raw_sources, dict):
        out.problems.append("sources is not an object")
        raw_sources = {}
    for name, conf in raw_sources.items():
        try:
            why = _check_source(name, conf)
        except Exception as e:
            why = "%s: %s" % (type(e).__name__, e)
        if why:
            out.problems.append("source %s: %s" % (name, why))
        else:
            out.sources[name] = dict(conf)

    defaults, legacy = copy.deepcopy(DEFAULT_TYPES), False
    if cfg.get("catalog_map"):
        defaults, notes = translate_catalog_map(cfg["catalog_map"])
        out.notices += notes
        legacy = True
    if cfg.get("catalog_path"):
        legacy = True
        if LEGACY_SOURCE in raw_sources:
            out.notices.append("catalog_path is ignored: a source named %s is declared" % LEGACY_SOURCE)
        else:
            out.sources[LEGACY_SOURCE] = {"kind": "xlsx-sheet", "path": str(cfg["catalog_path"])}
    if legacy:
        out.notices.insert(0, LEGACY_NOTICE)

    raw_types = cfg.get("types") or {}
    if not isinstance(raw_types, dict):
        out.problems.append("types is not an object")
        raw_types = {}
    merged = {n: (t, True) for n, t in defaults.items()}
    for name, t in raw_types.items():
        if t is None:
            merged.pop(name, None)              # null removes a default declaration
        else:
            merged[name] = (t, False)

    good = {}
    for name, (t, is_default) in merged.items():
        try:
            why = _check_type(name, t, out.sources, is_default)
        except Exception as e:
            why = "%s: %s" % (type(e).__name__, e)
        if why:
            out.problems.append("type %s: %s" % (name, why))
            continue
        d = copy.deepcopy(t)
        d["kind"] = "generated" if "source" in d else "curated"
        if d["kind"] == "curated":
            d.setdefault("scope", "general")
            d["active"] = True
        else:
            d["active"] = d["source"] in out.sources
            if d["active"]:
                d["tombstone"] = (d["tombstone"] in ("on", True) if "tombstone" in d
                                  else TOMBSTONE_DEFAULT[out.sources[d["source"]]["kind"]])
            if isinstance(d.get("front_matter"), list):
                d["front_matter"] = {k: k for k in d["front_matter"]}
        good[name] = d

    by_folder: dict = {}
    for name, d in good.items():
        by_folder.setdefault(d["folder"].casefold(), []).append(name)
    for names in by_folder.values():
        if len(names) > 1:
            for name in names:
                out.problems.append("type %s: folder %s is also the folder of %s"
                                    % (name, good[name]["folder"], ", ".join(n for n in names if n != name)))
                del good[name]
    while True:                                  # a refused type takes the types that link to it with it
        bad = {}
        for name, d in good.items():
            for fname, target in list((d.get("links") or {}).items()):
                if target in good and good[target].get("scope") != "customer":
                    continue
                if merged[name][1]:              # a default declaration just loses the link; the field stays text
                    del d["links"][fname]
                elif target not in good:
                    bad[name] = "links.%s names %s, which is not a declared type" % (fname, target)
                else:
                    bad[name] = "links.%s names %s, a customer-scoped type, which has no one page per id" % (fname, target)
        if not bad:
            break
        for name, why in bad.items():
            out.problems.append("type %s: %s" % (name, why))
            del good[name]
    out.types = good
    return out


def page_types(cfg: dict) -> list:
    """The page types a search can be narrowed to: the built-in ones, then the declared ones."""
    return list(SEARCHABLE_BUILTINS) + list(declared(cfg).types)
