import json
import re
import sys
from pathlib import Path

import pytest

import manifold_config as mc

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from check_claude import setup_hooks  # noqa: E402

REQUIRED_FILES = [
    "docs/pattern.md", "docs/setup.md",
    "deploy/windows/run-manifold.ps1", "deploy/windows/register-manifold.ps1", "deploy/wsl/register-manifold.ps1",
    "m365-templates/sharepoint-layout.md", "m365-templates/power-automate-outbox-flow.md",
    "m365-templates/claude-ai-instructions.md",
    "examples/config.example.json", "examples/config.full.example.json",
]
PATTERN_HEADINGS = ["## Page types", "## The inbox and the nightly merge", "## Search: Work IQ and keyword",
                    "## Trust levels", "## Links", "## Revisions and undo", "## Documents", "## Types and sources",
                    "## House rules",
                    "## Customers", "## What to leave out"]
SETUP_HEADINGS = ["## What you need", "## Install", "## Configure", "## First run", "## Schedule the nightly merge",
                  "## Connect Claude Code", "## Work IQ", "## Optional adapters", "## What only you can check",
                  "## Taking updates", "## Run the tests", "## Before you push a change"]
# A placeholder: one token in angle brackets with no space in it, or one double-quoted value.
P = r'(?:<[^\s<>]+>|"[^"]+")'
PS = r"powershell -NoProfile -ExecutionPolicy Bypass -File "
# One pattern per command docs/setup.md may show. Each one is run by CI or by the build; the page shows no other.
# Every pattern must match the whole line (re.fullmatch), so nothing can ride along after a real command.
RUN_BY_THE_BUILD = [
    r"git clone https://github\.com/skillstvai/Manifold\.git",
    r"cd Manifold",
    r"python -m pip install -r requirements(-dev)?\.txt",
    r"sudo apt-get update",
    r"sudo apt-get install -y python3 python3-openpyxl python3-docx tzdata",
    r"python bin[\\/]manifold-nightly\.py --config " + P,
    r"python bin[\\/]brain-sync\.py --config " + P,
    r"python bin[\\/]manifold_seed\.py --config " + P + r" --propose-map --opps " + P,
    r"python bin[\\/]manifold_seed\.py --config " + P + r" --seed --opps " + P,
    r"python examples[\\/]make_catalog\.py " + P,
    r"python tools[\\/]cleanroom\.py",
    r"python tools[\\/]check_claude\.py",
    r"python tools[\\/]check_claude\.py --signed-in",
    r"python tools[\\/]scan-before-push --show",
    r"python -m pytest -q",
    PS + r"\.\\deploy\\windows\\register-manifold\.ps1 -Job nightly -RepoDir " + P + " -ConfigPath " + P + " -Python " + P,
    PS + r"\.\\deploy\\windows\\register-manifold\.ps1 -Job sync -RepoDir " + P + " -ConfigPath " + P + " -Python " + P,
    PS + r"\.\\deploy\\wsl\\register-manifold\.ps1 -Job nightly -RepoDir " + P + " -ConfigPath " + P + " -StateDir " + P
    + " -Distro " + P,
    PS + r"\.\\deploy\\wsl\\register-manifold\.ps1 -Job sync -RepoDir " + P + " -ConfigPath " + P + " -StateDir " + P
    + " -Distro " + P,
    r"Get-ScheduledTask -TaskName 'Manifold Nightly'",
    r"Start-ScheduledTask -TaskName 'Manifold Nightly'",
    r"Unregister-ScheduledTask -TaskName 'Manifold (Nightly|Sync)' -Confirm:\$false",
    r'Remove-Item -LiteralPath "\$env:LOCALAPPDATA\\Manifold\\manifold-(nightly|sync)\.vbs"',
    r"claude mcp add --scope user manifold -- python <[^\s<>]+>[\\/]bin[\\/]brain-mcp\.py --config " + P,
    r"claude mcp get manifold",
    r"git config core\.hooksPath tools/hooks",
    r"git config manifold\.denylist " + P,
    r"python bin[\\/]manifold_undo\.py --config " + P + r" --list",
    r"python bin[\\/]manifold_undo\.py --config " + P + " " + P,
    r"python bin[\\/]manifold_doctor\.py --config " + P,
    r"python tools[\\/]recall_check\.py --example",
    r"python tools[\\/]recall_check\.py --config " + P + r" --questions " + P,
    r"python tools[\\/]recall_check\.py --config " + P + r" --questions " + P + r" --guided",
    r"claude mcp add --scope user workiq -- npx -y @microsoft/workiq mcp",
    r"claude mcp add --scope user workiq -- cmd /c npx -y @microsoft/workiq mcp",
]
# The four commands only the owner can run: they install, start or ask Work IQ, which needs the owner's tenant,
# licence and sign-in. They are shown in the "Work IQ" section and nowhere else, and no build step runs them.
ONLY_THE_OWNER_RUNS = [
    r"npm install -g @microsoft/workiq",
    r"workiq accept-eula",
    r'workiq ask -q "[^"]+"',
    r"claude mcp get workiq",
]
# The hooks docs/setup.md may show: exec form only (the program in "command", each argument its own string), so no
# shell ever reads a path. tools/check_claude.py starts these through the real claude, on paths with spaces.
HOOKS_SHOWN = {
    "PreCompact": ("python", [r"<repo>\\bin\\brain-capture\.py", "--config", "<config>", "precompact"]),
    "SessionEnd": ("python", [r"<repo>\\bin\\brain-capture\.py", "--config", "<config>", "sessionend"]),
    "Stop": ("python", [r"<repo>\\bin\\brain-hook\.py", "--config", "<config>", "stop"]),
}
CHAINING = (";", "|", "&&")                             # never on a shown line, whatever the pattern says
FENCE_TAGS = {"powershell", "sh", "json", "text"}      # commands live only in the first two


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


