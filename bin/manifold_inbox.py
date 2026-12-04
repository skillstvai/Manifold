"""Manifold inbox: one small finding file per fact, written by every surface."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from manifold_pages import redact_text, slugify, tz, tz_suffix
from manifold_trust import level_of

SURFACES = ("claude-code", "cowork", "chat", "claude-ai", "routine", "nightly", "seed", "import")


@dataclass
class Finding:
    path: str
    page: str
    customer: str
    surface: str
    source: str
    created: str
    title: str
    text: str
    status: str = "unverified"
    based_on: str = ""
    cross_customer: bool = False
    creates: str = ""           # set by the merge: the curated declared type this finding's missing page becomes


def normalize_page_id(raw: str) -> str:
    s = (raw or "").strip().replace("\\", "/")
    parts = [p for p in s.split("/") if p not in ("", ".")]
    if parts and parts[0].lower() == "brain":
        parts = parts[1:]
    if not parts or ".." in parts:
        return "new"
    pid = "/".join(parts)
    if not pid.lower().endswith(".md"):
        pid += ".md"
    return pid


def _one_line(s: str, cap: int | None = None) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s[:cap] if cap else s


def finding_level(raw) -> str:
    """A finding is unverified or an external lead. Only a person's review makes anything verified."""
    return "external lead" if level_of(raw) == "external lead" else "unverified"


def write_finding(root: Path, *, text: str, source: str, page: str = "new", customer: str = "_general",
                  surface: str = "claude-code", title: str | None = None, now: datetime | None = None,
                  level: str = "unverified", based_on: str | None = None, cross_customer: bool = False) -> Path:
    zone = tz()
    now = (now or datetime.now(zone)).astimezone(zone)
    text, source = redact_text(text), redact_text(source)
    customer, page, surface = _one_line(customer) or "_general", _one_line(page) or "new", _one_line(surface) or "claude-code"
    title = redact_text(_one_line(title or text.strip().split("\n", 1)[0], 80)) or "finding"
    inbox = Path(root) / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    base = f"{now.strftime('%Y-%m-%d-%H%M%S')}-{surface}-{slugify(title, 40)}"
    path = inbox / f"{base}.md"
    n = 2
    while path.exists():
        path = inbox / f"{base}-{n}.md"
        n += 1
    extra = ""
    if _one_line(based_on or ""):
        extra += f"based_on: {_one_line(based_on, 40)}\n"
    if cross_customer:
        extra += "cross_customer: deliberate\n"
    body = (
        f"---\ntype: inbox-finding\nstatus: {finding_level(level)}\n"
        f"page: {page}\ncustomer: {customer}\nsurface: {surface}\n"
        f"source: {_one_line(source)}\ncreated: {now.strftime('%Y-%m-%d %H:%M')}{tz_suffix()}\n{extra}---\n\n"
        f"# {title}\n\n{text.strip()}\n"
    )
    tmp = path.with_suffix(".md.tmp")
    tmp.write_text(body, encoding="utf-8")
    os.replace(tmp, path)
    return path


def _decode(b: bytes) -> str:
    if b.startswith((b"\xff\xfe", b"\xfe\xff")):
        return b.decode("utf-16", errors="replace")
    try:
        return b.decode("utf-8-sig")
    except UnicodeDecodeError:
        return b.decode("cp1252", errors="replace")


def _unquote(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1].strip()
    return v


def read_finding(path: Path, root: Path) -> Finding:
    path = Path(path)
    raw = _decode(path.read_bytes()).replace("\r\n", "\n")
    fm: dict = {}
    body = raw
    if raw.startswith("---"):
        end = raw.find("\n---", 3)
        if end != -1:
            for line in raw[3:end].split("\n"):
                if ":" in line:
                    k, v = line.split(":", 1)
                    fm[k.strip().lower()] = _unquote(v)
            body = raw[end + 4:]
    body = body.strip("\n")
    title = ""
    m = re.search(r"^# (.+)$", body, re.M)
    if m:
        title = m.group(1).strip()
        text = (body[:m.start()] + body[m.end():]).strip("\n")
    else:
        text = body
        for line in body.split("\n"):
            if line.strip():
                title = _one_line(line, 80)
                break
    try:
        rel = path.resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        rel = path.name
    return Finding(
        path=rel,
        page=normalize_page_id(fm.get("page", "")),
        customer=fm.get("customer") or "_general",
        surface=fm.get("surface") or "unknown",
        source=fm.get("source", ""),
        created=fm.get("created", ""),
        title=title,
        text=text,
        status=finding_level(fm.get("status")),
        based_on=_one_line(fm.get("based_on", "")),
        cross_customer=fm.get("cross_customer", "").strip().lower() in ("deliberate", "true", "yes"),
    )


def list_inbox(root: Path) -> list:
    inbox = Path(root) / "inbox"
    if not inbox.is_dir():
        return []
    out = []
    for p in sorted(inbox.glob("*.md")):
        if p.name.lower() == "readme.md":
            continue
        try:
            out.append(read_finding(p, root))
        except Exception:
            continue
    return out


def pending_for(root: Path, page_id: str) -> list:
    pid = normalize_page_id(page_id)
    return [f for f in list_inbox(root) if f.page == pid]
