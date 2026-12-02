#!/usr/bin/env python3
"""Checks the three places Manifold meets Claude Code, against the real `claude` on this machine.

Default run. Needs no sign-in and touches none of yours: every call gets a blank Claude config folder.
  1. The summarizer's call. Finds `claude` the way brain-sync does (PATH, then each --claude-bin given),
     starts it through brain-sync's own run_claude, and checks that the real process starts, reads the
     prompt and answers with its own "not signed in" message, and that the empty --tools value arrived
     as an empty value.
  2. The MCP registration from docs/setup.md: claude mcp add, then claude's own health check.
  2b. The doctor: Work IQ's registration line as docs/setup.md shows it for this platform, stored by the real
      claude; then bin/manifold_doctor.py is pointed at the files claude wrote.
  2c. The npx line: a stand-in MCP server with no tools, registered in the same shape and started by claude's own
      health check. Work IQ itself is never installed or started.
  3. The hooks from docs/setup.md, with real paths that hold spaces: the real claude starts the SessionEnd line and
     the Stop line (for SessionStart, which a session that is not signed in still fires); the PreCompact line is
     started as the program and arguments claude would start. A control shows the one-string form fails.
--signed-in. One real summary of a short invented transcript, using your sign-in or ANTHROPIC_API_KEY.
Exits 0 and prints CLAUDE CHECK OK when every check holds.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BIN = REPO / "bin"
SETUP = REPO / "docs" / "setup.md"
NOT_SIGNED_IN = "Not logged in"
TRANSCRIPT = (
    "[turn 1, 2026-01-12 10:00] USER: We agreed the finance cutover for Contoso Ltd happens after quarter close. Note it.\n"
    "[turn 1] CLAUDE: Noted. Finance cutover follows quarter close; the wave plan is otherwise unchanged.\n"
    "[turn 2, 2026-01-12 10:04] USER: One open item: Jordan Lee still has to confirm the rollback point.\n"
    "[turn 2] CLAUDE: Recorded. Open item: Jordan Lee confirms the rollback point before the first wave.\n"
)
PAGE = ("---\ntype: note\nstatus: unverified\ncustomer: _general\nlast_active: 2026-01-12 10:00\n---\n\n"
        "# Finance cutover\n\n## Current truth\n- Finance cutover follows quarter close.\n\n"
        "<!-- timeline -->\n## Timeline\nAppend-only. Newest entry on top.\n- 2026-01-12 10:00: created (source: example)\n")


def check(cond, what):
    if not cond:
        raise SystemExit("CLAUDE CHECK FAILED: " + what)
    print("ok  " + what)


def tail(r):
    return (r.stdout + r.stderr).strip()[-300:]


def with_local_bin(env):
    """brain-sync looks in the home folder's .local/bin first; do the same, so this finds what brain-sync finds."""
    env = dict(env)
    env["PATH"] = str(Path.home() / ".local" / "bin") + os.pathsep + env.get("PATH", "")
    return env


def write_config(work: Path, label: str, **extra) -> Path:
    cfg = {"brain_dir": str(work / "lib"), "owner_name": "Avery Stone", "timezone": "America/Chicago",
           "state_dir": str(work / ("state " + label))}
    cfg.update(extra)
    path = work / ("config %s.json" % label)
    path.write_text(json.dumps(cfg), encoding="utf-8")
    return path