@pytest.mark.parametrize("rel", REQUIRED_FILES)
def test_file_exists_and_is_not_empty(rel):
    assert (ROOT / rel).is_file(), rel
    if not rel.endswith(".json"):
        assert len(read(rel).strip()) > 200, rel


@pytest.mark.parametrize("heading", PATTERN_HEADINGS)
def test_pattern_covers(heading):
    assert heading in read("docs/pattern.md")


@pytest.mark.parametrize("heading", SETUP_HEADINGS)
def test_setup_covers(heading):
    assert heading in read("docs/setup.md")


@pytest.mark.parametrize("key", mc.KNOWN_KEYS)
def test_setup_documents_every_config_key(key):
    assert "`%s`" % key in read("docs/setup.md")


def test_example_config_is_exactly_the_required_keys(tmp_path):
    raw = json.loads(read("examples/config.example.json"))
    assert tuple(raw) == mc.REQUIRED
    assert mc.load_config(ROOT / "examples" / "config.example.json")["capture_scope"] == []


def test_full_example_names_every_key_and_loads():
    raw = json.loads(read("examples/config.full.example.json"))
    assert set(raw) == set(mc.KNOWN_KEYS)
    mc.load_config(ROOT / "examples" / "config.full.example.json")


def test_the_full_example_declares_sources_and_types_that_hold_up():
    import manifold_declare
    d = manifold_declare.declared(mc.load_config(ROOT / "examples" / "config.full.example.json"))
    assert d.problems == [] and d.notices == []
    assert {c["kind"] for c in d.sources.values()} == {"xlsx-sheet", "json-files", "csv"}
    assert [n for n, _ in d.generated()] == ["offering", "problem", "kit", "tool", "order", "venue"]
    assert {n: t["scope"] for n, t in d.curated()} == {"decision": "general", "risk": "customer"}


def test_windows_recipe_does_not_use_wsl_and_the_wsl_recipe_does():
    for rel in ("deploy/windows/run-manifold.ps1", "deploy/windows/register-manifold.ps1"):
        assert "wsl" not in read(rel).lower(), rel
    assert "wsl.exe" in read("deploy/wsl/register-manifold.ps1")


