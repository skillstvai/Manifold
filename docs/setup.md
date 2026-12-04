# Setting up Manifold

This page takes you from nothing to a library that merges its inbox every night and a Claude Code that can search it. Read [pattern.md](pattern.md) first if you want the idea before the steps.

How commands are written here: each command is on its own line in a `powershell` block (a Windows PowerShell window) or an `sh` block (a shell inside your WSL distribution). A word in angle brackets is a placeholder for your own value: `<repo>` is the folder you cloned Manifold into, `<config>` is your config file, `<state>` is the state folder, `<python>` is the full path of `python.exe`, `<distro>` is a WSL distribution's name, `<export.json>` is a D365 export, `<catalog.xlsx>` is where the example catalog is written, `<finding>` is the name of an inbox file, `<questions.json>` is a question set for the recall check. If one of your paths holds a space, put it in double quotes when you type it on a command line; inside a JSON file (the config and the hooks below) a path is already a string and needs no quotes of its own. Every command on this page is run by Manifold's own build, on the platform it is shown for, except four in "Work IQ" that need your own tenant and sign-in; six things only you can check are in "What only you can check" below.

## What you need

- Microsoft 365, with a OneDrive or SharePoint library synced to your PC, so the library is an ordinary local folder.
- Windows 10 or 11. Manifold runs on native Windows or inside WSL (Windows Subsystem for Linux). Linux and macOS on their own are not promised.
- Python 3.12 for Windows, from python.org, with "Add python.exe to PATH" ticked. Under WSL, the distribution's own Python 3 (below).
- Git for Windows.
- Claude Code, for the MCP server and, if you want them, session summaries and capture.
- For semantic search: Work IQ, which needs a Microsoft 365 Copilot billing plan and Node.js 18 or later for its command line. Without it Manifold works on keyword search alone.

## Install

Clone Manifold into a folder of its own, for example `C:\Users\you\src`, not your home folder: the example config's library folder is `~/Manifold`, and the checkout should not land there.

While the repository is private, the clone asks you to sign in: use a GitHub account that has access to the repository (Git Credential Manager, which comes with Git for Windows, opens the sign-in window). Once the repository is public, nothing extra is needed.

```powershell
git clone https://github.com/skillstvai/Manifold.git
cd Manifold
python -m pip install -r requirements.txt
```

`requirements.txt` holds three packages: `openpyxl`, used only to read a workbook source; `python-docx`, used only by the `.docx` mirror; and `tzdata`, installed on Windows only because Windows has no timezone database of its own.

Under WSL, clone the same way in Windows PowerShell (the WSL recipe below runs the scripts from that checkout, which the distribution sees under `/mnt/c/...`), and skip the `pip` line. Ubuntu's own Python refuses `pip` outside a virtual environment, so install the same packages from Ubuntu inside the distribution instead:

```sh
sudo apt-get update
sudo apt-get install -y python3 python3-openpyxl python3-docx tzdata
```

Under WSL, for every command you run inside the distribution, type `python3` wherever this page writes `python`, use forward slashes, and give every path as the distribution sees it (`/mnt/c/Users/you/...` for a Windows folder, `/home/you/...` for one inside the distribution). The scheduler commands stay in Windows PowerShell.

## Configure

Everything specific to you is in one JSON file. Copy `examples/config.example.json` to a folder outside the checkout, for example `C:\Users\you\manifold-config.json`, and edit it. Every program takes the file as `--config <config>`. Instead, you can set the `MANIFOLD_CONFIG` environment variable to the file's full path once, and leave `--config` off.

The example holds only the three required keys. With `brain_dir` pointed at a synced library, it looks like this:

```json
{
  "brain_dir": "C:/Users/you/OneDrive - Contoso/Manifold",
  "owner_name": "Avery Stone",
  "timezone": "America/Chicago"
}
```

Paths: `~` and environment variables such as `%USERPROFILE%` are expanded (under WSL, write a variable the Linux way, such as `$HOME`). Windows paths may use forward slashes, or backslashes written twice as JSON requires (`C:\\Users\\you`). A OneDrive folder whose name holds spaces needs no extra quoting inside JSON. `examples/config.full.example.json` shows every key at once.

