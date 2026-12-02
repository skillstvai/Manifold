#!/usr/bin/env python3
"""brain-sync: archive Claude Code session transcripts and write one summary page per session.

Runs from a scheduler, never from a hook, and never depends on how a session ended.
A session file is "done" when it has not changed for QUIET minutes.

Per changed, quiet session file:
  1. Archive the raw JSONL as .gz into a private archive folder (not indexed by Copilot).
  2. Parse tolerantly (the transcript format is internal and changes), keep only the conversation.
  3. Redact secrets from the condensed text.
  4. Summarize with `claude -p` (no tools, nothing saved to disk) into the page template.
  5. Write the page to brain_dir/sessions/<Customer or _general>/.

Standard library only. Exits 0 unless the script itself is broken.
"""
import argparse, collections, gzip, json, os, re, shutil, subprocess, sys, time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import manifold_config  # noqa: E402
import manifold_lock  # noqa: E402

STATE = None      # the state folder; set by _bind() from the config
TZ = None
TZ_SUFFIX = ""


def _bind(cfg):
    global STATE, TZ, TZ_SUFFIX, CUSTOMER_RX
    STATE = manifold_config.state_dir(cfg)
    TZ = manifold_config.tz(cfg)
    TZ_SUFFIX = manifold_config.tz_suffix(cfg)
    CUSTOMER_RX = customer_rx(cfg)

# ---------------------------------------------------------------- redaction
REDACTIONS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "[REDACTED:private-key]"),
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]{16,}"), "[REDACTED:anthropic-key]"),
    (re.compile(r"\bsk-[A-Za-z0-9]{20,}"), "[REDACTED:api-key]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"), "[REDACTED:github-token]"),
    (re.compile(r"github_pat_[A-Za-z0-9_]{20,}"), "[REDACTED:github-token]"),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"), "[REDACTED:slack-token]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED:aws-key]"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"), "[REDACTED:google-key]"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"), "[REDACTED:jwt]"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/\-]{20,}=*"), "Bearer [REDACTED:token]"),
    (re.compile(r"(?i)(AccountKey|SharedAccessKey|SharedAccessSignature|client_secret|refresh_token|access_token|id_token)\s*[=:]\s*[^\s;\"',]{8,}"), r"\1=[REDACTED]"),
    (re.compile(r"(?i)\b(sig|sv|se)=[A-Za-z0-9%+/=]{20,}"), r"\1=[REDACTED]"),
    (re.compile(r"(?i)\b(password|passwd|pwd|secret|api[_\-]?key|token)\b(\s*[=:]\s*)['\"]?[^\s'\",;]{6,}"), r"\1\2[REDACTED]"),
    (re.compile(r"(?i)(postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)://[^\s:@/]+:[^\s@/]+@"), r"\1://[REDACTED]@"),
]

def redact(text):
    n = 0
    for rx, rep in REDACTIONS:
        text, k = rx.subn(rep, text)
        n += k
    return text, n

# ---------------------------------------------------------------- parsing
TAG_STRIP = [
    re.compile(r"<system-reminder>.*?</system-reminder>", re.S),
    re.compile(r"<local-command-caveat>.*?</local-command-caveat>", re.S),
    re.compile(r"<local-command-stdout>.*?</local-command-stdout>", re.S),
    re.compile(r"<task-notification>.*?</task-notification>", re.S),
    re.compile(r"<tools-used-before-summary>.*?</tools-used-before-summary>", re.S),
]
CUSTOMER_RX = None      # set by _bind(): matches "<customers folder name>/<customer>" in a path


def customer_rx(cfg):
    root = cfg.get("customers_dir")
    if not root:
        return None
    return re.compile(re.escape(Path(root).name) + r"[/\\]+([^/\\\"'\n]+)")


NOT_CUSTOMERS = {".internal", ".tbd", ""}

def clean_user_text(t):
    for rx in TAG_STRIP:
        t = rx.sub("", t)
    return t.strip()