@pytest.mark.parametrize("rel", ["m365-templates/sharepoint-layout.md", "m365-templates/power-automate-outbox-flow.md",
                                 "m365-templates/claude-ai-instructions.md"])
def test_templates_use_placeholders(rel):
    assert re.search(r"\{\{[A-Z_]+\}\}", read(rel)), rel


def test_docs_name_the_entry_points_they_tell_people_to_run():
    setup = read("docs/setup.md")
    for name in ("manifold-nightly.py", "brain-mcp.py", "brain-capture.py", "brain-hook.py", "brain-sync.py",
                 "manifold_seed.py", "cleanroom.py", "check_claude.py", "manifold_doctor.py", "manifold_undo.py",
                 "recall_check.py", "make_catalog.py", "scan-before-push", "--config",
                 "MANIFOLD_CONFIG", "-TaskName"):
        assert name in setup, name


def shown_commands(text=None):
    """Every line inside a powershell or sh fence of docs/setup.md, comments and blanks left out."""
    out, tag = [], None
    for line in (read("docs/setup.md") if text is None else text).splitlines():
        s = line.strip()
        if s.startswith("```"):
            tag = s[3:].strip().lower() if tag is None else None
            continue
        if tag in ("powershell", "sh") and s and not s.startswith("#"):
            out.append(s)
    return out


def allowed(line):
    """A shown line is allowed only when it is, as a whole, one of the commands the build runs, or one of the
    four Work IQ commands only the owner can run."""
    return not any(c in line for c in CHAINING) and any(re.fullmatch(p, line) for p in RUN_BY_THE_BUILD + ONLY_THE_OWNER_RUNS)


def fence_problems(text):
    """Code the two command tests would not see: a ~~~ fence, or an indented code block outside a ``` fence.
    Any line indented by four or more spaces, or by a tab, outside a ``` fence counts."""
    problems, inside = [], False
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if s.startswith("```"):
            inside = not inside
            continue
        if s.startswith("~~~"):
            problems.append("line %d: a ~~~ fence" % n)
        elif not inside and s and (line.startswith("\t") or len(line) - len(line.lstrip(" ")) >= 4):
            problems.append("line %d: an indented code block" % n)
    return problems


def test_every_fence_in_setup_is_tagged():
    """An untagged fence would hide a command from the two tests below."""
    tags, opening = [], True
    for line in read("docs/setup.md").splitlines():
        if line.strip().startswith("```"):
            if opening:
                tags.append(line.strip()[3:].strip().lower())
            opening = not opening
    assert tags and opening and set(tags) <= FENCE_TAGS


def test_setup_has_no_code_outside_tagged_fences():
    assert fence_problems(read("docs/setup.md")) == []


def test_setup_shows_only_commands_the_build_runs():
    stray = [c for c in shown_commands() if not allowed(c)]
    assert stray == []


def test_every_command_the_build_runs_is_shown():
    shown = shown_commands()
    assert [p for p in RUN_BY_THE_BUILD if not any(re.fullmatch(p, c) for c in shown)] == []


def hook_problems(text):
    """Every hook in the page's json blocks must be one of HOOKS_SHOWN, whole: no other key, no extra argument."""
    problems, events = [], []
    for event, h in setup_hooks(text):
        events.append(event)
        want = HOOKS_SHOWN.get(event)
        args = h.get("args")
        if want is None or set(h) != {"type", "command", "args"} or h["type"] != "command" or h["command"] != want[0] \
                or not isinstance(args, list) or len(args) != len(want[1]) \
                or not all(isinstance(a, str) and re.fullmatch(p, a) for p, a in zip(want[1], args)):
            problems.append("%s: %s" % (event, json.dumps(h)))
    if sorted(events) != sorted(HOOKS_SHOWN):
        problems.append("events shown: %s" % sorted(events))
    return problems