| Key | Required | Default | What it does |
|---|---|---|---|
| `brain_dir` | required | | The synced library folder that holds the pages |
| `owner_name` | required | | Your name, used in the MCP server's instructions and the summary prompt |
| `timezone` | required | | An IANA timezone such as `America/Chicago`, for every date Manifold writes |
| `org_name` | optional | `your organization` | Your organization's name, used in the catalog page text |
| `timezone_label` | optional | empty | Written after local times, for example `CT`; empty writes none |
| `state_dir` | optional | `~/.manifold` | Holds `state.json`, `index.db`, `capture/`, `logs/` and `work/`. Keep it outside the library |
| `private_dir` | optional | `<state_dir>/private` | Rapport notes about people, kept out of the shared library |
| `mirror_dir` | optional | unset (off) | The folder that receives a `.docx` copy of each page, for Work IQ |
| `snapshot_days` | optional | `14` | How many days the merge keeps its pre-merge copies of pages, for undo |
| `customers_dir` | optional | unset (off) | Customer folders, one per customer: turns on seeding |
| `customer_map_path` | optional | unset | The customer map (a path to your own file, never one in this repo) |
| `document_kinds` | optional | `{}` | Kind name to a list of regular expressions matched against a file name in the customer folders. Empty registers every Office and PDF file, by file type |
| `d365_org` | optional | unset (off) | Your D365 address, for example `https://example.crm.dynamics.com`: turns on seeding |
| `role_field` | optional | `owner_role` | The export field holding your role on an opportunity, copied onto engagement pages |
| `known_domains` | optional | `{}` | Customer folder name to a list of email domains, used when proposing a customer map |
| `sources` | optional | `{}` (off) | Data files that generated page types read, each under a name of your choosing: a workbook, a folder of JSON snapshots or a CSV (see "Types and sources") |
| `types` | optional | `{}` | Your own page types: generated from a source, or curated by hand and grown from findings (see "Types and sources") |
| `catalog_path` | optional | unset (off) | Until v1.3.0: the offer catalog workbook, read as the source `catalog` (see "Moving from catalog_map") |
| `catalog_map` | optional | `{}` | Until v1.3.0: your own names for the offer catalog's sheets and columns, laid over the offering and problem types (see "Moving from catalog_map") |
| `stores` | optional | `[]` (off) | Claude Code transcript folders to summarize, each a path or `{"path": ..., "label": ...}` |
| `capture_scope` | optional | `[]` (off) | Transcript folders the capture hook may copy from; empty means capture is off |
| `exclude_projects_containing` | optional | `[]` | Project folder fragments that are never summarized or captured |
| `archive_dir` | optional | unset | Where session summaries keep `.gz` copies of transcripts; unset keeps none |
| `claude_config_dir` | optional | unset | The Claude Code config folder the summarizer runs with (`CLAUDE_CONFIG_DIR`) |
| `claude_bin` | optional | unset | Full path to the `claude` program; unset looks it up on PATH |
| `model` | optional | `haiku` | The model the summarizer asks for |
| `quiet_minutes` | optional | `30` | A session counts as done once its transcript has not changed for this long |
| `max_condensed_chars` | optional | `70000` | The most transcript text sent for one summary |
| `min_user_turns` | optional | `2` | Sessions with fewer of your turns are skipped |
| `claude_timeout_seconds` | optional | `400` | How long one summary may take before it is stopped |
| `max_attempts` | optional | `3` | How many times a failing session is tried before it is left until it changes |
| `texts` | optional | `{}` | Replacement wording, by name (below) |

`texts` replaces any of Manifold's own wording. The names are `mcp_instructions`, `mcp_search`, `mcp_search_private`, `search_weak`, `mcp_remember`, `mcp_append_timeline`, `remember_source`, `timeline_source`, `summary_prompt`, `catalog_boilerplate` and `generated_boilerplate`; the defaults are in `bin/manifold_texts.py`. In any of them, `{owner_name}` and `{org_name}` are filled from the config, and `{page_types}` with the page types a search can be narrowed to: the built-in ones, then the ones your config declares.

## First run

To try Manifold before pointing it at real pages, copy the folder `examples/sample/brain` to the folder your `brain_dir` names. For a real library, `brain_dir` needs at least one page in it: the merge refuses to run on an empty folder, because that is what a library that has not synced yet looks like.

```powershell
python bin\manifold-nightly.py --config <config>
```

A good first run prints one line per stage:

```text
2026-01-12 03:30:01 merge: merged 0, held 0, archived 0, errors 0
2026-01-12 03:30:01 types: off (no generated type has a source)
2026-01-12 03:30:01 documents: off (customers_dir is not set)
2026-01-12 03:30:01 reindex: updated 3, index count 3 (before 0)
2026-01-12 03:30:01 mirror: off (mirror_dir is not set)
2026-01-12 03:30:01 morning note: ops/morning/2026-01-12.md
```

The same lines go to `<state_dir>\logs\nightly.log`, and the search index is `<state_dir>\index.db`. Exit code 0 means it ran, 2 that it refused (the message says why), 3 that the index shrank.