def load_sync(work: Path, label: str, **extra):
    """Load bin/brain-sync.py bound to a throwaway config, the way its own tests do."""
    os.environ["MANIFOLD_CONFIG"] = str(write_config(work, label, **extra))
    spec = importlib.util.spec_from_file_location("brain_sync_check_%d" % len(sys.modules), str(BIN / "brain-sync.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    cfg = mod.manifold_config.load_config()
    mod._bind(cfg)
    return mod, cfg


def session_files(config_dir: Path):
    root = config_dir / "projects"
    return sorted(root.rglob("*.jsonl")) if root.exists() else []


def summarizer_call(work: Path, label: str, claude_bin):
    """One real, not-signed-in call through run_claude. Returns the executable's suffix (its form)."""
    blank = work / ("claude config " + label)
    blank.mkdir()
    extra = {"claude_config_dir": str(blank), "claude_timeout_seconds": 120}
    if claude_bin:
        extra["claude_bin"] = claude_bin
    mod, cfg = load_sync(work, label, **extra)
    env = with_local_bin(os.environ)
    env["CLAUDE_CONFIG_DIR"] = str(blank)
    cmd = mod.claude_command(cfg, env)
    exe = Path(cmd[0])
    form = exe.suffix.lower() or "(no suffix)"
    check(exe.exists(), "%s: claude was found at %s, form %s" % (label, exe, form))
    v = subprocess.run([str(exe), "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=120, env=env)
    check(v.returncode == 0 and "Claude Code" in v.stdout, "%s: it is the real Claude Code (%s)" % (label, v.stdout.strip()[:60]))

    try:
        out = mod.run_claude(cfg, TRANSCRIPT)
    except RuntimeError as e:
        msg = str(e)
    except Exception as e:      # a launch error, a timeout, a decode error: each is a defect in the call
        raise SystemExit("CLAUDE CHECK FAILED: %s: the real claude could not be called: %r" % (label, e))
    else:
        raise SystemExit("CLAUDE CHECK FAILED: %s: a blank config folder returned a summary, so this machine signs "
                         "in some other way; use --signed-in here (%r)" % (label, out[:80]))
    check(msg.startswith("claude exit") and NOT_SIGNED_IN in msg,
          "%s: the real claude started, read the prompt and answered with its own sign-in message (%s)" % (label, msg[:70]))
    check(session_files(blank) == [],
          "%s: the empty --tools value arrived empty (claude kept its no-session flag and left no session file)" % label)

    control = work / ("claude control " + label)
    control.mkdir()
    env["CLAUDE_CONFIG_DIR"] = str(control)
    lost = [("--tools" if a == "--tools=" else a) for a in cmd if a != ""]
    subprocess.run(lost, input=TRANSCRIPT, capture_output=True, text=True, encoding="utf-8", errors="replace",
                   timeout=120, cwd=str(mod.STATE / "work"), env=env)
    check(len(session_files(control)) == 1,
          "%s: control: with the empty value taken out, claude does leave a session file, so the line above can fail" % label)
    return form


def mcp_registration(work: Path):
    """The command docs/setup.md shows, for real, into a blank config folder; then claude's own health check."""
    page = work / "lib" / "notes" / "_general" / "2026-01-12 Finance cutover.md"
    page.parent.mkdir(parents=True)
    page.write_text(PAGE, encoding="utf-8")
    cfg_path = write_config(work, "mcp")
    blank = work / "claude config mcp"
    blank.mkdir()
    env = with_local_bin(os.environ)
    env["CLAUDE_CONFIG_DIR"] = str(blank)
    env.pop("MANIFOLD_CONFIG", None)                 # the server must find its config from --config alone
    exe = shutil.which("claude", path=env["PATH"])
    check(bool(exe), "claude is on PATH for the MCP registration")
    server = [str(BIN / "brain-mcp.py"), "--config", str(cfg_path)]

    def claude(*args):
        return subprocess.run([exe, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=180, cwd=str(work), env=env)

    r = claude("mcp", "add", "--scope", "user", "manifold", "--", sys.executable, *server)
    check(r.returncode == 0, "claude mcp add --scope user manifold -- python bin/brain-mcp.py --config <path> was accepted (%s)" % tail(r))
    stored = json.loads((blank / ".claude.json").read_text(encoding="utf-8"))["mcpServers"]["manifold"]
    check(stored["command"] == sys.executable and stored["args"] == server,
          "the server's command and arguments were stored whole, spaces and all")
    r = claude("mcp", "get", "manifold")
    status = next((ln.strip() for ln in r.stdout.splitlines() if "Status:" in ln), "")
    check(r.returncode == 0 and "Connected" in status,
          "claude mcp get manifold: claude started the server and connected to it (%s)" % (status or tail(r)))
    r = claude("mcp", "remove", "manifold", "-s", "user")
    check(r.returncode == 0, "claude mcp remove manifold -s user removed it (%s)" % tail(r))


NPX_STANDIN = {
    "package.json": '{"name": "manifold-npx-standin", "version": "0.0.0", "bin": {"manifold-npx-standin": "server.js"}}\n',
    "server.js": (
        "#!/usr/bin/env node\n"
        "// A stand-in stdio MCP server with no tools. It answers the handshake and nothing else.\n"
        'const rl = require("readline").createInterface({ input: process.stdin });\n'
        'rl.on("line", (line) => {\n'
        "  let m;\n"
        "  try { m = JSON.parse(line); } catch (e) { return; }\n"
        "  if (m.id === undefined || m.id === null) return;\n"
        "  let result = {};\n"
        '  if (m.method === "initialize") {\n'
        '    result = { protocolVersion: (m.params || {}).protocolVersion || "2024-11-05", capabilities: { tools: {} },\n'
        '               serverInfo: { name: "manifold-npx-standin", version: "0.0.0" } };\n'
        '  } else if (m.method === "tools/list") {\n'
        "    result = { tools: [] };\n"
        "  }\n"
        '  process.stdout.write(JSON.stringify({ jsonrpc: "2.0", id: m.id, result: result }) + "\\n");\n'
        "});\n"),
}
WORKIQ_LINE = ["npx", "-y", "@microsoft/workiq", "mcp"]
WRAP = ["cmd", "/c"] if os.name == "nt" else []      # docs/setup.md puts this before the npx line on native Windows


def npx_server_starts(work: Path):
    """Work IQ is registered as an npx line, and on native Windows npx is a command script. This starts a stand-in
    MCP server through the same shape of line with the real claude and reads claude's own health check, so the
    line docs/setup.md shows for this platform is one claude can start. The stand-in is a local folder with no
    tools. Work IQ is never installed, started or asked anything here."""
    pkg = Path(tempfile.mkdtemp(prefix="manifoldnpx"))
    try:
        if " " in str(pkg):
            print("note  npx stand-in: not run, the temp folder's path holds a space (%s)" % pkg)
            return
        for name, body in NPX_STANDIN.items():
            (pkg / name).write_text(body, encoding="utf-8")
        blank = work / "claude config npx"
        blank.mkdir()
        env = with_local_bin(os.environ)
        env["CLAUDE_CONFIG_DIR"] = str(blank)
        env["MCP_TIMEOUT"] = "120000"                # a first npx run on a cold runner is slow, not broken
        exe = shutil.which("claude", path=env["PATH"])
        check(bool(exe) and bool(shutil.which("npx", path=env["PATH"])), "claude and npx are on PATH for the npx stand-in")

        def claude(*args):
            return subprocess.run([exe, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=300, cwd=str(work), env=env)

        def status(words):
            """Register these words as the server, let claude start it, and return claude's own status lines."""
            shown = " ".join(words[:-1])
            r = claude("mcp", "add", "--scope", "user", "npxstandin", "--", *words)
            check(r.returncode == 0, "claude mcp add --scope user npxstandin -- %s <folder> was accepted (%s)" % (shown, tail(r)[:60]))
            stored = json.loads((blank / ".claude.json").read_text(encoding="utf-8"))["mcpServers"]["npxstandin"]
            check([stored["command"], *stored["args"]] == words, "its words were stored whole: %s <folder>" % shown)
            r = claude("mcp", "get", "npxstandin")
            lines = [ln.strip() for ln in r.stdout.splitlines() if "Status:" in ln or "Issue:" in ln]
            claude("mcp", "remove", "npxstandin", "-s", "user")
            return " ".join(lines) or tail(r)

        if WRAP:                                     # what the line without the wrapper does here is printed, not judged
            print("note  npx stand-in, registered as `npx -y <folder>`, the line without the wrapper: %s"
                  % status(["npx", "-y", str(pkg)]))
        line = status([*WRAP, "npx", "-y", str(pkg)])
        check("Connected" in line, "npx stand-in, registered as `%s -y <folder>`: claude started it and connected (%s)"
              % (" ".join([*WRAP, "npx"]), line))
        line = status([*WRAP, "npx-is-not-here", "-y", str(pkg)])
        check("Connected" not in line,
              "npx stand-in, control: a program that is not there does not connect, so the line above can fail (%s)" % line)
    finally:
        shutil.rmtree(pkg, ignore_errors=True)


def doctor_reads_what_claude_wrote(work: Path):
    """Register Work IQ's line the way docs/setup.md shows it for this platform, with the real claude, then point
    the doctor at what claude wrote: once with a Claude config folder named, once with a blank home folder and none.
    `claude mcp add` only stores the line. Work IQ is never installed, started or asked anything here."""
    spec = importlib.util.spec_from_file_location("manifold_doctor_check", str(BIN / "manifold_doctor.py"))
    doctor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(doctor)
    exe = shutil.which("claude", path=with_local_bin(os.environ)["PATH"])
    check(bool(exe), "claude is on PATH for the doctor check")
    words = [*WRAP, *WORKIQ_LINE]
    for label, named in (("a named Claude config folder", True), ("a blank home folder and no config folder", False)):
        home = work / ("doctor home %s" % ("named" if named else "default"))
        home.mkdir()
        env = with_local_bin(os.environ)
        env["HOME"] = env["USERPROFILE"] = str(home)
        env.pop("CLAUDE_CONFIG_DIR", None)
        cfg = {}
        if named:
            folder = home / "claude config"
            folder.mkdir()
            env["CLAUDE_CONFIG_DIR"] = cfg["claude_config_dir"] = str(folder)
        r = subprocess.run([exe, "mcp", "add", "--scope", "user", "workiq", "--", *words],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
                           cwd=str(work), env=env)
        check(r.returncode == 0, "%s: claude mcp add --scope user workiq -- %s was accepted (%s)"
              % (label, " ".join(words), tail(r)))
        got = doctor.check_workiq(cfg, environ={}, home=home)
        wrote = sorted(p.relative_to(home).as_posix() for p in home.rglob("*") if p.is_file())
        check(got["name"] == "workiq" and got["servers_file"].is_file(),
              "%s: the doctor found the server where claude stored it, %s (claude wrote: %s)"
              % (label, got["servers_file"].relative_to(home).as_posix(), wrote))
        check(not got["ok"], "%s: nothing is pre-approved yet, and the doctor says so" % label)
        got["settings_file"].parent.mkdir(parents=True, exist_ok=True)
        got["settings_file"].write_text(json.dumps({"permissions": {"allow": ["mcp__workiq__ask", "mcp__workiq__list_agents"]}}),
                                        encoding="utf-8")
        got = doctor.check_workiq(cfg, environ={}, home=home)
        check(got["ok"] and not got["extra"], "%s: with the two tools in permissions.allow the doctor reports ready" % label)


def setup_hooks(text=None):
    """Every hook entry in the json blocks of docs/setup.md, as (event, entry), in page order."""
    out, tag, block = [], None, []
    for line in (SETUP.read_text(encoding="utf-8") if text is None else text).splitlines():
        s = line.strip()
        if s.startswith("```"):
            if tag is None:
                tag, block = s[3:].strip().lower(), []
                continue
            if tag == "json":
                for event, groups in json.loads("\n".join(block)).get("hooks", {}).items():
                    out += [(event, h) for g in groups for h in g["hooks"]]
            tag = None
            continue
        if tag is not None:
            block.append(line)
    return out


def filled(entry, repo_dir: Path, config: Path):
    """The page's hook with <repo> and <config> filled in. Off Windows, the page's rule for WSL applies:
    python3 for python, and forward slashes."""
    args = [a.replace("<repo>", str(repo_dir)).replace("<config>", str(config)) for a in entry["args"]]
    command = entry["command"]
    if os.name != "nt":
        command = "python3" if command == "python" else command
        args = [a.replace("\\", "/") for a in args]
    return dict(entry, command=command, args=args)


def log_rows(state: Path, name: str):
    f = state / "logs" / name
    return [json.loads(ln) for ln in f.read_text(encoding="utf-8").splitlines() if ln.strip()] if f.exists() else []


def hook_session(work: Path, label: str, hooks: dict, env):
    """One real claude session, not signed in, with these hooks loaded through --settings."""
    settings = work / ("settings %s.json" % label)
    settings.write_text(json.dumps({"hooks": {ev: [{"hooks": [h]}] for ev, h in hooks.items()}}), encoding="utf-8")
    exe = shutil.which("claude", path=env["PATH"])
    check(bool(exe), "%s: claude is on PATH" % label)
    r = subprocess.run([exe, "-p", "say ok", "--settings", str(settings)], input="", capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=180, cwd=str(work), env=env)
    check(NOT_SIGNED_IN in r.stdout + r.stderr,
          "%s: the real claude ran a session that ended at its own sign-in message (%s)" % (label, tail(r)[-70:]))


def hook_lines(work: Path):
    """The hook lines docs/setup.md shows, run the way Claude Code runs them, from folders with spaces."""
    shown = {(ev, h.get("args", [""])[-1]): h for ev, h in setup_hooks()}
    check(sorted(shown) == [("PreCompact", "precompact"), ("SessionEnd", "sessionend"), ("Stop", "stop")]
          and all(h.get("type") == "command" and h.get("args") for h in shown.values()),
          "hooks: the page shows the PreCompact, SessionEnd and Stop hooks, each in exec form (command plus args)")
    repo = work / "My Repo"
    shutil.copytree(BIN, repo / "bin", ignore=shutil.ignore_patterns("__pycache__"))
    blank = work / "claude config hooks"
    blank.mkdir()
    cfg_path = write_config(work, "hooks", capture_scope=[str(blank / "projects")])
    state = work / "state hooks"
    env = with_local_bin(os.environ)
    env["CLAUDE_CONFIG_DIR"] = str(blank)
    env.pop("MANIFOLD_CONFIG", None)                 # each hook must find its config from --config alone
    hook_session(work, "hooks", {"SessionStart": filled(shown[("Stop", "stop")], repo, cfg_path),
                                 "SessionEnd": filled(shown[("SessionEnd", "sessionend")], repo, cfg_path)}, env)
    seen = [r for r in log_rows(state, "hook-test.log") if r.get("event") == "stop"]
    check(len(seen) == 1 and seen[0].get("hook_event_name") == "SessionStart" and seen[0].get("session_id"),
          "hooks: the page's brain-hook.py line, started by the real claude, wrote its row to hook-test.log")
    cap = [r for r in log_rows(state, "capture.log") if r.get("event") == "sessionend"]
    sid = cap[0].get("session_id", "") if cap else ""
    check(len(cap) == 1 and cap[0].get("action") == "copied" and list((state / "capture" / sid).glob("sessionend-*.jsonl.gz")),
          "hooks: the page's brain-capture.py sessionend line, started by the real claude, copied the transcript (%s)"
          % [(x.get("action"), x.get("src_bytes")) for x in cap])

    pre = filled(shown[("PreCompact", "precompact")], repo, cfg_path)
    payload = {"session_id": sid, "transcript_path": seen[0]["transcript_path"], "hook_event_name": "PreCompact",
               "trigger": "manual", "cwd": str(work)}
    r = subprocess.run([pre["command"], *pre["args"]], input=json.dumps(payload), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120, cwd=str(work), env=env)
    rows = [x for x in log_rows(state, "capture.log") if x.get("event") == "precompact"]
    check(r.returncode == 0 and len(rows) == 1 and rows[0].get("action") == "copied",
          "hooks: the page's brain-capture.py precompact line, started as the program and arguments claude starts, "
          "copied the transcript (%s)" % ([(x.get("action"), x.get("src_bytes")) for x in rows] or tail(r)))

    control_cfg = write_config(work, "hooks control", capture_scope=[str(blank / "projects")])
    one = filled(shown[("SessionEnd", "sessionend")], repo, control_cfg)
    hook_session(work, "hooks control", {"SessionEnd": {"type": "command",
                                                         "command": " ".join([one["command"], *one["args"]])}}, env)
    check(not [x for x in log_rows(work / "state hooks control", "capture.log") if x.get("action") == "copied"],
          "hooks: control: the same line as one shell string copies nothing, so the lines above can fail")


def drop_parent_session(environ) -> list:
    """Run from inside a Claude Code session, this process inherits that session's CLAUDECODE and CLAUDE_CODE_*
    variables, and a nested claude -p would read them. Drop every CLAUDE* variable but CLAUDE_CONFIG_DIR, which
    names the sign-in; ANTHROPIC_API_KEY and the other ANTHROPIC_* sign-in variables stay. Returns what it dropped."""
    gone = sorted(k for k in environ if k.upper().startswith("CLAUDE") and k.upper() != "CLAUDE_CONFIG_DIR")
    for k in gone:
        del environ[k]
    return gone


def signed_in(work: Path, claude_config_dir):
    extra = {"claude_config_dir": claude_config_dir} if claude_config_dir else {}
    mod, cfg = load_sync(work, "signed in", **extra)
    try:
        out = mod.run_claude(cfg, TRANSCRIPT)        # raises on a bad exit and on a summary in the wrong shape
    except Exception as e:
        raise SystemExit("CLAUDE CHECK FAILED: the signed-in summary did not come back: %s" % e)
    check(out.startswith("# ") and "## Compiled summary" in out,
          "a real summary came back in the expected shape: %s" % out.splitlines()[0][:70])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Check the real Claude Code against the way Manifold calls it.")
    ap.add_argument("--signed-in", action="store_true", help="make one real summary with your own sign-in")
    ap.add_argument("--claude-config-dir", help="with --signed-in: the Claude config folder that holds the sign-in")
    ap.add_argument("--claude-bin", action="append", default=[], help="also check this claude executable; repeatable")
    ap.add_argument("--expect-forms", default="", help="suffixes that must each have been exercised, for example .cmd,.exe")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    work = Path(tempfile.mkdtemp(prefix="manifold claude check "))
    print("work folder: %s" % work)
    (work / "lib").mkdir()
    if a.signed_in:
        print("left out of the signed-in call: %d variable(s) from a parent Claude Code session"
              % len(drop_parent_session(os.environ)))
        signed_in(work, a.claude_config_dir)
    else:
        for k in [k for k in os.environ if k.upper().startswith(("ANTHROPIC", "CLAUDE"))]:
            del os.environ[k]                        # no key and no parent session: the blank folder decides
        forms = [summarizer_call(work, "on PATH", None)]
        for i, given in enumerate(a.claude_bin, start=1):
            forms.append(summarizer_call(work, "given %d" % i, given))
        want = [f for f in a.expect_forms.split(",") if f]
        check(all(f in forms for f in want), "every expected form was exercised: wanted %s, got %s" % (want, forms))
        mcp_registration(work)
        doctor_reads_what_claude_wrote(work)
        npx_server_starts(work)
        hook_lines(work)
    shutil.rmtree(work, ignore_errors=True)
    print("CLAUDE CHECK OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