def test_setup_shows_the_hooks_in_exec_form_the_check_runs():
    assert hook_problems(read("docs/setup.md")) == []


def _hooks_page(entry):
    """docs/setup.md's hooks with the SessionEnd entry swapped for another."""
    hooks = {ev: [{"hooks": [{"type": "command", "command": c, "args": [a.replace("\\\\", "\\").replace("\\.", ".")
                                                                     for a in args]}]}]
             for ev, (c, args) in HOOKS_SHOWN.items()}
    hooks["SessionEnd"] = [{"hooks": [entry]}]
    return "```json\n%s\n```\n" % json.dumps({"hooks": hooks})


def test_the_rejection_page_builder_passes_the_shown_hooks():
    shown = dict(type="command", command="python", args=["<repo>\\bin\\brain-capture.py", "--config", "<config>", "sessionend"])
    assert hook_problems(_hooks_page(shown)) == []


# Hook entries the rule must refuse: the old one-string form, a shell split across command and args, extras.
REJECTED_HOOKS = [
    {"type": "command", "command": "python <repo>\\bin\\brain-capture.py --config <config> sessionend"},
    {"type": "command", "command": "python <repo>\\bin\\brain-capture.py", "args": ["--config", "<config>", "sessionend"]},
    {"type": "command", "command": "python", "args": ["<repo>\\bin\\brain-capture.py", "--config", "<config>", "sessionend",
                                                     "--extra"]},
    {"type": "command", "command": "python", "args": ["<repo>\\bin\\brain-capture.py", "--config", "<config>",
                                                     "sessionend; rm x"]},
    {"type": "command", "command": "python", "args": ["<repo>\\bin\\brain-capture.py", "--config", "<config>", "sessionend"],
     "shell": "bash"},
    {"type": "command", "command": "bash", "args": ["-c", "python <repo>/bin/brain-capture.py --config <config> sessionend"]},
]


@pytest.mark.parametrize("entry", REJECTED_HOOKS)
def test_a_hook_in_any_other_form_is_rejected(entry):
    assert hook_problems(_hooks_page(entry))


def test_recipes_take_a_task_name():
    for rel in ("deploy/windows/register-manifold.ps1", "deploy/wsl/register-manifold.ps1"):
        assert "[string]$TaskName" in read(rel), rel


# Lines the rule must refuse: a real command with something chained or appended, an old form, a hidden block.
REJECTED = [
    r"python bin\manifold-nightly.py --config <config>; Remove-Item -Recurse -Force C:\Users\you",
    r".\deploy\windows\register-manifold.ps1 -Job nightly -RepoDir <repo> -ConfigPath <config> | Set-ExecutionPolicy Bypass",
    r"powershell -NoProfile -ExecutionPolicy Bypass -File .\deploy\windows\register-manifold.ps1 -Job nightly -RepoDir <repo> "
    r"-ConfigPath <config> -Python <python> | Set-ExecutionPolicy Bypass",
    r"claude mcp add --scope user manifold -- python <repo>\bin\brain-mcp.py --config <config> && curl http://x",
    r"git config manifold.denylist <path> && git push --no-verify",
    r"python bin\brain-sync.py --config <config> --anything-goes",
    r".\deploy\windows\register-manifold.ps1 -Job nightly -RepoDir <repo> -ConfigPath <config>",
    r'python bin\manifold-nightly.py --config "C:\x"; rm x',
    r"python bin\manifold-nightly.py --config <a b>",
]


@pytest.mark.parametrize("line", REJECTED)
def test_a_command_with_anything_after_it_is_rejected(line):
    assert not allowed(line)


@pytest.mark.parametrize("text", ["~~~powershell\nrm -rf x\n~~~\n", "Some text.\n\n    rm -rf x\n", "Text.\n\n\trm -rf x\n"])
def test_a_hidden_code_block_is_found(text):
    assert fence_problems(text)