Every run leaves a morning note in the library, `ops/morning/<date>.md`: the findings it merged, the findings it held and why, the new pages, the links that name no page yet, and the index count. If a merge was wrong, take it back. List what can still be undone (the merge keeps 14 days, `snapshot_days`), then undo one by the file name the morning note shows:

```powershell
python bin\manifold_undo.py --config <config> --list
python bin\manifold_undo.py --config <config> <finding>
```

Undo puts the inbox file back and takes its line off the page. A finding whose line was already on the page (the morning note says "already on the page") added nothing, so its undo leaves the page as it is. The file is then held until you edit or delete it, so it does not merge again the next night as it was.

To check the whole install without touching anything of yours, run the clean room. It builds a blank home folder in your temp folder, runs every stage on invented pages there, removes it, and ends `CLEANROOM OK`:

```powershell
python tools\cleanroom.py
```

## Schedule the nightly merge

Native Windows: from the checkout, in a normal (not elevated) PowerShell window, register the task. `<python>` is the full path of `python.exe`; the python.org installer puts Python 3.12 at `C:\Users\you\AppData\Local\Programs\Python\Python312\python.exe` by default. The line starts the script through `powershell -ExecutionPolicy Bypass`, which runs this one script without changing any setting, so it works on an account that blocks scripts (the Windows default):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\deploy\windows\register-manifold.ps1 -Job nightly -RepoDir <repo> -ConfigPath <config> -Python <python>
```

It runs every day at 3:30 AM, and at the next start if the PC was off then. Add `-At` for another time, or `-TaskName` to register it under another name than `Manifold Nightly`. Registering under a name already in use replaces that task, so pick another name if you already have a task called that.

Check it is there:

```powershell
Get-ScheduledTask -TaskName 'Manifold Nightly'
```

Run it once now instead of waiting for 3:30 AM, then read `<state_dir>\logs\scheduled-nightly.log`, which should have a new `merge:` line:

```powershell
Start-ScheduledTask -TaskName 'Manifold Nightly'
```

Remove it:

```powershell
Unregister-ScheduledTask -TaskName 'Manifold Nightly' -Confirm:$false
```

WSL: the task is still a Windows task, and it runs the job inside the distribution with no window. `-RepoDir`, `-ConfigPath` and `-StateDir` are all paths as the distribution sees them (for example `/mnt/c/Users/you/src/Manifold`, `/home/you/manifold-config.json`, `/home/you/.manifold`), and `<distro>` is the distribution's name, for example `Ubuntu` or `Ubuntu-24.04`:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\deploy\wsl\register-manifold.ps1 -Job nightly -RepoDir <repo> -ConfigPath <config> -StateDir <state> -Distro <distro>
```

The recipe also writes a small launcher, `manifold-nightly.vbs`, to `%LOCALAPPDATA%\Manifold` (a task registered with `-TaskName` gets a launcher named after it). The same check, run and remove commands apply, and the log is `scheduled-nightly.log` in the state folder's `logs` inside the distribution. The same warning too: a name already in use is replaced. After removing the task, remove its launcher:

```powershell
Remove-Item -LiteralPath "$env:LOCALAPPDATA\Manifold\manifold-nightly.vbs"
```

## Connect Claude Code

Register the MCP server for every project (without `--scope user`, Claude Code registers it for the current project only):

```powershell
claude mcp add --scope user manifold -- python <repo>\bin\brain-mcp.py --config <config>
```

Check it. This starts the server and should report that it connected:

```powershell
claude mcp get manifold
```

The server gives Claude Code four tools. `search` finds pages by keyword; each result shows its level, source and last active date, and the reply says so when the results are weak. `get` reads one page: it opens with the page's id, level, source and revision, labels any line that reads like an instruction, and ends with the pages that link to it and any findings still waiting in the inbox. `remember` saves a finding to the inbox. `append_timeline` queues a dated line for an existing page. The last two only ever write to the inbox; the nightly merge does the rest.

Transcript capture keeps a safety copy of a session's transcript when Claude Code compacts it and when the session ends. Add these hooks to your Claude Code settings (`C:\Users\you\.claude\settings.json`). Capture does nothing until `capture_scope` is set.

Each hook names the program in `command` and gives its arguments in `args`, one JSON string each, so Claude Code starts Python directly with no shell in between. Write backslashes twice as JSON requires (or use forward slashes), and give a path that holds spaces as it is: the JSON string already keeps it whole, so add no quotes of your own. Do not put the whole line into `command` instead: Claude Code runs a one-string command through a shell (Git Bash on Windows), which drops the backslashes from a Windows path, so the hook never finds the script. Under WSL, with Claude Code running inside the distribution, write `python3` and the paths as the distribution sees them.