def tool_target(inp):
    if not isinstance(inp, dict):
        return ""
    for k in ("file_path", "path", "notebook_path", "url", "pattern", "query", "command", "description", "skill"):
        v = inp.get(k)
        if isinstance(v, str) and v:
            return v.replace("\n", " ")[:110]
    return ""

def parse_session(path):
    s = {"sid": path.stem, "turns": 0, "msgs": [], "first_ts": None, "last_ts": None, "title": None,
         "cwds": collections.Counter(), "customers": collections.Counter(), "paths_total": 0, "bad_lines": 0, "files": collections.Counter()}
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                d = json.loads(line)
            except Exception:
                s["bad_lines"] += 1
                continue
            t = d.get("type")
            if t == "custom-title" and d.get("customTitle"):
                s["title"] = d["customTitle"]
            if t not in ("user", "assistant"):
                continue
            if d.get("isSidechain"):
                continue
            ts = d.get("timestamp")
            if ts:
                s["first_ts"] = s["first_ts"] or ts
                s["last_ts"] = ts
            cwd = d.get("cwd")
            if cwd:
                s["cwds"][cwd] += 1
            msg = d.get("message") or {}
            content = msg.get("content")
            if t == "user":
                if d.get("isMeta"):
                    continue
                text = ""
                if isinstance(content, str):
                    text = content
                elif isinstance(content, list):
                    text = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
                text = clean_user_text(text)
                if not text:
                    continue
                s["turns"] += 1
                s["msgs"].append(("user", s["turns"], ts, text))
            else:
                texts, actions = [], []
                if isinstance(content, list):
                    for b in content:
                        if not isinstance(b, dict):
                            continue
                        if b.get("type") == "text" and b.get("text", "").strip():
                            texts.append(b["text"].strip())
                        elif b.get("type") == "tool_use":
                            tgt = tool_target(b.get("input"))
                            actions.append("%s %s" % (b.get("name", "tool"), tgt))
                            blob = json.dumps(b.get("input", "")).replace("\\\\", "/")
                            found = {m.group(1).strip() for m in CUSTOMER_RX.finditer(blob)} if CUSTOMER_RX else set()
                            for name in found:
                                s["customers"][name] += 1          # once per action
                            if tgt:
                                s["paths_total"] += 1               # every action that touched something
                            fp = (b.get("input") or {}).get("file_path") if isinstance(b.get("input"), dict) else None
                            if fp and b.get("name") in ("Edit", "Write", "NotebookEdit"):
                                s["files"][fp] += 1
                elif isinstance(content, str) and content.strip():
                    texts.append(content.strip())
                if texts or actions:
                    s["msgs"].append(("assistant", s["turns"], ts, "\n".join(texts), actions))
    return s

def real_customers(cfg):
    root = cfg.get("customers_dir")
    if not root:
        return set()
    try:
        return {p.name for p in Path(root).iterdir() if p.is_dir() and not p.name.startswith(".")}
    except Exception:
        return set()

def infer_customer(s, valid):
    """A customer is assigned only if it is a real folder in the customers folder, accounts for >= 80% of the
    customer mentions, has >= 3 actions, and is >= 25% of all actions that touched a path. Otherwise _general."""
    if CUSTOMER_RX:
        for cwd in s["cwds"]:
            for m in CUSTOMER_RX.finditer(cwd):
                s["customers"][m.group(1).strip()] += 1
    c = collections.Counter({k: v for k, v in s["customers"].items() if k in valid})
    if not c:
        return "_general", []
    total = sum(c.values())
    top, n = c.most_common(1)[0]
    share_of_customers = n / total
    share_of_paths = n / max(s["paths_total"], n)
    if share_of_customers >= 0.8 and n >= 3 and share_of_paths >= 0.25:
        return safe_name(top), sorted(c)
    return "_general", sorted(c)

def safe_name(x):
    return re.sub(r'[\\/:*?"<>|]', " ", x).strip()[:80] or "_general"