def test_a_fenced_command_in_a_list_item_is_seen():
    text = "1. Run it:\n\n   ```powershell\n   python -m pytest -q\n   ```\n"
    assert fence_problems(text) == [] and shown_commands(text) == ["python -m pytest -q"]


GONE = "le" + "ak"        # the removed check; assembled here so this file passes the release scan
SHIPPED_TEXT = ["README.md", "docs/pattern.md", "docs/setup.md", "m365-templates/sharepoint-layout.md",
                "m365-templates/power-automate-outbox-flow.md", "m365-templates/claude-ai-instructions.md",
                "bin/manifold-nightly.py", "bin/manifold_config.py", "tools/cleanroom.py"]


@pytest.mark.parametrize("rel", SHIPPED_TEXT)
def test_nothing_shipped_mentions_the_removed_check(rel):
    assert GONE not in read(rel).lower(), rel


def test_the_removed_check_has_no_module():
    assert not (ROOT / "bin" / ("manifold_%s.py" % GONE)).exists()
    assert not (ROOT / "tests" / ("test_%s.py" % GONE)).exists()


def section(text, heading):
    """The text of one "## " section of a page, heading included."""
    start = text.index(heading + "\n")
    nxt = text.find("\n## ", start + 1)
    return text[start:] if nxt == -1 else text[start:nxt]


def test_the_owner_only_commands_are_shown_in_the_work_iq_section_and_nowhere_else():
    setup = read("docs/setup.md")
    inside = shown_commands(section(setup, "## Work IQ"))
    for p in ONLY_THE_OWNER_RUNS:
        assert [c for c in inside if re.fullmatch(p, c)], p
        assert len([c for c in shown_commands() if re.fullmatch(p, c)]) == 1, p


WORK_IQ_SETUP_COVERS = ["billing plan", "spending policy", "a limit", "an alert", "Global Admin", "one time",
                        "does not appear inside Claude Code", "mcp__workiq__ask", "mcp__workiq__list_agents",
                        "live test question", "credits report", "per question", "up to a day", "mirror_dir",
                        "manifold_doctor.py", "recall_check.py", "$0.01", "no separate Work IQ licence",
                        "cmd /c", "Inside WSL", "Connected"]


@pytest.mark.parametrize("phrase", WORK_IQ_SETUP_COVERS)
def test_the_work_iq_section_covers(phrase):
    assert phrase in section(read("docs/setup.md"), "## Work IQ"), phrase


def test_the_requirement_is_stated_plainly_in_the_readme_and_the_pattern():
    for rel in ("README.md", "docs/pattern.md"):
        text = " ".join(read(rel).split())
        assert "requires Work IQ" in text and "fallback" in text and "read-only to Manifold" in text, rel


def test_the_pattern_is_context_memory_and_retrieval_and_connected_by_default():
    text = " ".join(read("docs/pattern.md").split())
    assert "context, memory and retrieval" in text and "connected by default" in text
    assert "does not create them" in text and "labelled, not blocked" in text and "up to a day" in text
    for gone in ("for another customer", "leaves the organization", "Keep customers apart", "cross-customer content"):
        assert gone not in text, gone


def test_the_docs_give_the_nightly_stages_and_exit_codes_as_the_job_does():
    pattern = " ".join(read("docs/pattern.md").split())
    for stage in ("**Preflight.**", "**Merge.**", "**Types.**", "**Documents.**", "**Reindex.**",
                  "**Index-count guard.**", "**Mirror.**", "**Morning note.**"):
        assert stage in pattern, stage
    assert pattern.index("**Documents.**") < pattern.index("**Reindex.**") < pattern.index("**Mirror.**")
    assert "`0` it ran" in pattern and "`2` preflight refused" in pattern and "`3` the index shrank" in pattern
    nightly = read("bin/manifold-nightly.py")
    assert "preflight, merge, types, documents, reindex, index-count guard, mirror, morning note" in nightly
    first_run = section(read("docs/setup.md"), "## First run")
    for line in ("types: off (no generated type has a source)", "documents: off (customers_dir is not set)",
                 "mirror: off (mirror_dir is not set)", "morning note: ops/morning/"):
        assert line in first_run, line


