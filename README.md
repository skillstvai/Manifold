# Manifold

<p align="center"><img src="assets/manifold-icon.png" alt="The Manifold icon" width="160"></p>

A second brain on Microsoft 365: context, memory and retrieval. Curated Markdown pages in a synced SharePoint or OneDrive library, an inbox any AI surface can write to, a nightly merge that folds the inbox into the pages, and a small MCP server so Claude Code can search and add to it.

- **The pattern:** [docs/pattern.md](docs/pattern.md)
- **Set it up:** [docs/setup.md](docs/setup.md)
- **Platforms:** native Windows and WSL.
- **License:** MIT.
- **Search:** keyword search is built in (a local SQLite index). Semantic search requires Work IQ, which runs beside Manifold in Claude Code and is read-only to Manifold; keyword search is the fallback. See "Work IQ" in [docs/setup.md](docs/setup.md).

## Getting started

Read this before you install anything.

**What you need, and who provides it**

| What | Who provides it |
|---|---|
| A Windows 10 or 11 PC on which you can install software (Python 3.12 and Git) | You |
| A OneDrive or SharePoint library synced to that PC, to hold the pages | You, with your own OneDrive; for a shared SharePoint library, the site's owner |
| Claude Code, to search and to write through the MCP server | You |
| Work IQ, for semantic search: a Microsoft 365 Copilot billing plan, a spending policy for you and consent in the tenant | IT: an administrator sets up all three |

**Do I need IT?** For keyword search, usually not, if you can install software on your PC. For semantic search (Work IQ), yes.

**Which AI tools can use Manifold**

| Tool | What it can do | How |
|---|---|---|
| Claude Code | Search, read pages and write findings | The Manifold MCP server, on your PC |
| claude.ai and other cloud chats | Read a page you name and write findings to the inbox. They cannot search | A Microsoft 365 connection to the library, and the instruction block in `m365-templates/claude-ai-instructions.md` |
| Microsoft 365 Copilot | Write findings | The outbox flow in `m365-templates/power-automate-outbox-flow.md` |
| Microsoft Autopilot (formerly Microsoft Scout) | Read pages and write findings. It needs Frontier enrollment and Copilot licences, so IT. It may also reach the MCP server through its desktop app: untested | SharePoint |

The Autopilot row was checked on 2026-12-03, against these pages: the rename, in [VentureBeat's report](https://venturebeat.com/technology/microsoft-revamps-its-copilot-ai-with-a-persistent-autopilot-agent-and-hosting-for-ai-generated-apps); Frontier enrollment and Microsoft 365 Copilot licences, in Microsoft's [Autopilot admin guide](https://learn.microsoft.com/copilot/autopilot/admin-configure); the desktop app and what an administrator turns on for it, in Microsoft's [admin access overview](https://learn.microsoft.com/en-us/microsoft-scout/admin-access-overview); SharePoint and OneDrive, in Microsoft's [announcement](https://www.microsoft.com/en-us/microsoft-365/blog/2026/06/02/introducing-microsoft-scout/). Microsoft's announcement says the desktop app extends Autopilot's reach to model context protocol servers, but nobody has tried it with Manifold's, so the row says untested; that check is the last item of "What only you can check" in [docs/setup.md](docs/setup.md).

**Try it first.** `python tools/cleanroom.py` runs every stage on invented pages in a throwaway folder and touches nothing of yours. Then follow [docs/setup.md](docs/setup.md).

## Why "Manifold"?

In mathematics, a manifold is a shape that looks flat when you zoom in, like the ground under your feet, but is something bigger overall, like the Earth. You describe one with an atlas: many small flat maps that overlap and agree wherever they meet.

Your work arrives the same way, as many small local pieces: a meeting note, an email thread, a Claude session, a customer page. None of them is the whole picture. Manifold's nightly merge lines up the overlaps and stitches the pieces into one consistent brain you can search.

## What is in here

- `assets/` - the Manifold icon.
- `bin/` - the code: the nightly merge, the MCP server, the inbox and page formats, the `.docx` mirror, merge undo, the doctor, and the optional adapters.
- `docs/` - the pattern and the setup guide.
- `examples/` - a starting config, a full one that declares sources and types, a small invented library to try it on, an example catalog and the recall check's example.
- `deploy/` - Windows Task Scheduler recipes, native and WSL.
- `m365-templates/` - a SharePoint layout, an outbox flow description and an instruction block to adapt.
- `tools/` - the pre-push scan, the clean-room self-test, the recall check, and a check that your Claude Code can be called the way Manifold calls it.

Try it without touching anything of yours: `python tools/cleanroom.py`.

Everything specific to you lives in one config file, named by the `MANIFOLD_CONFIG` environment variable. Start from [examples/config.example.json](examples/config.example.json).