def fmt_ts(ts):
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(TZ).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return "unknown"

def condense(s, cap):
    lines = []
    for m in s["msgs"]:
        if m[0] == "user":
            lines.append("[turn %d, %s] USER: %s" % (m[1], fmt_ts(m[2]), m[3][:1200]))
        else:
            body = m[3][:700]
            act = "; ".join(m[4][:8])[:300]
            if body:
                lines.append("[turn %d] CLAUDE: %s" % (m[1], body))
            if act:
                lines.append("[turn %d] actions: %s" % (m[1], act))
    text = "\n".join(lines)
    if len(text) > cap:
        head = text[: int(cap * 0.25)]
        tail = text[-int(cap * 0.75):]
        text = head + "\n[... middle of session omitted for length ...]\n" + tail
    return text

def prompt(cfg):
    return manifold_config.text(cfg, "summary_prompt")

def claude_command(cfg, env):
    """The summarizer's command line. claude_bin in the config wins; otherwise a PATH lookup that honors
    Windows' PATHEXT, so claude.exe and a claude.cmd shim are both found."""
    exe = cfg.get("claude_bin") or shutil.which("claude", path=env.get("PATH"))
    if not exe:
        raise RuntimeError("claude was not found on PATH; install Claude Code or set claude_bin in the config")
    return [exe, "-p", "--model", cfg["model"], "--output-format", "text", "--tools", "",
            "--no-session-persistence", "--disable-slash-commands"]


def _stop(proc, exc):
    """End a summarizer call that ran past its timeout. On Windows, npm's claude.cmd runs claude.exe under
    cmd.exe; killing cmd.exe alone leaves claude.exe holding the pipes, so the whole tree is ended. Elsewhere
    this is what subprocess.run does."""
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
        except OSError:
            pass
        proc.kill()                     # a no-op once taskkill has ended it; the fallback if taskkill could not
        exc.stdout, exc.stderr = proc.communicate()
    else:
        proc.kill()
        proc.wait()


def run_claude(cfg, condensed):
    env = dict(os.environ)
    if cfg.get("claude_config_dir"):
        env["CLAUDE_CONFIG_DIR"] = cfg["claude_config_dir"]
    env["PATH"] = str(Path.home() / ".local" / "bin") + os.pathsep + env.get("PATH", "")
    work = STATE / "work"
    work.mkdir(parents=True, exist_ok=True)
    with subprocess.Popen(claude_command(cfg, env), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                          cwd=str(work), env=env) as proc:
        try:
            out, err = proc.communicate(prompt(cfg) + condensed, timeout=cfg["claude_timeout_seconds"])
        except subprocess.TimeoutExpired as exc:
            _stop(proc, exc)
            raise
        except BaseException:           # as subprocess.run does
            proc.kill()
            raise
    r = subprocess.CompletedProcess(proc.args, proc.returncode, out, err)
    if r.returncode != 0:
        raise RuntimeError("claude exit %d: %s" % (r.returncode, (r.stderr or r.stdout)[:300]))
    out = r.stdout.strip()
    out = re.sub(r"^```(?:markdown)?\s*|\s*```$", "", out).strip()
    if not out.startswith("# ") or "## Compiled summary" not in out:
        raise RuntimeError("unexpected output shape: %r" % out[:200])
    return out

def slugify(title):
    t = re.sub(r'[\\/:*?"<>|#]', " ", title)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:60] or "session"

def merge_timeline(old_text, new_body):
    """Keep earlier timeline entries when a resumed session is re-summarized."""
    def tl(txt):
        m = re.search(r"## Timeline\s*(.*)\Z", txt, re.S)
        return [l for l in (m.group(1).splitlines() if m else []) if l.startswith("- ")]
    if not old_text:
        return new_body
    new_lines, old_lines = tl(new_body), tl(old_text)
    merged = new_lines + [l for l in old_lines if l not in new_lines]
    head = new_body.split("## Timeline")[0].rstrip()
    return head + "\n\n## Timeline\nAppend-only. Newest entry on top.\n" + "\n".join(merged) + "\n"

