#!/usr/bin/env python3
"""Recipe check for a throwaway Windows machine: registers, runs and removes the scheduled tasks.

CI runs this. It runs the commands docs/setup.md shows, for real, in the form the page writes them
(powershell -NoProfile -ExecutionPolicy Bypass -File .\\deploy\\..., from the checkout):
  native  deploy/windows/register-manifold.ps1 for the nightly job and the sync job, Get-ScheduledTask,
          the registered action started exactly as Task Scheduler starts it, Start-ScheduledTask and
          Unregister-ScheduledTask; a relative -RepoDir with a trailing backslash and a relative -ConfigPath
          are stored as full paths, and that task runs from System32
  WSL     deploy/wsl/register-manifold.ps1 and the launcher it writes; with --wsl-distro NAME the launcher
          is also run inside that distribution; the page's Remove-Item line deletes each launcher; a relative
          -RepoDir is refused
It refuses to start if a task with one of its names already exists, so it can never replace a task of yours.
Exits 0 and prints RECIPES OK when every check holds.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SAMPLE = REPO / "examples" / "sample"
NIGHTLY, SYNC, OTHER = "Manifold Nightly", "Manifold Sync", "Manifold Recipe Check"
OWNER = {"owner_name": "Avery Stone", "timezone": "America/Chicago"}
READ = ("$t = Get-ScheduledTask -TaskName 'NAME'; $i = $t | Get-ScheduledTaskInfo; "
        "[pscustomobject]@{ State = [string]$t.State; Execute = $t.Actions[0].Execute; "
        "Arguments = $t.Actions[0].Arguments; Hidden = [bool]$t.Settings.Hidden; "
        "Triggers = (@($t.Triggers | ForEach-Object { $_.CimClass.CimClassName + '|' + [string]$_.StartBoundary "
        "+ '|' + [string]$_.Repetition.Interval }) -join ';'); LastResult = [string]$i.LastTaskResult } "
        "| ConvertTo-Json -Compress")


def check(cond, what):
    if not cond:
        raise SystemExit("RECIPES FAILED: " + what)
    print("ok  " + what)


def tail(r):
    return (r.stdout + r.stderr).strip()[-300:]


def powershell(*args, timeout=600, cwd=None):
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", *args], capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout, cwd=cwd)


def register(script, *args):
    """The page's line: powershell -NoProfile -ExecutionPolicy Bypass -File .\\deploy\\...\\register-manifold.ps1 ...,
    started from the checkout, with the script path exactly as the page writes it."""
    return powershell("-File", script, *args, cwd=str(REPO))


def ps_exact(line):
    """Run one PowerShell line exactly as a person types it: sent encoded, so no quoting layer touches it."""
    return powershell("-EncodedCommand", base64.b64encode(line.encode("utf-16-le")).decode("ascii"))


def ps(command):
    return powershell("-Command", command)


def task_exists(name):
    """True or False only when PowerShell answered cleanly. Anything else refuses, so a failed lookup can never
    read as "no task here" and let the check replace a task of yours."""
    r = ps("if (Get-ScheduledTask -TaskName '%s' -ErrorAction SilentlyContinue) { 'yes' } else { 'no' }" % name)
    answer = r.stdout.strip()
    if r.returncode != 0 or answer not in ("yes", "no"):
        raise SystemExit("RECIPES REFUSED: could not tell whether a task named '%s' exists (exit %s, %s)"
                         % (name, r.returncode, tail(r) or "no output"))
    return answer == "yes"


def task_state(name):
    return ps("[string](Get-ScheduledTask -TaskName '%s').State" % name).stdout.strip()


def read_task(name):
    r = ps(READ.replace("NAME", name))
    check(r.returncode == 0 and r.stdout.strip().startswith("{"),
          "Get-ScheduledTask -TaskName '%s' read the task back (%s)" % (name, tail(r)))
    t = json.loads(r.stdout)
    t["Triggers"] = [tuple(x.split("|")) for x in t["Triggers"].split(";") if x]    # (kind, start, repeat every)
    return t


def start_as_registered(t, cwd=None):
    """Start the registered action the way Task Scheduler does: the program, then its argument string, untouched."""
    return subprocess.run(t["Execute"] + " " + t["Arguments"], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=900, cwd=cwd)


def remove(name, launcher=None, job=None):
    r = ps("Unregister-ScheduledTask -TaskName '%s' -Confirm:$false" % name)
    check(r.returncode == 0 and not task_exists(name),
          "Unregister-ScheduledTask -TaskName '%s' -Confirm:$false removed it (%s)" % (name, tail(r)))
    if launcher:
        line = 'Remove-Item -LiteralPath "$env:LOCALAPPDATA\\Manifold\\manifold-%s.vbs"' % job
        r = ps_exact(line)
        check(r.returncode == 0 and not Path(launcher).exists(), "%s removed the launcher (%s)" % (line, tail(r)))


def merges(log: Path):
    return log.read_text(encoding="utf-8-sig", errors="replace").count("merge: merged") if log.exists() else 0


def scheduler_starts_it(name, log: Path):
    """Ask Task Scheduler itself to start the task. The task runs as the signed-in user, and a hosted runner
    may have no signed-in desktop, so the answer is reported, never required."""
    before = merges(log)
    r = ps("Start-ScheduledTask -TaskName '%s'" % name)
    started, deadline = False, time.time() + 120
    while r.returncode == 0 and not started and time.time() < deadline:
        time.sleep(3)
        started = merges(log) > before
    while task_state(name) == "Running" and time.time() < deadline + 300:
        time.sleep(3)
    print("note Start-ScheduledTask -TaskName '%s': accepted=%s, the scheduler ran the task by itself=%s, state %s (%s)"
          % (name, r.returncode == 0, started, task_state(name), tail(r) or "no output"))
    return started


def native(work: Path):
    lib, state = work / "Manifold Library", work / "state dir"
    shutil.copytree(SAMPLE / "brain", lib)
    cfg = work / "My Configs" / "manifold config.json"
    cfg.parent.mkdir()
    cfg.write_text(json.dumps(dict(OWNER, brain_dir=str(lib), state_dir=str(state))), encoding="utf-8")
    script = ".\\deploy\\windows\\register-manifold.ps1"
    common = ["-RepoDir", str(REPO), "-ConfigPath", str(cfg), "-Python", sys.executable]

    r = register(script, "-Job", "nightly", *common)
    check(r.returncode == 0 and "Registered: " + NIGHTLY in r.stdout,
          "native: register-manifold.ps1 -Job nightly registered the task (%s)" % tail(r))
    t = read_task(NIGHTLY)
    check(t["Execute"] == "powershell.exe" and "run-manifold.ps1" in t["Arguments"] and str(cfg) in t["Arguments"]
          and t["Hidden"] is True, "native: the task is hidden and its action names the run script and the config")
    check(len(t["Triggers"]) == 1 and "Daily" in t["Triggers"][0][0] and "T03:30:00" in t["Triggers"][0][1],
          "native: one trigger, every day at 3:30 AM (%s)" % t["Triggers"])
    r = start_as_registered(t)
    log = state / "logs" / "scheduled-nightly.log"
    check(r.returncode == 0 and merges(log) == 1,
          "native: the registered action, started as Task Scheduler starts it, ran the nightly merge from folders "
          "with spaces (%s)" % tail(r))
    check((state / "index.db").exists(), "native: the index is in the state folder the config names")
    started = scheduler_starts_it(NIGHTLY, log)
    remove(NIGHTLY)

    r = register(script, "-Job", "sync", *common)
    check(r.returncode == 0 and "Registered: " + SYNC in r.stdout,
          "native: register-manifold.ps1 -Job sync registered the task (%s)" % tail(r))
    t = read_task(SYNC)
    check(len(t["Triggers"]) == 2 and any("Logon" in k for k, _, _ in t["Triggers"])
          and all(every == "PT30M" for _, _, every in t["Triggers"]),
          "native: the sync task has two triggers, one at logon, both repeating every 30 minutes (%s)" % t["Triggers"])
    r = start_as_registered(t)
    check(r.returncode == 0, "native: the registered sync action ran and exited clean with no stores set (%s)" % tail(r))
    remove(SYNC)

    r = register(script, "-Job", "nightly", "-TaskName", OTHER, *common)
    check(r.returncode == 0 and "Registered: " + OTHER in r.stdout and not task_exists(NIGHTLY),
          "native: -TaskName registers under the name given and leaves the default name alone (%s)" % tail(r))
    remove(OTHER)

    # Relative paths, typed from where a person stands, and a trailing backslash: the task must hold full paths
    # with no \" in its argument string, and run from System32, where Task Scheduler starts it.
    system32 = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "System32")
    full = str(REPO / "deploy" / "windows" / "register-manifold.ps1")
    for where, how, args in ((REPO, script, ["-RepoDir", ".\\", "-ConfigPath", str(cfg)]),
                             (cfg.parent, full, ["-RepoDir", str(REPO) + "\\", "-ConfigPath", cfg.name])):
        r = powershell("-File", how, "-Job", "nightly", "-TaskName", OTHER, *args, "-Python", sys.executable,
                       cwd=str(where))
        check(r.returncode == 0 and "Registered: " + OTHER in r.stdout,
              "native: registered with %s %s, from %s (%s)" % (args[0], args[1], where.name, tail(r)))
        t = read_task(OTHER)
        held = dict(re.findall(r'-(RepoDir|ConfigPath) "([^"]*)"', t["Arguments"]))
        # the same folder and file, compared as files: Windows may write a temp folder's short or long name
        check(set(held) == {"RepoDir", "ConfigPath"} and all(os.path.isabs(v) for v in held.values())
              and os.path.samefile(held["RepoDir"], REPO) and os.path.samefile(held["ConfigPath"], cfg)
              and '\\"' not in t["Arguments"],
              "native: the task holds the full paths, with no backslash before a closing quote (%s)" % held)
        before = merges(log)
        r = start_as_registered(t, cwd=system32)
        check(r.returncode == 0 and merges(log) == before + 1,
              "native: that task, started from System32, ran the nightly merge (%s)" % tail(r))
        remove(OTHER)
    return started


def wsl_bash(distro, script):
    """Run a bash script inside the distribution. It goes in over stdin as bytes, so nothing is quoted twice
    and no line ending is rewritten."""
    r = subprocess.run(["wsl.exe", "-d", distro, "--exec", "bash", "-s"], input=script.encode("utf-8"),
                       capture_output=True, timeout=900)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def wsl_recipe(distro):
    script = ".\\deploy\\wsl\\register-manifold.ps1"
    repo, base = "/home/you/Manifold", "/home/you/manifold check"       # stand-ins when nothing is run
    if distro:
        rc, home, err = wsl_bash(distro, 'printf %s "$HOME"')
        check(rc == 0 and home.startswith("/"), "WSL: the distribution %s answers (%s)" % (distro, (home + err)[-200:]))
        rc, repo, err = wsl_bash(distro, "wslpath -a '%s'" % str(REPO).replace("\\", "/"))
        repo, base = repo.strip(), home + "/manifold check"
        check(rc == 0 and repo.startswith("/"), "WSL: the checkout is visible inside the distribution at %s" % repo)
        config = json.dumps(dict(OWNER, brain_dir=base + "/lib", state_dir=base + "/state"))
        rc, out, err = wsl_bash(distro, "\n".join([
            "set -e",
            "export DEBIAN_FRONTEND=noninteractive",
            "apt-get update",
            "apt-get install -y python3 python3-openpyxl python3-docx tzdata",
            "rm -rf '%s' && mkdir -p '%s'" % (base, base),
            "cp -r '%s/examples/sample/brain' '%s/lib'" % (repo, base),
            "cat > '%s/config.json' <<'JSON'" % base, config, "JSON",
            "python3 --version", ""]))
        check(rc == 0, "WSL: apt-get install -y python3 python3-openpyxl python3-docx tzdata ran, and the sample library and a "
                       "config are in a folder with a space (%s)" % (out + err).strip()[-200:])
    paths = ["-RepoDir", repo, "-ConfigPath", base + "/config.json", "-StateDir", base + "/state"]
    paths += ["-Distro", distro or "Ubuntu"]

    for job, name in (("nightly", NIGHTLY), ("sync", SYNC)):
        r = register(script, "-Job", job, *paths)
        check(r.returncode == 0 and "Registered: " + name in r.stdout,
              "WSL: register-manifold.ps1 -Job %s registered the task (%s)" % (job, tail(r)))
        t = read_task(name)
        launcher = next((ln.split("Launcher: ", 1)[1].strip() for ln in r.stdout.splitlines()
                         if ln.startswith("Launcher: ")), "")
        text = Path(launcher).read_text(encoding="ascii") if launcher else ""
        check(t["Execute"] == "wscript.exe" and launcher and launcher in t["Arguments"]
              and "wsl.exe -d %s -- bash -lc" % (distro or "Ubuntu") in text and base + "/config.json" in text,
              "WSL: the %s task starts its launcher, and the launcher names the distribution and the config" % job)
        if distro:
            r = start_as_registered(t)
            rc, seen, err = wsl_bash(distro, "\n".join([
                "set -e",
                "cat '%s/state/logs/scheduled-%s.log'" % (base, job),
                "test -f '%s/state/index.db' && echo INDEX-BUILT" % base, ""]))
            if job == "nightly":
                check(r.returncode == 0 and seen.count("merge: merged") == 1 and "INDEX-BUILT" in seen,
                      "WSL: the registered launcher ran the nightly merge inside %s, from a folder with a space (%s)"
                      % (distro, (seen + err).strip()[-200:]))
            else:
                check(r.returncode == 0 and rc == 0, "WSL: the registered launcher ran the sync job inside %s and "
                      "its log was written (%s)" % (distro, (seen + err).strip()[-200:]))
        remove(name, launcher, job)
    r = register(script, "-Job", "nightly", "-TaskName", OTHER, "-RepoDir", "Manifold", *paths[2:])
    said = "".join((r.stdout + r.stderr).split())            # PowerShell wraps an error to the console width
    check(r.returncode != 0 and "-RepoDirmustbeafullpathasthedistributionseesit" in said and not task_exists(OTHER),
          "WSL: a relative -RepoDir is refused with a message saying what to type, and no task is registered (%s)"
          % tail(r)[-120:])
    if not distro:
        print("note WSL: no distribution was named, so the launchers were written and read but not run")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Register, run and remove Manifold's scheduled tasks on a throwaway Windows machine.")
    ap.add_argument("--wsl-distro", help="also run the WSL launchers inside this installed distribution, for example Ubuntu-24.04")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if os.name != "nt":
        raise SystemExit("RECIPES REFUSED: this check needs Windows Task Scheduler.")
    for name in (NIGHTLY, SYNC, OTHER):
        if task_exists(name):
            raise SystemExit("RECIPES REFUSED: a task named '%s' already exists here. This check registers and removes "
                             "tasks under that name, so it only runs on a throwaway machine." % name)
    work = Path(tempfile.mkdtemp(prefix="manifold recipes "))
    print("work folder: %s" % work)
    started = native(work)
    wsl_recipe(a.wsl_distro)
    shutil.rmtree(work, ignore_errors=True)
    print("the scheduler started the task by itself on this machine: %s" % ("yes" if started else "no"))
    print("RECIPES OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
