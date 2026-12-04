"""Manifold page format, settings, and path rules."""
from __future__ import annotations

import hashlib
import importlib.util
import re
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from manifold_config import ConfigError, load_config, tz, tz_suffix  # noqa: F401  (re-exported for callers and tests)

TIMELINE_MARKER = "<!-- timeline -->"
TIMELINE_HEADER = "## Timeline\nAppend-only. Newest entry on top."
FM_FIRST = ("type", "status", "customer")
RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}


_REDACT = None


def redact_text(text: str) -> str:
    """Scrub secrets with the same redact() Brain Sync uses. Fails closed if it cannot be loaded."""
    global _REDACT
    if _REDACT is None:
        spec = importlib.util.spec_from_file_location("brain_sync_redact", str(Path(__file__).resolve().parent / "brain-sync.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _REDACT = mod.redact
    return _REDACT(text)[0]


def now_local() -> datetime:
    return datetime.now(tz())


def safe_segment(name: str) -> str:
    s = re.sub(r'[\\/:*?"<>|#%]', " ", name)
    s = re.sub(r"\s+", " ", s).strip()
    s = s[:80].rstrip(". ")
    s = s.strip()
    if not s:
        return "unnamed"
    if s.split(".")[0].upper() in RESERVED:
        s += "_"
    return s


def slugify(text: str, max_len: int = 60) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    t = t.lower().replace("'", "").replace("’", "")
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    t = t[:max_len].strip("-")
    return t or "untitled"


def person_slug(full_name: str) -> str:
    return slugify(full_name)


def page_path(page_type: str, key: str, customer: str | None = None, types: dict | None = None) -> str:
    """Where a page of this type lives. A declared type's home folder comes from its declaration: pass the
    declared types as `types`, or leave it out and they are read from the config."""
    if page_type == "customer":
        return f"customers/{safe_segment(key)}/customer.md"
    if page_type == "engagement":
        if not customer:
            raise ValueError("engagement pages need a customer")
        return f"customers/{safe_segment(customer)}/engagements/{slugify(key)}.md"
    homes = {"person": "people", "pattern": "patterns", "document": "documents"}
    if page_type in homes:
        return f"{homes[page_type]}/{slugify(key)}.md"
    if types is None:
        import manifold_declare
        types = manifold_declare.declared(load_config()).types
    declaration = types.get(page_type)
    if declaration is None:
        raise ValueError(f"unknown page type: {page_type}")
    if declaration.get("scope") == "customer":
        if not customer:
            raise ValueError(f"{page_type} pages need a customer")
        return f"customers/{safe_segment(customer)}/{declaration['folder']}/{slugify(key)}.md"
    return f"{declaration['folder']}/{slugify(key)}.md"


@dataclass
class Page:
    fm: dict = field(default_factory=dict)
    title: str = ""
    truth: str = ""
    timeline: list = field(default_factory=list)
    preamble: str = ""   # free text between the title and "## Current truth"
    rest: str = ""       # anything after the timeline entries (extra sections, notes)


def timeline_entry(when: datetime, text: str, source: str) -> str:
    return f"- {when.strftime('%Y-%m-%d %H:%M')}: {text} (source: {source})"


def add_timeline(page: Page, entry: str) -> Page:
    if entry in page.timeline:
        return page
    return replace(page, timeline=[entry] + list(page.timeline))


def revision(page: Page) -> str:
    """A short hash of the page's Current truth. The timeline is left out, so a merged finding does not change it."""
    truth = "\n".join(ln.rstrip() for ln in page.truth.replace("\r\n", "\n").strip("\n").split("\n"))
    return hashlib.sha256(truth.encode("utf-8")).hexdigest()[:12]


# ---- frontmatter ----

def _q(item: str) -> str:
    return '"' + item.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _quote_item(item: str) -> str:
    item = " ".join(str(item).split("\n"))
    if re.search(r'[,\[\]:#"]', item) or item != item.strip():
        return _q(item)
    return item


def _render_value(v) -> str:
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_quote_item(str(i)) for i in v) + "]"
    s = " ".join(str(v).splitlines()) if str(v) else ""
    if s.startswith(("[", '"')) or (s and s != s.strip()):
        return _q(s)
    return s


def _split_flow(inner: str) -> list:
    items, buf, in_q, i = [], "", False, 0
    while i < len(inner):
        c = inner[i]
        if in_q:
            if c == "\\" and i + 1 < len(inner):
                buf += inner[i + 1]
                i += 2
                continue
            if c == '"':
                in_q = False
            else:
                buf += c
        elif c == '"':
            in_q = True
        elif c == ",":
            items.append(buf.strip())
            buf = ""
        else:
            buf += c
        i += 1
    if buf.strip() or items:
        items.append(buf.strip())
    return [x for x in items if x != ""]


def _parse_value(raw: str):
    raw = raw.strip()
    if raw.startswith("[") and raw.endswith("]"):
        return _split_flow(raw[1:-1])
    if len(raw) >= 2 and raw.startswith('"') and raw.endswith('"'):
        return re.sub(r'\\(.)', r'\1', raw[1:-1])
    return raw


def render_page(page: Page) -> str:
    keys = [k for k in FM_FIRST if k in page.fm] + [k for k in page.fm if k not in FM_FIRST]
    fm = "".join(f"{k}: {_render_value(page.fm[k])}\n" for k in keys)
    pre = f"{page.preamble.strip(chr(10))}\n\n" if page.preamble.strip() else ""
    out = (f"---\n{fm}---\n\n# {page.title}\n\n{pre}## Current truth\n{page.truth.rstrip(chr(10))}\n\n"
           f"{TIMELINE_MARKER}\n{TIMELINE_HEADER}\n")
    if page.timeline:
        out += "\n".join(page.timeline) + "\n"
    if page.rest.strip():
        out += "\n" + page.rest.strip("\n") + "\n"
    return redact_text(out)


def _split_timeline(tl: str):
    """Entries are lines starting '- ', with indented continuation lines. The first other text starts `rest`."""
    entries: list = []
    lines = tl.split("\n")
    for i, ln in enumerate(lines):
        if ln.startswith("- "):
            entries.append(ln)
        elif ln.startswith((" ", "\t")) and ln.strip() and entries:
            entries[-1] += "\n" + ln
        elif ln.strip() == "":
            continue
        else:
            return entries, "\n".join(lines[i:]).strip("\n")
    return entries, ""


def parse_page(text: str) -> Page:
    text = text.lstrip("\ufeff").replace("\r\n", "\n")
    fm: dict = {}
    body = text
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end != -1:
            for line in text[4:end].split("\n"):
                if ":" in line:
                    k, v = line.split(":", 1)
                    fm[k.strip()] = _parse_value(v)
            body = text[end + 4:].lstrip("\n")
    title = ""
    m = re.search(r"^# (.+)$", body, re.M)
    if m:
        title = m.group(1).strip()
        after_title = body[m.end():]
    else:
        after_title = body
    timeline: list = []
    rest = ""
    preamble = ""
    if TIMELINE_MARKER in after_title:
        before, tl = after_title.split(TIMELINE_MARKER, 1)
        hm = re.search(r"^## Current truth[ \t]*\n?", before, re.M)
        if hm:
            preamble = before[:hm.start()].strip("\n")
            truth = before[hm.end():].strip("\n")
        else:
            truth = before.strip("\n")
    else:
        mt = re.search(r"^## Timeline\s*$", after_title, re.M)
        if mt:
            before, tl = after_title[:mt.start()], after_title[mt.start():]
        else:
            before, tl = after_title, ""
        truth = before.strip("\n")
    if tl:
        tl = re.sub(r"^\s*## Timeline\n", "", tl, count=1)
        tl = tl.replace("Append-only. Newest entry on top.", "", 1)
        timeline, rest = _split_timeline(tl)
    return Page(fm=fm, title=title, truth=truth, timeline=timeline, preamble=preamble, rest=rest)
