#!/usr/bin/env python3
"""Clean-room proof: a blank home folder, the example config, invented pages. No Work IQ anywhere.

Stage A, the example config exactly as shipped (every adapter off): the nightly merge runs, builds the index in
the default state folder and leaves a morning note, and keyword search answers through the MCP server.
Stage B, customer folders, a customer map, a D365 org, the example catalog and a mirror folder added: seed, add
a finding through the MCP server, run the nightly merge, and check the document page, the mirror, the morning
note, levels and the weak-results note in search, the revision check, links and backlinks, merge undo, the
recall check's example and the doctor.
Exits 0 and prints CLEANROOM OK when every check holds.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BIN = REPO / "bin"
SAMPLE = REPO / "examples" / "sample"
FINDING = "Contoso picked the phased rollout option."


def check(cond, what):
    if not cond:
        raise SystemExit("CLEANROOM FAILED: " + what)
    print("ok  " + what)


def run(env, script, *args, stdin=None):
    return subprocess.run([sys.executable, str(BIN / script), *args], input=stdin, capture_output=True,
                          text=True, encoding="utf-8", timeout=300, env=env)


def tail(r):
    return (r.stdout + r.stderr).strip()[-300:]


def mcp(env, cfg, calls):
    """Send tool calls to the MCP server over stdio. Returns the text of each call's reply, in order."""
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
    for i, (name, args) in enumerate(calls, start=10):
        msgs.append({"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name, "arguments": args}})
    r = run(env, "brain-mcp.py", "--config", str(cfg), stdin="\n".join(json.dumps(m) for m in msgs) + "\n")
    check(r.returncode == 0, "the MCP server exits cleanly at end of input (%s)" % tail(r))
    replies = {}
    for line in r.stdout.splitlines():
        m = json.loads(line)
        replies[m["id"]] = m
    names = {t["name"] for t in replies[2]["result"]["tools"]}
    check(names == {"search", "get", "remember", "append_timeline"}, "the MCP server lists its four tools")
    out = []
    for i, (name, _) in enumerate(calls, start=10):
        res = replies[i]["result"]
        check(res["isError"] is False, "MCP %s call succeeded" % name)
        out.append(res["content"][0]["text"])
    return out


def main() -> int:
    home = Path(tempfile.mkdtemp(prefix="manifold-cleanroom-"))
    print("home folder: %s" % home)
    env = {k: v for k, v in os.environ.items() if k not in ("MANIFOLD_CONFIG", "MANIFOLD_DENY_LIST", "PYTHONUTF8", "CLAUDE_CONFIG_DIR")}
    env["HOME"] = env["USERPROFILE"] = str(home)
    check(list(home.iterdir()) == [], "the home folder starts blank")

    # ---- Stage A: the example config exactly as shipped
    cfg_a = home / "manifold-config.json"
    shutil.copy(REPO / "examples" / "config.example.json", cfg_a)
    brain = home / "Manifold"                       # the example's brain_dir is ~/Manifold
    shutil.copytree(SAMPLE / "brain", brain)
    state = home / ".manifold"                      # the default state folder
    r = run(env, "manifold-nightly.py", "--config", str(cfg_a))
    check(r.returncode == 0, "stage A: the nightly merge exits 0 on the example config (%s)" % tail(r))
    log = (state / "logs" / "nightly.log").read_text(encoding="utf-8")
    check("types: off" in log and "documents: off" in log and "mirror: off" in log, "stage A: every adapter is off")
    check(len(list((brain / "ops" / "morning").glob("*.md"))) == 1, "stage A: the run left a morning note in the library")
    (alone,) = mcp(env, cfg_a, [("search", {"query": "finance cutover"})])
    check("notes/Contoso Ltd/2026-01-12 Finance cutover.md" in alone and "level: unverified | source: example" in alone,
          "stage A: keyword search answers with Work IQ absent, and shows the page's level and source")
    check((state / "index.db").exists(), "stage A: the index was built in the default state folder")

    # ---- Stage B: customer folders, the customer map and a D365 org
    customers = home / "Documents" / "Customers"
    (customers / "Contoso Ltd" / "Discovery").mkdir(parents=True)
    deliverable = customers / "Fabrikam Inc" / "Fabrikam rollout plan.docx"
    deliverable.parent.mkdir(parents=True)
    deliverable.write_bytes(b"only this file's name, folder and date are read")
    catalog = home / "Documents" / "Example Catalog.xlsx"
    r = subprocess.run([sys.executable, str(REPO / "examples" / "make_catalog.py"), str(catalog)], capture_output=True,
                       text=True, encoding="utf-8", timeout=300, env=env)
    check(r.returncode == 0 and catalog.exists(), "stage B: the example catalog was written (%s)" % tail(r))
    mirror = home / "Documents" / "Manifold mirror"
    inst = home / "manifold-instance"
    inst.mkdir()
    shutil.copy(SAMPLE / "customer-map.json", inst / "customer-map.json")
    cfg = json.loads(cfg_a.read_text(encoding="utf-8"))
    cfg.update(customers_dir=str(customers), customer_map_path=str(inst / "customer-map.json"),
               d365_org="https://example.crm.dynamics.com", catalog_path=str(catalog), mirror_dir=str(mirror))
    cfg_b = inst / "config.json"
    cfg_b.write_text(json.dumps(cfg, indent=1), encoding="utf-8")

    r = run(env, "manifold_seed.py", "--config", str(cfg_b), "--propose-map", "--opps", str(SAMPLE / "d365-opportunities.json"))
    check(r.returncode == 0 and "unmatched accounts:" in r.stdout and (state / "work" / "customer-map.proposed.json").exists(),
          "stage B: the seed tool proposed a customer map from the export (%s)" % tail(r))
    r = run(env, "manifold_seed.py", "--config", str(cfg_b), "--seed", "--opps", str(SAMPLE / "d365-opportunities.json"))
    check(r.returncode == 0 and "created 2 pages" in r.stdout, "stage B: seeding created two pages (%s)" % tail(r))
    cust_page = brain / "customers" / "Contoso Ltd" / "customer.md"
    eng_page = brain / "customers" / "Contoso Ltd" / "engagements" / "contoso-discovery.md"
    check(cust_page.exists() and eng_page.exists(), "stage B: the customer page and the engagement page are on disk")

    (saved,) = mcp(env, cfg_b, [("remember", {"text": FINDING, "title": "Rollout option", "customer": "Contoso Ltd",
                                              "page": "customers/Contoso Ltd/customer.md"})])
    check("Saved to the inbox as inbox/" in saved, "stage B: a finding was added through the MCP server")
    waiting = sorted((brain / "inbox").glob("2*.md"))
    check(len(waiting) == 1, "stage B: one finding file is in the inbox")
    first = waiting[0].name

    r = run(env, "manifold-nightly.py", "--config", str(cfg_b))
    check(r.returncode == 0, "stage B: the nightly merge exits 0 (%s)" % tail(r))
    log = (state / "logs" / "nightly.log").read_text(encoding="utf-8")
    check("merge: merged 1, held 0" in log, "stage B: the finding was merged")
    check(FINDING in cust_page.read_text(encoding="utf-8"), "stage B: the finding is on the customer page's timeline")
    check(not list((brain / "inbox").glob("2*.md")) and len(list((brain / "inbox" / "_archive").glob("*.md"))) == 1,
          "stage B: the finding file was archived")
    check("types: offering: written 2," in log and "types: problem: written 1," in log
          and (brain / "offerings" / "starter-review.md").exists(),
          "stage B: the example catalog gave two offering pages and one problem page")
    check("types: catalog_path and catalog_map are read as the source" in log,
          "stage B: the run says catalog_path is read as a declared source")

    stubs = list((brain / "documents").glob("*.md"))
    check(len(stubs) == 1 and "documents: created 1," in log, "stage B: the deliverable file got one document page")
    stub = stubs[0].read_text(encoding="utf-8")
    check("# Fabrikam rollout plan" in stub and "- Location: Customers/Fabrikam Inc/Fabrikam rollout plan.docx" in stub
          and "type: document" in stub, "stage B: the document page holds the file's title, kind, date, status and location")

    mirrored = sorted(p.name for p in mirror.iterdir())
    check("customers ~ Contoso Ltd ~ customer.md.docx" in mirrored and "documents ~ %s.docx" % stubs[0].name in mirrored
          and not [n for n in mirrored if n.startswith(("inbox", "ops"))],
          "stage B: the mirror holds one .docx per page, named by page id, and nothing from the inbox or the run reports")
    with zipfile.ZipFile(mirror / "customers ~ Contoso Ltd ~ customer.md.docx") as z:
        core = z.read("docProps/core.xml").decode("utf-8")
    check("customers/Contoso Ltd/customer.md</dc:identifier>" in core, "stage B: the mirror file's properties carry the page id")

    notes = "\n".join(p.read_text(encoding="utf-8") for p in sorted((brain / "ops" / "morning").glob("*.md")))
    check("### Findings merged (1)" in notes and first in notes and stubs[0].name in notes,
          "stage B: the morning note lists the merged finding and the new document page")

    by_topic, by_customer, page = mcp(env, cfg_b, [("search", {"query": "finance cutover"}),
                                                   ("search", {"query": "phased rollout option", "customer": "Contoso Ltd"}),
                                                   ("get", {"id": "customers ~ Contoso Ltd ~ customer.md.docx"})])
    check("notes/Contoso Ltd/2026-01-12 Finance cutover.md" in by_topic, "stage B: search finds the note by topic")
    check("WEAK RESULTS: this query found only 1 page." in by_topic, "stage B: search says a one-page result is weak")
    # The search snippet wraps each matched word in brackets, so the finding's text is compared with them taken out.
    check("customers/Contoso Ltd/customer.md" in by_customer and FINDING in by_customer.replace("[", "").replace("]", ""),
          "stage B: search finds the merged finding, scoped to its customer")
    head = page.split("\n")
    check(head[0] == "[Manifold page] id: customers/Contoso Ltd/customer.md" and head[1].startswith("level: unverified | source: ")
          and head[2].startswith("revision: "), "stage B: get takes the mirror file's name and opens with id, level, source and revision")
    revision = head[2].split(": ", 1)[1]

    mcp(env, cfg_b, [("append_timeline", {"id": "customers/Contoso Ltd/customer.md",
                                          "entry": "Approach: [[patterns/phased-rollout]].", "based_on": revision}),
                     ("remember", {"text": "Written against an older version of the page.", "title": "Stale",
                                   "customer": "Contoso Ltd", "page": "customers/Contoso Ltd/customer.md",
                                   "based_on": "000000000000"})])
    r = run(env, "manifold-nightly.py", "--config", str(cfg_b))
    check(r.returncode == 0, "stage B: the second nightly merge exits 0 (%s)" % tail(r))
    log = (state / "logs" / "nightly.log").read_text(encoding="utf-8")
    check("merge: merged 1, held 1" in log, "stage B: the finding based on the current revision merged; the one based on an old revision was held")
    check("page changed since revision 000000000000" in (brain / "inbox" / "_held.md").read_text(encoding="utf-8"),
          "stage B: the held list gives the reason")
    (linked,) = mcp(env, cfg_b, [("get", {"id": "patterns/phased-rollout.md"})])
    check("## Linked from" in linked and "(customers/Contoso Ltd/customer.md)" in linked,
          "stage B: the pattern page lists the customer page that links to it")

    r = run(env, "manifold_undo.py", "--config", str(cfg_b), "--list")
    check(r.returncode == 0 and first in r.stdout, "stage B: the first merge is listed as one that can be undone (%s)" % tail(r))
    r = run(env, "manifold_undo.py", "--config", str(cfg_b), first)
    check(r.returncode == 0 and (brain / "inbox" / first).exists() and FINDING not in cust_page.read_text(encoding="utf-8"),
          "stage B: undo put the finding back in the inbox and took its line off the page (%s)" % tail(r))
    r = run(env, "manifold-nightly.py", "--config", str(cfg_b))
    log = (state / "logs" / "nightly.log").read_text(encoding="utf-8")
    check(r.returncode == 0 and "(undone on " in log and FINDING not in cust_page.read_text(encoding="utf-8"),
          "stage B: the undone finding is held by the next run, not merged again")

    r = subprocess.run([sys.executable, str(REPO / "tools" / "recall_check.py"), "--example"], capture_output=True,
                       text=True, encoding="utf-8", timeout=300, env=env)
    check(r.returncode == 0 and "keyword recall at 5: keyword 10/10, paraphrase 0/10, all 10/20" in r.stdout,
          "the recall check's example: keyword search finds every keyword question and no paraphrase (%s)" % tail(r))

    r = run(env, "manifold_doctor.py", "--config", str(cfg_b))
    check(r.returncode == 1 and "Work IQ: not registered" in r.stdout and "Keyword search works without it" in r.stdout,
          "stage B: with Work IQ absent the doctor says so (%s)" % tail(r))
    claude_dir = inst / "claude"
    claude_dir.mkdir()
    (claude_dir / ".claude.json").write_text(json.dumps(
        {"mcpServers": {"workiq": {"command": "npx", "args": ["-y", "@microsoft/workiq", "mcp"]}}}), encoding="utf-8")
    (claude_dir / "settings.json").write_text(json.dumps(
        {"permissions": {"allow": ["mcp__workiq__ask", "mcp__workiq__list_agents"]}}), encoding="utf-8")
    cfg["claude_config_dir"] = str(claude_dir)
    cfg_b.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
    r = run(env, "manifold_doctor.py", "--config", str(cfg_b))
    check(r.returncode == 0 and 'Work IQ: registered as "workiq"' in r.stdout and "ask and list_agents are pre-approved" in r.stdout,
          "stage B: with a registration and the two approvals in the settings it reads, the doctor reports ready (%s)" % tail(r))

    if os.name == "nt":
        deploy = REPO / "deploy"
        for ps1 in sorted(deploy.rglob("*.ps1")):
            parse = ("$e = $null; [void][System.Management.Automation.Language.Parser]::ParseFile('%s', [ref]$null, [ref]$e); "
                     "if ($e.Count) { $e | Out-String | Write-Host; exit 1 }") % str(ps1).replace("'", "''")
            p = subprocess.run(["powershell", "-NoProfile", "-Command", parse], capture_output=True, text=True, timeout=120, env=env)
            check(p.returncode == 0, "Windows: %s parses (%s)" % (ps1.name, (p.stdout + p.stderr).strip()[-200:]))
        p = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            str(deploy / "windows" / "run-manifold.ps1"), "-Job", "nightly", "-RepoDir", str(REPO),
                            "-ConfigPath", str(cfg_b), "-Python", sys.executable],
                           capture_output=True, text=True, timeout=300, env=env)
        check(p.returncode == 0, "Windows: run-manifold.ps1 ran the nightly merge (%s)" % (p.stdout + p.stderr).strip()[-200:])
        sched = state / "logs" / "scheduled-nightly.log"
        check(sched.exists() and "merge: merged 0" in sched.read_text(encoding="utf-8-sig"),
              "Windows: the scheduled log holds the run's output")
        # Windows resolves AppData from USERPROFILE, which is the blank home here, so PowerShell keeps its own
        # caches there. They are PowerShell's files, not Manifold's: check that is all they are, then take them out.
        appdata = home / "AppData"
        if appdata.exists():
            left = sorted(p.relative_to(home).as_posix() for p in appdata.rglob("*") if p.is_file())
            check(all("powershell" in x.lower() for x in left),
                  "Windows: all that went to AppData is PowerShell's own: %s" % left)
            shutil.rmtree(appdata)

    names = sorted(p.name for p in home.iterdir())
    check(names == sorted([".manifold", "Documents", "Manifold", "manifold-config.json", "manifold-instance"]),
          "nothing else was written to the home folder: %s" % names)
    shutil.rmtree(home, ignore_errors=True)
    print("CLEANROOM OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
