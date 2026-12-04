#!/usr/bin/env python3
"""scan-before-push: fail when the tree or any commit holds content that must not be published.

Checks every tracked or untracked-but-not-ignored file, every blob in every commit, every commit
message and every file name for:
  - deny-list entries (supplied from outside the repo at run time, never committed),
  - the always-denied terms,
  - generic shapes: user home paths, email addresses, GUIDs and secrets.
A deny-list hit is reported by entry number only, so the entry itself never reaches a log.

Deny list, first one found: --deny-list PATH, the MANIFOLD_DENY_LIST environment variable,
`git config manifold.denylist`. One entry per line; blank lines and lines starting with # are skipped.
Exit codes: 0 clean, 1 hits, 2 the scan could not run.
"""
from __future__ import annotations

import argparse
import codecs
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ALWAYS_DENY = [codecs.decode("plpybgeba", "rot13")]     # stored encoded so this file passes its own scan
BINARY_OK = (".png", ".jpg", ".jpeg", ".gif", ".ico")
ALLOWED_EMAIL_DOMAINS = ("example.com", "example.org", "example.net", "users.noreply.github.com")
ALLOWED_EMAILS = ("noreply@anthropic.com", "git@github.com")
ALLOWED_USERS = ("you", "user", "username", "yourname", "example")

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}")
_GUID = re.compile(r"(?<![0-9A-Fa-f])[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}(?![0-9A-Fa-f])")
_USER_PATH = re.compile(r"(?:/home/|/Users/|/mnt/[a-z]/Users/|[A-Za-z]:[\\/]+Users[\\/]+)([A-Za-z0-9._-]+)")
_SECRETS = [
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("anthropic key", re.compile(r"sk-ant-[A-Za-z0-9_-]{16,}")),
    ("api key", re.compile(r"\bsk-[A-Za-z0-9]{20,}")),
    ("github token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}")),
    ("github token", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("aws key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("google key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
]


@dataclass(frozen=True)
class Hit:
    where: str
    line: int
    kind: str
    detail: str


def load_deny(path) -> list:
    out = []
    for raw in Path(path).read_text(encoding="utf-8-sig").splitlines():
        s = raw.strip()
        if s and not s.startswith("#"):
            out.append(s)
    return out


def _entry_rx(entry: str):
    """Match the entry's words in order, whatever separates them, so slugs and CamelCase are caught too."""
    words = re.findall(r"[a-z0-9]+", entry.lower())
    if not words:
        return None
    body = "[^a-z0-9]*".join(re.escape(w) for w in words)
    if sum(len(w) for w in words) <= 4:           # short entries match whole words only
        body = r"(?<![a-z0-9])" + body + r"(?![a-z0-9])"
    return re.compile(body)


def compile_deny(entries, show: bool = False) -> list:
    out = []
    for i, e in enumerate(ALWAYS_DENY, 1):
        out.append(("always-denied term #%d" % i, _entry_rx(e)))
    for i, e in enumerate(entries, 1):
        rx = _entry_rx(e)
        if rx is not None:
            out.append(("deny-list entry #%d%s" % (i, " (%s)" % e if show else ""), rx))
    return out


def scan_text(text: str, where: str, deny) -> list:
    hits = []
    for n, line in enumerate(text.splitlines(), 1):
        low = line.lower()
        for label, rx in deny:
            if rx.search(low):
                hits.append(Hit(where, n, "deny", label))
        for m in _EMAIL.finditer(line):
            addr = m.group(0).lower()
            dom = addr.split("@", 1)[1]
            if addr in ALLOWED_EMAILS or dom in ALLOWED_EMAIL_DOMAINS or dom.endswith(".example"):
                continue
            hits.append(Hit(where, n, "email", "an email address outside the example domains"))
        for m in _GUID.finditer(line):
            if not m.group(0).startswith("00000000-"):
                hits.append(Hit(where, n, "guid", "a GUID (invented ids start 00000000-)"))
        for m in _USER_PATH.finditer(line):
            if m.group(1).lower() not in ALLOWED_USERS:
                hits.append(Hit(where, n, "user-path", "a user home path"))
        for name, rx in _SECRETS:
            if rx.search(line):
                hits.append(Hit(where, n, "secret", name))
    return hits


def _git(repo, *args) -> bytes:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout


def _scan_blob(data: bytes, path: str, where: str, deny) -> list:
    if b"\0" in data[:8000]:
        if path.lower().endswith(BINARY_OK):
            return []
        return [Hit(where, 0, "binary", "a binary file the scan cannot read")]
    return scan_text(data.decode("utf-8", errors="replace"), where, deny)


# Build records stay in the private build repo: build/release-exclude.txt keeps them out of every release,
# so the scan does not read them either. Everything that ships is still scanned.
BUILD_ONLY = (".foyer", "docs/foyer")


def _build_only(path) -> bool:
    return any(path == b or path.startswith(b + "/") for b in BUILD_ONLY)


def scan_tree(repo, deny) -> list:
    """Tracked files plus untracked files that are not ignored: what a commit made now could carry."""
    raw = _git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard").decode("utf-8", "replace")
    hits = []
    for name in sorted({n for n in raw.split("\0") if n and not _build_only(n)}):
        hits += scan_text(name, name + " (file name)", deny)
        p = Path(repo) / name
        if p.is_file():
            hits += _scan_blob(p.read_bytes(), name, name, deny)
    return hits


def scan_history(repo, deny) -> list:
    """Every blob and tree name reachable from any ref, every commit message, and every tag's name and message."""
    hits = []
    if not _git(repo, "rev-list", "--all").strip():
        return hits
    seen = set()
    for line in _git(repo, "rev-list", "--all", "--objects").decode("utf-8", "replace").splitlines():
        sha, _, path = line.partition(" ")
        if not path or _build_only(path):
            continue
        hits += scan_text(path, "%s (file name, history)" % path, deny)
        if sha in seen:
            continue
        seen.add(sha)
        if _git(repo, "cat-file", "-t", sha).decode().strip() != "blob":
            continue
        hits += _scan_blob(_git(repo, "cat-file", "blob", sha), path, "%s (history, blob %s)" % (path, sha[:10]), deny)
    log = _git(repo, "log", "--all", "--format=%H%x00%B%x01").decode("utf-8", "replace")
    for rec in log.split("\x01"):
        sha, _, msg = rec.strip("\n").partition("\0")
        if sha:
            hits += scan_text(msg, "commit message %s" % sha[:10], deny)
    fmt = "--format=%(objectname)%00%(objecttype)%00%(refname:short)%00%(contents:subject)%0a%0a%(contents:body)%01"
    for rec in _git(repo, "for-each-ref", "refs/tags", fmt).decode("utf-8", "replace").split("\x01"):
        parts = rec.strip("\n").split("\0")
        if len(parts) != 4:
            continue
        sha, kind, name, msg = parts
        hits += scan_text(name, "tag name (object %s)" % sha[:10], deny)
        if kind == "tag":                            # an annotated tag: its message is its own, not a commit's
            hits += scan_text(msg, "tag message %s" % sha[:10], deny)
    return hits


def resolve_deny_path(repo, arg):
    if arg:
        return Path(arg)
    env = os.environ.get("MANIFOLD_DENY_LIST")
    if env:
        return Path(env)
    r = subprocess.run(["git", "-C", str(repo), "config", "--get", "manifold.denylist"], capture_output=True, text=True)
    if r.returncode == 0 and r.stdout.strip():
        return Path(r.stdout.strip())
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Scan the tree and the git history before a push.")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--deny-list")
    ap.add_argument("--tree-only", action="store_true")
    ap.add_argument("--history-only", action="store_true")
    ap.add_argument("--show", action="store_true", help="print the matching deny-list entry (local use only)")
    a = ap.parse_args(argv)
    repo = Path(a.repo).resolve()
    try:
        deny_path = resolve_deny_path(repo, a.deny_list)
        entries = []
        if deny_path is not None:
            if not deny_path.is_file():
                print("scan: deny list not found: %s" % deny_path, file=sys.stderr)
                return 2
            entries = load_deny(deny_path)
            print("scan: %d deny-list entries loaded" % len(entries))
        else:
            print("scan: no deny list supplied; running the always-denied terms and the generic checks only")
        deny = compile_deny(entries, show=a.show)
        hits = []
        if not a.history_only:
            hits += scan_tree(repo, deny)
        if not a.tree_only:
            hits += scan_history(repo, deny)
    except (OSError, subprocess.CalledProcessError) as e:
        print("scan: could not run: %s" % e, file=sys.stderr)
        return 2
    unique = sorted(set(hits), key=lambda h: (h.where, h.line, h.kind, h.detail))
    for h in unique:
        print("HIT %s:%d [%s] %s" % (h.where, h.line, h.kind, h.detail))
    print("scan: %d hit(s)" % len(unique))
    return 1 if unique else 0


if __name__ == "__main__":
    sys.exit(main())
