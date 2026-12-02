"""[[wikilinks]] between pages.

A link names a page by its id: [[people/jordan-lee]], [[customers/Contoso Ltd/customer.md]], or with a label,
[[people/jordan-lee|Jordan]]. The ".md" may be left off. Links inside code are not links.
Links cross customers freely; nothing here holds or blocks anything.
"""
from __future__ import annotations

import re

_FENCE = re.compile(r"```.*?```", re.S)
_CODE = re.compile(r"`[^`\n]*`")
_LINK = re.compile(r"\[\[([^\[\]\|\n]+)(?:\|[^\[\]\n]*)?\]\]")


def normalize_target(raw: str) -> str:
    """The page id a link names, casefolded for matching: forward slashes, no leading "brain/", ".md" added.
    Empty when the text names nothing inside the library."""
    s = str(raw or "").strip().replace("\\", "/")
    parts = [p.strip() for p in s.split("/") if p.strip() not in ("", ".")]
    if parts and parts[0].lower() == "brain":
        parts = parts[1:]
    if not parts or ".." in parts:
        return ""
    pid = "/".join(parts)
    if not pid.lower().endswith(".md"):
        pid += ".md"
    return pid.casefold()


def extract_links(body: str) -> list:
    """Every distinct link target in a page body, in the order written."""
    text = _CODE.sub(" ", _FENCE.sub(" ", body or ""))
    out = []
    for m in _LINK.finditer(text):
        t = normalize_target(m.group(1))
        if t and t not in out:
            out.append(t)
    return out