def find_existing(brain_dir, sid8):
    base = Path(brain_dir) / "sessions"
    if base.exists():
        for p in base.glob("*/* (%s).md" % sid8):
            return p
    return None

def write_page(cfg, s, customer, customers_seen, body, nredacted, project):
    sid8 = s["sid"][:8]
    title = body.splitlines()[0][2:].strip()
    started, last = fmt_ts(s["first_ts"]), fmt_ts(s["last_ts"])
    existing = find_existing(cfg["brain_dir"], sid8)
    old_text = existing.read_text(encoding="utf-8") if existing else ""
    body = merge_timeline(old_text, body)
    fm = ["---", "type: claude-code-session", "status: unverified", "session_id: %s" % s["sid"],
          "project_path: %s" % (s["cwds"].most_common(1)[0][0] if s["cwds"] else project),
          "customer: %s" % customer]
    if customer == "_general" and len(customers_seen) > 1:
        fm.append("customers_mentioned: %s" % ", ".join(customers_seen))
    fm += ["started: %s%s" % (started, TZ_SUFFIX), "last_active: %s%s" % (last, TZ_SUFFIX),
           "summarized_at: %s%s" % (datetime.now(TZ).strftime("%Y-%m-%d %H:%M"), TZ_SUFFIX),
           "turns: %d" % s["turns"], "redactions: %d" % nredacted, "---", ""]
    page = "\n".join(fm) + "\n" + body.rstrip() + "\n"
    if existing:
        dest = existing
    else:
        d = Path(cfg["brain_dir"]) / "sessions" / customer
        d.mkdir(parents=True, exist_ok=True)
        dest = d / ("%s %s (%s).md" % (started[:10], slugify(title), sid8))
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(page, encoding="utf-8")
    os.replace(tmp, dest)
    return dest

def archive(cfg, store_label, path):
    dest = Path(cfg["archive_dir"]) / store_label / path.parent.name / (path.name + ".gz")
    if dest.exists() and dest.stat().st_mtime >= path.stat().st_mtime:
        return "current"
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".gz.tmp")
    with open(path, "rb") as fi, gzip.open(tmp, "wb", compresslevel=6) as fo:
        while True:
            b = fi.read(1 << 20)
            if not b:
                break
            fo.write(b)
    os.replace(tmp, dest)
    return "archived"

