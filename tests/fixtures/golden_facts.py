"""The facts of a generated page, with its layout left out: what the golden test compares.

A generated page's Current truth is a few "### " sections. The last one lists the pages that link to it; the
others hold "**field:** value" blocks. Which section a field sits in is layout, so it is not recorded.
"""
import re

from manifold_pages import parse_page

# The inputs both builds share: build/make_golden.py (v1.1.3) and tests/test_golden.py (this release).
WORKBOOK_TIME = 1768219200          # 2026-01-12 12:00 UTC, set as the example catalog's modified time
ENGAGEMENT_PAGE = "customers/Contoso Ltd/engagements/intranet-refresh.md"
ENGAGEMENT = ("---\ntype: engagement\nstatus: unverified\ncustomer: Contoso Ltd\noffers: [starter-review]\n"
              "hours: 120\n---\n\n# Contoso Ltd intranet refresh\n\n## Current truth\n- Stage: delivered\n\n"
              "<!-- timeline -->\n## Timeline\nAppend-only. Newest entry on top.\n")


def facts(text: str) -> dict:
    page = parse_page(text)
    sections = re.split(r"(?m)^### .*$", page.truth)
    fields = {}
    for body in sections[1:-1]:
        for block in body.strip("\n").split("\n\n"):
            m = re.match(r"\*\*(.+?):\*\*(.*)", block, re.S)
            if m:
                fields[m.group(1)] = "\n".join(ln.strip() for ln in m.group(2).strip().split("\n"))
    backlinks = [ln for ln in sections[-1].strip("\n").split("\n") if ln.startswith("- ")] if len(sections) > 1 else []
    return {"title": page.title, "fm": dict(page.fm), "fields": fields, "backlinks": backlinks,
            "timeline": list(page.timeline)}
