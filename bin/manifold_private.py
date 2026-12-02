"""Rapport notes live outside the shared Manifold library, in a private folder.

A person page in Manifold keeps a one-line pointer where the `## Rapport notes` section used to be.
The notes themselves go to <private_dir>/people-private/<slug>.md, which is not part of the shared site.
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from manifold_pages import load_config  # noqa: E402
import manifold_config  # noqa: E402

HEADING = "## Rapport notes"
POINTER = "Kept privately, outside Manifold."
TIMELINE_MARK = "<!-- timeline -->"


def private_dir(cfg: dict | None = None) -> Path:
    cfg = cfg if cfg is not None else load_config()
    p = cfg.get("private_dir")
    return Path(p) if p else manifold_config.state_dir(cfg) / "private"


def private_path(pdir: Path, slug: str) -> Path:
    return Path(pdir) / "people-private" / f"{slug}.md"


def split_rapport(text: str) -> tuple[str, str | None]:
    """Return (public text with the section replaced by a pointer, rapport body or None)."""
    text = text.replace("\r\n", "\n")
    start = text.find("\n" + HEADING + "\n")
    if start == -1:
        return text, None
    body_start = start + len(HEADING) + 2
    end = text.find(TIMELINE_MARK, body_start)
    if end == -1:
        end = len(text)
    body = text[body_start:end].replace(POINTER, "").strip("\n")
    if not body.strip():
        return text, None
    public = text[:start] + "\n" + HEADING + "\n" + POINTER + "\n\n" + text[end:]
    public = re.sub(r"^rapport: true$", "rapport: private", public, count=1, flags=re.M)
    return public, body


def render_private(slug: str, name: str, body: str) -> str:
    return (f"---\ntype: person-private\nperson: people/{slug}.md\n---\n\n# {name}: rapport notes\n\n{body}\n")


def write_rapport(pdir: Path, slug: str, name: str, body: str) -> Path:
    dest = private_path(pdir, slug)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        old = dest.read_text(encoding="utf-8")
        if body.strip() in old:
            return dest
        dest.write_text(old.rstrip("\n") + "\n\n" + body + "\n", encoding="utf-8")
        return dest
    dest.write_text(render_private(slug, name, body), encoding="utf-8")
    return dest


def fence_people(root: Path, pdir: Path) -> dict:
    """Move every rapport section out of root/people into pdir. Idempotent. Private copy is verified before the public edit."""
    report = {"moved": [], "already": [], "no_section": []}
    for f in sorted((Path(root) / "people").glob("*.md")):
        text = f.read_text(encoding="utf-8")
        public, body = split_rapport(text)
        if body is None:
            report["already" if POINTER in text else "no_section"].append(f.name)
            continue
        m = re.search(r"^# (.+)$", text, re.M)
        name = m.group(1).strip() if m else f.stem
        dest = write_rapport(pdir, f.stem, name, body)
        if body.strip() not in dest.read_text(encoding="utf-8"):
            raise RuntimeError(f"private copy of {f.name} did not verify; public page left unchanged")
        f.write_text(public, encoding="utf-8")
        report["moved"].append(f.name)
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true")
    a = ap.parse_args(manifold_config.apply_cli_config(list(sys.argv[1:] if argv is None else argv)))
    cfg = load_config()
    if not a.run:
        ap.print_help()
        return 1
    rep = fence_people(Path(cfg["brain_dir"]), private_dir(cfg))
    for k, v in rep.items():
        print(f"{k}: {len(v)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