def log(msg):
    line = "%s %s" % (datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line)
    try:
        with open(STATE / "logs" / "sync.log", "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="parse and report only; no archive, no claude call, no writes")
    ap.add_argument("--limit", type=int, default=0, help="stop after N summaries")
    ap.add_argument("--only", default="", help="session id prefix")
    ap.add_argument("--label", default="", help="only the store with this label")
    ap.add_argument("--force", action="store_true", help="ignore saved state")
    ap.add_argument("--no-archive", action="store_true")
    ap.add_argument("--quiet-minutes", type=int)
    ap.add_argument("--brain-dir")
    a = ap.parse_args(manifold_config.apply_cli_config(sys.argv[1:]))

    try:
        cfg = manifold_config.load_config()
    except manifold_config.ConfigError as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 2
    _bind(cfg)
    (STATE / "logs").mkdir(parents=True, exist_ok=True)
    if a.quiet_minutes is not None:
        cfg["quiet_minutes"] = a.quiet_minutes
    if a.brain_dir:
        cfg["brain_dir"] = a.brain_dir

    if not Path(cfg["brain_dir"]).is_dir():
        msg = "brain_dir does not exist: %s (is the OneDrive shortcut synced?). Nothing was written." % cfg["brain_dir"]
        print("ERROR: " + msg, file=sys.stderr)
        return 2

    lock = manifold_lock.acquire(STATE / "state.lock")
    if lock is None:
        print("another brain-sync run is active; exiting")
        return 0

    state_path = STATE / "state.json"
    state = json.load(open(state_path, encoding="utf-8")) if state_path.exists() else {}
    now = time.time()
    counts = collections.Counter()
    done = 0

    valid = real_customers(cfg)
    files = []
    excludes = manifold_config.summarizer_excludes(cfg)
    for label, sp in manifold_config.store_list(cfg):
        if not sp.exists():
            continue
        if a.label and a.label != label:
            continue
        for p in sorted(sp.glob("*/*.jsonl")):
            if any(x in p.parent.name for x in excludes):
                continue
            files.append((label, p))

    for label, p in files:
        sid = p.stem
        if a.only and not sid.startswith(a.only):
            continue
        st = p.stat()
        if now - st.st_mtime < cfg["quiet_minutes"] * 60:
            counts["active (not quiet yet)"] += 1
            continue
        rec = state.get(sid, {})
        if not a.force and rec.get("mtime") == st.st_mtime and (rec.get("status") in ("ok", "skipped") or rec.get("attempts", 0) >= cfg["max_attempts"]):
            counts["unchanged"] += 1
            continue
        try:
            arch = "skipped"
            if not a.dry_run and not a.no_archive and cfg.get("archive_dir"):
                arch = archive(cfg, label, p)   # backup first, independent of summarizing
            s = parse_session(p)
            customer, seen = infer_customer(s, valid)
            if s["turns"] < cfg["min_user_turns"]:
                counts["skipped (trivial)"] += 1
                if not a.dry_run:
                    state[sid] = {"mtime": st.st_mtime, "status": "skipped", "archive": arch,
                                  "reason": "fewer than %d user turns" % cfg["min_user_turns"]}
                continue
            condensed, nred = redact(condense(s, cfg["max_condensed_chars"]))
            if a.dry_run:
                print("DRY  %-9s %s  turns=%-4d last=%s  chars=%-6d redactions=%-3d customer=%s%s" % (
                    label, sid[:8], s["turns"], fmt_ts(s["last_ts"]), len(condensed), nred, customer,
                    ("  (mentions: %s)" % ", ".join(seen)) if customer == "_general" and seen else ""))
                counts["would summarize"] += 1
                continue
            body = run_claude(cfg, condensed)
            dest = write_page(cfg, s, customer, seen, body, nred, p.parent.name)
            state[sid] = {"mtime": st.st_mtime, "status": "ok", "page": str(dest), "archive": arch}
            counts["summarized"] += 1
            done += 1
            log("ok   %s -> %s (customer=%s, turns=%d, redactions=%d, archive=%s)" % (sid[:8], dest.name, customer, s["turns"], nred, arch))
        except Exception as e:
            counts["error"] += 1
            r = state.get(sid, {})
            state[sid] = {"mtime": st.st_mtime, "status": "error", "error": str(e)[:300],
                          "attempts": (r.get("attempts", 0) + 1) if r.get("mtime") == st.st_mtime else 1}
            log("ERR  %s %s" % (sid[:8], str(e)[:300]))
        if a.limit and done >= a.limit:
            break
        if not a.dry_run:
            json.dump(state, open(state_path, "w", encoding="utf-8"), indent=1)

    if not a.dry_run:
        json.dump(state, open(state_path, "w", encoding="utf-8"), indent=1)
    log("done %s%s" % (dict(counts), " (dry run)" if a.dry_run else ""))
    if not a.dry_run:
        import manifold_pages
        mcfg = manifold_pages.load_config()
        if mcfg.get("catalog_path"):
            try:
                import manifold_catalog
                rep = manifold_catalog.generate(Path(mcfg["brain_dir"]), Path(mcfg["catalog_path"]))
                log("catalog: written %d, unchanged %d, tombstoned %d, warnings %d" % (
                    len(rep.written), rep.unchanged, len(rep.tombstoned), len(rep.warnings)))
                for w in rep.warnings:
                    log("catalog warning: %s" % w)
            except Exception as e:
                log("catalog generation failed: %r" % e)
    return 0

if __name__ == "__main__":
    sys.exit(main())
