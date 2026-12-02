# Manifold

<p align="center"><img src="assets/manifold-icon.png" alt="The Manifold icon" width="160"></p>

A second brain on Microsoft 365: context, memory and retrieval. Curated Markdown pages in a synced SharePoint or OneDrive library, an inbox any AI surface can write to, a nightly merge that folds the inbox into the pages, and a small MCP server so Claude Code can search and add to it.

- **The pattern:** [docs/pattern.md](docs/pattern.md)
- **Set it up:** [docs/setup.md](docs/setup.md)
- **Platforms:** native Windows and WSL.
- **License:** MIT.
- **Search:** keyword search is built in (a local SQLite index). Semantic search requires Work IQ, which runs beside Manifold in Claude Code and is read-only to Manifold; keyword search is the fallback. See "Work IQ" in [docs/setup.md](docs/setup.md).

## Why "Manifold"?

In mathematics, a manifold is a shape that looks flat when you zoom in, like the ground under your feet, but is something bigger overall, like the Earth. You describe one with an atlas: many small flat maps that overlap and agree wherever they meet.

Your work arrives the same way, as many small local pieces: a meeting note, an email thread, a Claude session, a customer page. None of them is the whole picture. Manifold's nightly merge lines up the overlaps and stitches the pieces into one consistent brain you can search.

## What is in here

- `assets/` - the Manifold icon.
- `bin/` - the code: the nightly merge, the MCP server, the inbox and page formats, the `.docx` mirror, merge undo, the doctor, and the optional adapters.
- `docs/` - the pattern and the setup guide.
- `examples/` - a starting config and a small invented library to try it on, an example catalog and the recall check's example.
- `deploy/` - Windows Task Scheduler recipes, native and WSL.
- `m365-templates/` - a SharePoint layout, an outbox flow description and an instruction block to adapt.
- `tools/` - the pre-push scan, the clean-room self-test, the recall check, and a check that your Claude Code can be called the way Manifold calls it.

Try it without touching anything of yours: `python tools/cleanroom.py`.

Everything specific to you lives in one config file, named by the `MANIFOLD_CONFIG` environment variable. Start from [examples/config.example.json](examples/config.example.json).