```json
{
  "hooks": {
    "PreCompact": [{"hooks": [{"type": "command", "command": "python", "args": ["<repo>\\bin\\brain-capture.py", "--config", "<config>", "precompact"]}]}],
    "SessionEnd": [{"hooks": [{"type": "command", "command": "python", "args": ["<repo>\\bin\\brain-capture.py", "--config", "<config>", "sessionend"]}]}]
  }
}
```

`python tools\check_claude.py` (in "Session summaries" below) starts these hook lines through the real Claude Code, from folders with spaces in their names, and checks the rows they write.

To see what Claude Code passes to a hook, without doing anything else, there is a logging-only hook. It writes one row per call to `<state_dir>\logs\hook-test.log`:

```json
{
  "hooks": {
    "Stop": [{"hooks": [{"type": "command", "command": "python", "args": ["<repo>\\bin\\brain-hook.py", "--config", "<config>", "stop"]}]}]
  }
}
```

## Work IQ

Semantic search in Manifold requires Work IQ, Microsoft's search over your Microsoft 365 content. It runs beside Manifold in Claude Code: Manifold never calls it, and Manifold's instructions tell the model to ask it once on every recall question. Without it, Manifold still works on keyword search, which matches words and cannot find a page that answers a question in other words.

What it costs, as Microsoft's pages said on 2026-11-26: Work IQ is billed by use in Copilot Credits, at $0.01 a credit on pay-as-you-go, and there is no separate Work IQ licence. Microsoft publishes a fixed price for some calls and none for the kind an `ask` makes, so Manifold promises no cost per question. You measure it yourself, in step 8.

1. **A billing plan.** In the Microsoft 365 admin center, set up a Copilot billing plan tied to an Azure subscription. This needs an administrator.
2. **A spending policy for you.** In the same place, give your own user a spending policy with a limit and an alert, so a month cannot run away. Manifold cannot cap what Work IQ spends; this policy is the cap.
3. **Enable Work IQ, one time.** A Global Admin grants consent for Work IQ in your tenant, once. Until that is done, every call fails with a consent error.
4. **Install the command line.** It needs Node.js 18 or later.

   ```powershell
   npm install -g @microsoft/workiq
   ```

5. **Accept the licence, in your own terminal.** The licence prompt does not appear inside Claude Code, so do this once in a PowerShell window before anything else. Then ask one question there, which also signs you in:

   ```powershell
   workiq accept-eula
   workiq ask -q "What did I work on last week?"
   ```

6. **Register it with Claude Code, for every project, and have Claude Code start it once.** On native Windows `npx` is a command script, so the line starts it through `cmd /c`:

   ```powershell
   claude mcp add --scope user workiq -- cmd /c npx -y @microsoft/workiq mcp
   ```

   Inside WSL, register it from a shell in the distribution, without the wrapper:

   ```sh
   claude mcp add --scope user workiq -- npx -y @microsoft/workiq mcp
   ```

   Then check that Claude Code can start it. This is the first time anything runs the server:

   ```powershell
   claude mcp get workiq
   ```

   It should show `Connected`. If it shows `Failed to connect`, the line under it says why. On native Windows the usual reason is that `cmd /c` was left out; on either, that step 5 was skipped. Take the server out with `claude mcp remove workiq -s user`, then register it again.

7. **Pre-approve the two read tools, and only those.** Add them to `permissions.allow` in your Claude Code settings (`C:\Users\you\.claude\settings.json`), so Claude Code does not stop to ask on every question. Work IQ also has tools that change things in Microsoft 365; Manifold only reads through it, so leave those to be asked each time:

   ```json
   {
     "permissions": {
       "allow": ["mcp__workiq__ask", "mcp__workiq__list_agents"]
     }
   }
   ```

   Then let the doctor read it back. It reads the two settings files and never calls Work IQ. It exits 0 when Work IQ is registered and both tools are pre-approved:

   ```powershell
   python bin\manifold_doctor.py --config <config>
   ```

8. **Ask a live test question, and read what it cost.** In a new Claude Code session, ask something your library can answer. Claude Code should call Manifold's `search` and Work IQ's `ask`, once each. Then open the credits report in the Microsoft 365 admin center and read the credits that question used. That number is your cost per question; check it again after a normal week.

### The mirror

Work IQ reads Word files by meaning and Markdown files by keyword only. So set `mirror_dir` to a folder inside a synced library that Work IQ indexes (a folder of its own beside the pages is the simple choice), and the nightly merge writes each page there again as a `.docx`. The file name carries the page id: `customers ~ Contoso Ltd ~ customer.md.docx` is `customers/Contoso Ltd/customer.md`. A new mirror file can take up to a day to be indexed on a shared site, so a page written tonight may not be found by meaning until tomorrow night; an edit to a file already indexed shows up sooner. Never edit a mirror file: the Markdown page is the source of truth, and the next change to the page overwrites it.