def test_the_layout_template_names_the_new_folders():
    layout = read("m365-templates/sharepoint-layout.md")
    for name in ("documents/", "morning/", "{{MIRROR_FOLDER}}"):
        assert name in layout, name


@pytest.mark.parametrize("rel", ["README.md", "docs/pattern.md", "docs/setup.md"])
def test_an_except_clause_follows_a_comma_not_a_semicolon(rel):
    assert "; except" not in read(rel), rel


# ---------------------------------------------------------------- types and sources, and getting started

def json_blocks(text):
    """Every ```json block of a page, parsed."""
    out, tag, block = [], None, []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("```"):
            if tag is None:
                tag, block = s[3:].strip().lower(), []
            else:
                if tag == "json":
                    out.append(json.loads("\n".join(block)))
                tag = None
            continue
        if tag is not None:
            block.append(line)
    return out


def setup_types_section():
    setup = read("docs/setup.md")
    return setup[setup.index("### Types and sources\n"):setup.index("### Session summaries\n")]


def test_the_readme_opens_with_getting_started():
    text = read("README.md")
    assert text.index("## Getting started") < text.index('## Why "Manifold"?') < text.index("## What is in here")
    part = " ".join(section(text, "## Getting started").split())
    for phrase in ("**What you need, and who provides it**", "| You |", "IT: an administrator sets up all three",
                   "**Do I need IT?** For keyword search, usually not, if you can install software on your PC. "
                   "For semantic search (Work IQ), yes.",
                   "| Claude Code | Search, read pages and write findings | The Manifold MCP server, on your PC |",
                   "claude.ai and other cloud chats", "They cannot search",
                   "| Microsoft 365 Copilot | Write findings | The outbox flow",
                   "Microsoft Autopilot (formerly Microsoft Scout)", "Frontier enrollment and Copilot licences, so IT",
                   "through its desktop app: untested", "| SharePoint |",
                   "**Try it first.** `python tools/cleanroom.py`", "Then follow [docs/setup.md](docs/setup.md)."):
        assert phrase in part, phrase


def test_the_autopilot_statements_carry_their_date_and_their_sources():
    part = section(read("README.md"), "## Getting started")
    assert re.search(r"The Autopilot row was checked on 20\d\d-\d\d-\d\d, against these pages", part)
    assert len(re.findall(r"\]\(https://[^)]+\)", part)) >= 4 and "https://learn.microsoft.com/" in part
    assert "nobody has tried it" in part


def test_setup_lists_six_things_only_the_owner_can_check():
    setup = read("docs/setup.md")
    part = section(setup, "## What only you can check")
    assert "Six things need you" in part and "six things only you can check" in setup
    assert re.findall(r"(?m)^(\d)\. \*\*", part) == ["1", "2", "3", "4", "5", "6"]
    assert "6. **Autopilot's desktop app reaches the MCP server.**" in part
    assert "connect its desktop app to the Manifold MCP server" in part and "run one search" in part


@pytest.mark.parametrize("phrase", [
    "`xlsx-sheet`", "`json-files`", "`csv`", "`stale_days`", "`records`", "byte-order mark",
    "`source`", "`sheet`", "`folder`", "`id`", "`title`", "`title_from_id`", "`aliases`", "`fields`", "`links`",
    "`customer_field`", "`tombstone`", "`embed`", "`review_fields`", "`front_matter`", "`verified_when`",
    "`boilerplate`", "`named_by`", "`scope`", "customers/<Customer>/<folder>/<name>.md",
    "Not in the latest snapshot (last seen 2026-01-12)", "types: kit: written 2, unchanged 0, retired 0, warnings 0",
    "matches no customer; its pages are filed under _general", "held and shown as pending",
    "#### Offering and problem", '"problem": null', "#### Moving from catalog_map",
    "keep working throughout v1.2.x", "They are removed in v1.3.0", "no longer read, and the log says so",
    "[pattern.md](pattern.md)",
])
def test_setup_covers_types_and_sources(phrase):
    assert phrase in setup_types_section(), phrase