### Measuring it

The recall check measures how often search finds the page that answers a question. Try it on the bundled example, 10 invented pages and 20 questions:

```powershell
python tools\recall_check.py --example
```

For your own library, write about 20 questions whose answer page you know, half of them in words the page does not use, in a file shaped like `examples/recall/questions.json`. The first line below prints keyword recall at 5. The second then walks you through asking each question in Claude Code with Work IQ connected, and records whether the answer led to the page and how many `ask` calls it took:

```powershell
python tools\recall_check.py --config <config> --questions <questions.json>
python tools\recall_check.py --config <config> --questions <questions.json> --guided
```

It measures and decides nothing. Keyword search stays Manifold's own search, with Work IQ beside it.

## Optional adapters

Each adapter is off until its keys are set.

### Customer folders

Set `customers_dir` to the folder with one subfolder per customer and `customer_map_path` to your customer map (its shape is `examples/sample/customer-map.json`). The nightly merge then holds findings filed under the wrong customer.

### The Documents register

With `customers_dir` set, the nightly merge also writes one page under `documents/` for each deliverable file in the customer folders: its title, customer, kind, date, status and location, from the file's name, folder and date only. No file is opened. By default every Word, PowerPoint, Excel and PDF file counts, and its kind is its file type. To register only some files, and name their kinds yourself, set `document_kinds` to a kind name and a list of regular expressions matched against the file name, for example `{"proposal": ["proposal"], "plan": ["(^|[^a-z])plan(?![a-z])"]}`. The seed tool's "Deliverables" line uses the same setting. Manifold registers deliverables; it does not create them.

### D365 seeding

Seeding creates a customer page and engagement pages from an export of your D365 opportunities. It needs `customers_dir`, `d365_org` and, if your export names the role field differently, `role_field`; `known_domains` helps it match customers. The export is a JSON file shaped like `examples/sample/d365-opportunities.json`: an `opportunities` list whose items have `opportunity_id`, `name`, `account_id`, `account_name`, `state`, `stage`, `close_date`, `estimated_value` and the role field.

First, propose a customer map from the export and your customer folders. It is written to `<state_dir>\work\customer-map.proposed.json`, and the run lists the accounts and folders it could not match. Review it and save it where `customer_map_path` points:

```powershell
python bin\manifold_seed.py --config <config> --propose-map --opps <export.json>
```

Then seed. Pages that already exist are left alone:

```powershell
python bin\manifold_seed.py --config <config> --seed --opps <export.json>
```

Seeding starts curated pages, once. To keep one page per opportunity current every night instead, declare a generated type over a folder of opportunity snapshots (below, "Types and sources"); [pattern.md](pattern.md) says how the two relate.

### Types and sources

A page type is built in (customer, engagement, person, pattern, note, document) or declared in your config. A declared type is one of two kinds. A **generated** type names a `source`, and the nightly merge rewrites its pages from that source's rows, one page per row; you never edit those pages, you change the source. A **curated** type names no source; its pages are written by hand and grown from inbox findings, like a pattern page.

`sources` names your data files, each under a name you choose. Manifold only reads them:

| `kind` | Keys | What is read |
|---|---|---|
| `xlsx-sheet` | `path` | A workbook. Each type that reads it names its `sheet`, and the first row of the sheet gives the field names. The workbook is opened once a run, however many types read it |
| `json-files` | `folder`; `pattern` (default `*.json`); `records`, the path to the list of records inside the file, such as `value` or `data.items` (leave it out when the file is itself the list); `stale_days` (default `7`) | The newest file in the folder that matches the pattern: by the date in its name (`2026-01-12` or `20260112`), or by its modified time when the name holds no date. The nightly log warns when that file is more than `stale_days` days old |
| `csv` | `path` | A CSV file, read as UTF-8, with or without a byte-order mark. The first row gives the field names |

`types` declares your page types. A generated type takes these keys; only `source`, `folder` and `id` are required (and `sheet`, for a workbook):

| Key | What it does |
|---|---|
| `source` | The source the rows come from. Naming one is what makes the type generated |
| `sheet` | The sheet to read, when the source is a workbook |
| `folder` | The type's home folder in the library: one plain folder name. A page is `<folder>/<id>.md` |
| `id` | The field that identifies a row. A row without one is skipped, with a warning |
| `title` | The field that gives the page its title; without it, the id is the title. The title field is not repeated under "Fields" |
| `title_from_id` | `true` to make the title from the id instead (`pilots-stall` becomes "Pilots stall") |
| `aliases` | Fields whose values are other names for the page, written to `aliases` in frontmatter |
| `fields` | The fields shown, in this order. Default: every field, in the source's order |
| `links` | Field name to type name. The field holds ids of that type's pages, separated by `;` or a new line, and is shown as links. Each linked page lists this one under "Linked from" |
| `customer_field` | The field that names a customer. Its value is matched to a customer folder, through the folder names and the customer map's account names, aliases and account ids, and written to `customer` in frontmatter, so a search narrowed to that customer finds the page. A value that matches no customer gives `_general` and a warning in the nightly log |
| `tombstone` | `on`: a page whose row is gone is retired. `off`: the page is kept with its last data and marked "Not in the latest snapshot". Default: `on` for a workbook or a CSV, `off` for JSON snapshots |
| `embed` | Field name to `{"sheet": ..., "id": ..., "show": ..., "label": ...}`. The field holds ids of rows on another sheet (or, with `"source"`, in another source); each row's `show` field is listed under `label` in place of the ids. Those rows get no pages of their own |
| `review_fields` | Fields shown under "Review status" instead of under "Fields" |
| `front_matter` | Fields copied into frontmatter: a list of field names, or frontmatter key to field name |
| `verified_when` | `{"field": ..., "value": ...}`: a row whose field holds that value gives a `verified` page; every other page is `unverified` |
| `boilerplate` | The line written under the title: your own text, or the name of an entry in `texts`. `{owner_name}` and `{org_name}` are filled. Default: the `generated_boilerplate` text |
| `named_by` | Frontmatter keys by which a curated page names pages of this type, so that it is listed under "Linked from". Default: the type's name and its folder's name |

A curated type takes two keys: `folder`, and `scope`. With `"scope": "general"` (the default) a page is `<folder>/<name>.md`; with `"scope": "customer"` it is `customers/<Customer>/<folder>/<name>.md`.

A worked example, with invented names. `Field Guide.xlsx` has a sheet `Kits` (columns `kit_id`, `name`, `summary`, `tool_ids`) and a sheet `Tools` (`tool_id`, `name`, `kit_ids`), and each sheet names rows of the other. A flow writes a file such as `orders-2026-01-12.json` to a folder every day, shaped `{"value": [{"order_id": ..., "title": ..., "buyer": ..., "kit": ...}]}`. Decisions are written by hand:

```json
{
  "sources": {
    "guide": {"kind": "xlsx-sheet", "path": "C:/Users/you/OneDrive - Contoso/Documents/Field Guide.xlsx"},
    "orders": {"kind": "json-files", "folder": "C:/Users/you/OneDrive - Contoso/Documents/orders",
               "pattern": "orders-*.json", "records": "value"}
  },
  "types": {
    "kit": {"source": "guide", "sheet": "Kits", "folder": "kits", "id": "kit_id", "title": "name",
            "aliases": ["name"], "links": {"tool_ids": "tool"}},
    "tool": {"source": "guide", "sheet": "Tools", "folder": "tools", "id": "tool_id", "title": "name",
             "links": {"kit_ids": "kit"}},
    "order": {"source": "orders", "folder": "orders", "id": "order_id", "title": "title",
              "links": {"kit": "kit"}, "customer_field": "buyer"},
    "decision": {"folder": "decisions"}
  }
}
```

The next nightly run writes `kits/trail-kit.md`, `tools/compass.md`, `orders/ord-1.md` and so on. A kit page links to its tools and lists, under "Linked from", the tools and the orders that name it. An order page carries its buyer as `customer`, the snapshot's date as `source_as_of`, and a timeline entry naming the file. An order that is missing from tomorrow's file keeps its page, marked "Not in the latest snapshot (last seen 2026-01-12)". `decisions/` is yours: write a page there by hand, or save a finding with `page` set to `decisions/<name>.md`, and the merge adds it to the page or creates the page. A finding for a kit, tool or order page is held and shown as pending, because those pages come only from their source.

The types stage logs one line per type, then one per warning:

```text
2026-01-12 03:30:01 types: kit: written 2, unchanged 0, retired 0, warnings 0
2026-01-12 03:30:01 types: tool: written 2, unchanged 0, retired 0, warnings 0
2026-01-12 03:30:01 types: order: written 2, unchanged 0, retired 0, warnings 1
2026-01-12 03:30:01   types: order: buyer 'Wingtip Toys' matches no customer; its pages are filed under _general
```