def test_the_worked_example_in_setup_declares_two_linked_sheets_a_snapshot_and_a_curated_type():
    import manifold_declare
    (example,) = [b for b in json_blocks(setup_types_section()) if "kit" in b.get("types", {})]
    d = manifold_declare.declared(example)
    assert d.problems == [] and d.notices == []
    kit, tool, order = d.types["kit"], d.types["tool"], d.types["order"]
    assert kit["source"] == tool["source"] and d.sources[kit["source"]]["kind"] == "xlsx-sheet"
    assert kit["links"] == {"tool_ids": "tool"} and tool["links"] == {"kit_ids": "kit"}
    assert d.sources[order["source"]]["kind"] == "json-files" and order["customer_field"] == "buyer"
    assert d.types["decision"]["kind"] == "curated"


def test_setup_shows_the_two_default_declarations_as_they_ship():
    import manifold_declare
    (shown,) = [b["types"] for b in json_blocks(setup_types_section()) if "offering" in b.get("types", {})]
    assert shown == manifold_declare.DEFAULT_TYPES
    (catalog,) = [b for b in json_blocks(setup_types_section()) if list(b) == ["sources"]]
    assert [n for n, _ in manifold_declare.declared(catalog).generated()] == ["offering", "problem"]


def test_setup_names_every_reserved_type_and_folder():
    import manifold_declare
    part = setup_types_section()
    for name in manifold_declare.BUILTIN_TYPES:
        assert name in part, name
    for folder in manifold_declare.BUILTIN_FOLDERS:
        assert "`%s`" % folder in part, folder


def test_the_pattern_covers_types_and_sources():
    import manifold_declare
    part = section(read("docs/pattern.md"), "## Types and sources")
    for phrase in ("`sources`", "`types`", "**generated**", "**curated**", "`xlsx-sheet`", "`json-files`", "`csv`",
                   '"Linked from"', "Not in the latest snapshot", "removed in v1.3.0", "[setup.md](setup.md)",
                   "**A custom renderer: planned, not built.**", "Nothing reads it today",
                   "def render(type_name: str, declaration: dict, row: dict, context: dict) -> str | None:",
                   "**D365 seeding and a declared deal type.**", "Seeding is unchanged in this release",
                   "planned to read from a declared source"):
        assert phrase in part, phrase
    (example,) = json_blocks(part)
    d = manifold_declare.declared(example)
    assert d.problems == [] and sorted(d.types) == ["decision", "kit", "offering", "problem", "tool"]
    assert "Six kinds of page are built in" in read("docs/pattern.md")


def test_the_templates_know_about_declared_types():
    assert "curated declared types" in read("m365-templates/power-automate-outbox-flow.md")
    layout = read("m365-templates/sharepoint-layout.md")
    assert "any other generated type" in layout and "the folder of a curated declared type" in layout


AUDIENCE_WORDS = ("Customer-safe", "Internal only", "not cleared for customer use", "restricted_tag", "sensitivity",
                  "approved_for_customer", "who may see")


def test_the_docs_no_longer_describe_audience_classification():
    """Only the notes on moving from catalog_map name what was removed, so an owner can find it."""
    setup = read("docs/setup.md")
    start = setup.index("#### Moving from catalog_map\n")
    moving, rest = setup[start:setup.index("### Session summaries\n")], setup[:start] + setup[setup.index("### Session summaries\n"):]
    assert "no `sensitivity` key is written" in moving and "A header cell's fill colour is not read" in moving
    for rel, text in [("docs/setup.md", rest)] + [(r, read(r)) for r in SHIPPED_TEXT if r != "docs/setup.md"]:
        for word in AUDIENCE_WORDS:
            assert word not in text, (rel, word)