A type whose source cannot be read (a missing sheet, a missing file or folder, a file that is not JSON) is logged as `skipped`, and an empty snapshot as a warning; either way no page of any type changes, and the run goes on. A declaration that does not hold up is logged and skipped too. These are refused: a built-in type's name (customer, engagement, person, person-private, pattern, note, document, claude-code-session, inbox-finding, morning-note); a built-in folder (`customers`, `engagements`, `people`, `people-private`, `patterns`, `notes`, `documents`, `sessions`, `inbox`, `ops`, `private`, `_import`, `_archive`); a folder two types share; a link to a type that is not declared; and a key that is not in the tables above. The doctor lists every source and type and says what it refuses:

```powershell
python bin\manifold_doctor.py --config <config>
```

#### Offering and problem

Two declarations ship with Manifold: `offering` and `problem`. They read the sheets `Offers` and `Problems` of the source named `catalog`, list the statements from its `Proof` sheet, and are off until you declare that source:

```json
{
  "sources": {
    "catalog": {"kind": "xlsx-sheet", "path": "C:/Users/you/OneDrive - Contoso/Documents/Offer Catalog.xlsx"}
  }
}
```

The nightly merge then writes one page per offer under `offerings/` and one per problem under `problems/`; a row whose `status` is `reviewed` gives a `verified` page. To try it, write a small invented catalog in that shape:

```powershell
python examples\make_catalog.py <catalog.xlsx>
```

These are the two declarations as they ship. To change one, copy it into `types` under the same name and edit it: yours replaces the default whole. To remove one, set it to `null` (`"problem": null`).

```json
{
  "types": {
    "offering": {
      "source": "catalog",
      "sheet": "Offers",
      "folder": "offerings",
      "id": "offer_id",
      "title": "name",
      "aliases": ["name", "short_name"],
      "links": {"starts_with": "offering", "leads_to": "offering", "pairs_with": "offering", "components": "offering", "start_offer_ids": "offering", "scale_offer_ids": "offering", "problem_ids": "problem"},
      "embed": {"proof_ids": {"sheet": "Proof", "id": "proof_id", "show": "statement", "label": "proof"}},
      "review_fields": ["status", "last_validated", "validated_by", "open_issues"],
      "front_matter": {"group": "group", "review_status": "status"},
      "verified_when": {"field": "status", "value": "reviewed"},
      "boilerplate": "catalog_boilerplate",
      "named_by": ["offers"]
    },
    "problem": {
      "source": "catalog",
      "sheet": "Problems",
      "folder": "problems",
      "id": "problem_id",
      "title_from_id": true,
      "aliases": ["problem_id"],
      "links": {"starts_with": "offering", "leads_to": "offering", "pairs_with": "offering", "components": "offering", "start_offer_ids": "offering", "scale_offer_ids": "offering", "problem_ids": "problem"},
      "embed": {"proof_ids": {"sheet": "Proof", "id": "proof_id", "show": "statement", "label": "proof"}},
      "review_fields": ["status", "last_validated", "validated_by", "open_issues"],
      "front_matter": {"group": "group", "review_status": "status"},
      "verified_when": {"field": "status", "value": "reviewed"},
      "boilerplate": "catalog_boilerplate"
    }
  }
}
```

#### Moving from catalog_map

`catalog_path` and `catalog_map` keep working throughout v1.2.x: on every run they are read as the source `catalog` and laid over the two declarations above, and the nightly log says so in one line. They are removed in v1.3.0. To move, declare the source `catalog` with your workbook's path, remove `catalog_path`, and, if you set `catalog_map`, copy the declarations above into `types` and put your own names in them:

| In `catalog_map` | Where it goes in `types` |
|---|---|
| `sheets.offers`, `sheets.problems` | `sheet` on `offering` and on `problem` |
| `sheets.proof`, `columns.proof_ids`, `columns.proof_id`, `columns.statement` | the `embed` entry on both: its key, and its `sheet`, `id` and `show` |
| `columns.offer_id`, `columns.problem_id` | `id` |
| `columns.name`, `columns.short_name` | `title` and `aliases` on `offering` |
| `columns.group`, `columns.status` | `front_matter` (the group key and field, and the field behind `review_status`) and `verified_when.field` |
| `offer_links`, `problem_links` | `links`: each field, to `offering` or to `problem` |
| `review_fields` | `review_fields` |
| `sheets.restricted`, `columns.restricted`, `columns.approved`, `columns.retired`, `restricted_tag` | nowhere: they are no longer read, and the log says so |

What changed on the pages in v1.2.0: Manifold no longer sorts a row's fields by audience. A header cell's fill colour is not read, every field is listed under "Fields", every proof statement is listed, and no `sensitivity` key is written. A `Restricted` sheet is not read, and a `restricted` column is a field like any other. The facts on each page are the ones v1.1.3 wrote; only the layout differs.

A type that needs a page config cannot describe will get a renderer hook; its planned signature, and how D365 seeding relates to a generated deal type, are in [pattern.md](pattern.md), "Types and sources".

### Session summaries

Session summaries turn each finished Claude Code session into a page under `sessions/` in the library, using `claude -p` with your own sign-in. The keys are `stores` (the transcript folders, usually `~/.claude/projects`), `archive_dir`, `claude_config_dir` and `claude_bin`, plus the tuning keys in the table above.

First check that Manifold can call your Claude Code. This needs no sign-in and touches nothing of yours, and it ends `CLAUDE CHECK OK`:

```powershell
python tools\check_claude.py
```

Then run one pass by hand:

```powershell
python bin\brain-sync.py --config <config>
```

Then schedule it every 30 minutes, starting at logon, natively or under WSL:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\deploy\windows\register-manifold.ps1 -Job sync -RepoDir <repo> -ConfigPath <config> -Python <python>
powershell -NoProfile -ExecutionPolicy Bypass -File .\deploy\wsl\register-manifold.ps1 -Job sync -RepoDir <repo> -ConfigPath <config> -StateDir <state> -Distro <distro>
```

Remove it:

```powershell
Unregister-ScheduledTask -TaskName 'Manifold Sync' -Confirm:$false
```

Under WSL, also remove the launcher it wrote:

```powershell
Remove-Item -LiteralPath "$env:LOCALAPPDATA\Manifold\manifold-sync.vbs"
```

### Transcript capture

Set `capture_scope` to the transcript folders capture may copy from, and add the hooks from "Connect Claude Code". `exclude_projects_containing` lists project folder fragments that are never captured or summarized. Copies go to `<state_dir>\capture\`, and every call is logged in `<state_dir>\logs\capture.log`.

## What only you can check

Six things need you, signed in at your own Windows desktop. Manifold's build cannot show them on someone else's machine:

1. **Task Scheduler starts the task for you.** After registering the nightly task, run the line below. Within a minute `<state_dir>\logs\scheduled-nightly.log` has a new `merge:` line. The task runs only while you are signed in.

   ```powershell
   Start-ScheduledTask -TaskName 'Manifold Nightly'
   ```

2. **Claude Code, signed in as you, writes a summary.** Sign in to Claude Code, then run the line below. It must end `CLAUDE CHECK OK`.

   ```powershell
   python tools\check_claude.py --signed-in
   ```

3. **Claude Code calls the hooks.** With the capture hooks in your settings and `capture_scope` set, end a Claude Code session, then find a row for it in `<state_dir>\logs\capture.log`.

4. **Work IQ answers you.** In your own PowerShell window, the `workiq ask` line from "Work IQ", step 5, prints an answer drawn from your Microsoft 365 content. No build can show this: it needs your tenant, your billing plan and your sign-in.

5. **What a question costs.** After the live test question in "Work IQ", step 8, the credits report in the Microsoft 365 admin center shows the credits it used.

6. **Autopilot's desktop app reaches the MCP server.** If you use Microsoft Autopilot (formerly Microsoft Scout): connect its desktop app to the Manifold MCP server, with the same program and arguments as the `claude mcp add` line in "Connect Claude Code", and run one search. Nobody has tested this, and Manifold's build cannot. If it works, Autopilot can search the library as Claude Code does; if it does not, Autopilot still reads pages and writes findings through SharePoint.

## Taking updates

Releases are tags on `skillstvai/Manifold`, one commit each. To run an instance for work, fork the repo into your work account and run from a tag. Updates flow one way: fetch the new tag from this repo into your fork and check it out. Never push from a work fork back to this repo, and keep your config, your customer map and your deny list out of the fork. Nothing from a work tenant belongs here.

## Run the tests

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

These are for native Windows Python, even if you run Manifold under WSL: the suite installs its packages with `pip`, which Ubuntu's own Python refuses outside a virtual environment. The totals line should show no failures and two skips: `test_default_types.py`'s check of a live catalog (it runs only where a real catalog is synced) and the lock test for the other platform's backend (the Linux one, on Windows).

## Before you push a change

Turn on the pre-push hook, so every push is scanned first:

```powershell
git config core.hooksPath tools/hooks
```

The scan checks every file in the tree, every commit, every commit message, every tag's name and message, and every file name for entries from your deny list, a term that is always denied, home folder paths, email addresses, GUIDs and secrets. Keep your deny list (one name per line: customers, people, anything that must never be published) outside the repo, and name it once:

```powershell
git config manifold.denylist <path>
```

Or set the `MANIFOLD_DENY_LIST` environment variable to its path. To see which entry a hit matched, on your own machine only:

```powershell
python tools\scan-before-push --show
```
