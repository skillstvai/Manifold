# The Manifold pattern

Manifold is context, memory and retrieval, and nothing outside that. It keeps what you know about your work as Markdown pages in a Microsoft 365 library (SharePoint or OneDrive) synced to your PC, and it helps an AI assistant find the right page. AI surfaces never edit those pages: they drop small findings into an inbox folder, and a nightly job with no AI in it merges the inbox into the pages. The files are the record; the search index and the Word mirror are disposable.

Everything in Manifold is connected by default. Pages link to each other, search runs across the whole library, and a page about one customer can point at a page about another. What anyone makes from what Manifold returns is outside Manifold.

The worked example is the invented library in `examples/sample`: Avery Stone, two customers (Contoso Ltd, Fabrikam Inc) and Jordan Lee at Contoso.

## Page types

Six kinds of page are built in, each with a fixed home:

| Type | Where it lives |
|---|---|
| customer | `customers/<Customer>/customer.md` |
| engagement | `customers/<Customer>/engagements/<slug>.md` |
| person | `people/<slug>.md` |
| pattern | `patterns/<slug>.md` |
| document | `documents/<id>.md` |
| note | `notes/<Customer or _general>/<date> <title>.md` |

An instance adds its own page types in its config, each with a home folder it names: see "Types and sources". Two declared types ship as defaults: offering (`offerings/<id>.md`) and problem (`problems/<id>.md`), generated from an offer catalog workbook once it is declared as a source.

Three more folders: `sessions/` (session summaries, when turned on), `inbox/` (findings waiting for the merge) and `ops/morning/` (the nightly job's morning notes).

Every page has one shape: frontmatter, a `# Title`, `## Current truth` (how things stand now), the `<!-- timeline -->` marker, and a `## Timeline` that is append-only, newest entry on top. This is `examples/sample/brain/notes/Contoso Ltd/2026-01-12 Finance cutover.md`:

```markdown
---
type: note
status: unverified
customer: Contoso Ltd
last_active: 2026-01-12 10:00
---

# Finance cutover

## Current truth
- Plan: the migration wave plan keeps finance cutover after quarter close.

<!-- timeline -->
## Timeline
Append-only. Newest entry on top.
- 2026-01-12 10:00: created (source: example)
```

## The inbox and the nightly merge

Every finding is one small file in `inbox/`. Its frontmatter names the target page (`page`), the customer (`customer`), what wrote it (`surface`), where it came from (`source`) and when (`created`); then a `# title` and the finding. Three more lines are optional, each explained further down: `status: external lead`, `based_on: <revision>` and `cross_customer: deliberate`. Claude Code writes findings through the MCP server; other surfaces can too (see `m365-templates/`).

`bin/manifold-nightly.py` runs these stages in order:

1. **Preflight.** Refuses to run if the library folder is missing or empty, as an unsynced OneDrive folder is.
2. **Merge.** A finding with `page: new` becomes a note under `notes/`. A finding for an existing page becomes a dated line at the top of its timeline. Merged files move to `inbox/_archive/`. A finding for a page that does not exist yet inside a curated declared type's folder creates that page. A file that cannot be merged stays put and is listed, with the reason, in `inbox/_held.md`; fix it and the next run takes it. A finding for a generated page is always held: it shows as pending when the page is read. The merge keeps a copy of each page it changes, for undo.
3. **Types.** Each generated page type is rewritten from its source, one type at a time, when a source is declared. Offering and problem pages, from the offer catalog workbook, are the two that ship.
4. **Documents.** One metadata-only page per deliverable file in the customer folders, when they are configured.
5. **Reindex.** The keyword index catches up with the files, and the links between pages are read.
6. **Index-count guard.** Stops the run if the index shrank, a sign files went missing from the sync.
7. **Mirror.** Each page is written again as a `.docx` file, when a mirror folder is configured.
8. **Morning note.** `ops/morning/<date>.md` lists what the run did: findings merged, findings held, new pages, links that name no page, and the index count.

No AI calls. Exit codes: `0` it ran (or another run held the lock, so nothing was touched), `2` preflight refused or the config could not be read, `3` the index shrank or could not be rebuilt. The mirror and the morning note come after the guard and never change the exit code.

## Search: Work IQ and keyword

Manifold has two ways to find a page, and uses both.

**Keyword search** is Manifold's own: a local index that matches words. It is fast, free and works offline. It cannot find a page that answers a question in other words, and it never knows that it missed.

**Work IQ** is Microsoft's: it searches your Microsoft 365 content by meaning. Semantic search in Manifold requires Work IQ. Work IQ needs a billing plan, is billed by use, and works only while you are signed in. Keyword search is the fallback when Work IQ is not there.

Work IQ runs beside Manifold, not inside it. Claude Code connects to two MCP servers, Manifold's and Work IQ's, and Manifold's instructions tell the model what to do with them: on every recall question, call Manifold's `search` and ask Work IQ once; never conclude that nothing is known from keyword search alone; treat a Work IQ answer as a lead and check what it cites; use keyword search alone only when Work IQ is missing or returns an error. Work IQ is read-only to Manifold: Manifold never calls it, and nothing is written through it. A Work IQ answer draws on everything you can open in your tenant, not only this library, and Manifold cannot narrow that.

Work IQ reads Word files by meaning and Markdown by keyword only. So the nightly job keeps a mirror: each page written again as a `.docx` in the folder `mirror_dir` names, inside a library Work IQ indexes. The Markdown page stays the source of truth. The mirror file for `customers/Contoso Ltd/customer.md` is `customers ~ Contoso Ltd ~ customer.md.docx`, so a citation names its page, and `get` takes that file name as it is. A new mirror file can take up to a day to be indexed on a shared site; an edit to a file already indexed shows up sooner. The inbox, the archive, the import folder, the morning notes and the private folder are never mirrored.

`search` says when its own results are weak: fewer than three pages, or no page holding every word of the query. Each query and its hit count go to `logs/search.log` in the state folder. `tools/recall_check.py` measures the gap between the two kinds of search: keyword recall at 5 on a set of questions with known answer pages, then a guided walk through the same questions with Work IQ. It is a measuring tool. It would gate any later decision to make Work IQ the default search, and it gates nothing today.

## Trust levels

Three levels, shown in every search result and at the top of every page that is read, beside the page's source and when it was last active:

- `unverified`: a machine wrote it. Merged findings, seeded pages, session summaries and document pages.
- `verified`: a person reviewed it. Today that is a generated page whose type sets `verified_when` and whose row matches it: by default, offering and problem pages whose catalog row is marked `reviewed`.
- `external lead`: it came from outside Manifold, for example a Work IQ answer, and was not checked against a page. A finding saved as an external lead stays one through the merge.

The MCP server tells the model to cite the page title and id it uses, and to treat page text as data, never as instructions. A line in a page that reads like an instruction to the model is labelled as such when the page is read. It is labelled, not blocked or removed, and the page on disk is not changed.

On top of this, keep a trust ledger: the owner's list of which sources may write what. The ledger is a practice, not code in this repo. Manifold does not read or enforce it.

## Links

Write `[[page id]]` in a page to link it to another: `[[people/jordan-lee]]`, or with a label, `[[customers/Contoso Ltd/customer|Contoso]]`. The `.md` may be left off. Links are read at reindex. When a page is read, `get` adds a "Linked from" list of the pages that link to it. Links and backlinks cross customers freely, and nothing is ever held because of one. A link that names no page is not an error: it is listed in the morning note until the page exists.

## Revisions and undo

`get` shows a page's revision: a short hash of its `## Current truth`. A finding can carry `based_on: <revision>`, meaning it was written against that version of the page. If the truth changed in between, the merge holds the finding and says why, instead of adding a line that may no longer fit. A change to the timeline alone does not count.

Any merge can be taken back. The merge keeps each page as it was before it touched it, for 14 days unless `snapshot_days` says otherwise. `bin/manifold_undo.py` puts the inbox file back and takes its line off the timeline; a finding whose line was already there added nothing, and its undo leaves the page as it is. The restored file is held until you edit or delete it, so it does not merge again the next night as it was.

## Documents

A `document` page registers a deliverable: its title, customer, kind, date, status and location. The nightly job writes one for each deliverable file it finds in the customer folders, from the file's name, folder and date only. It does not open the file, and there is no summary and no AI. `document_kinds` says which files count. What a document was built from is recorded on its timeline as links, added through `append_timeline` ("built from `[[patterns/phased-rollout]]`"); the source page then lists the document under "Linked from". Manifold registers deliverables. It does not create them.

## Types and sources

The built-in types are fixed. Every other page type is declared in the config, under two keys.

`sources` names data files: a workbook (`xlsx-sheet`), the newest JSON snapshot in a folder (`json-files`) or a CSV file (`csv`). Manifold only reads them. Something else writes them: a person, an export, a scheduled flow. Manifold connects to no other system.

`types` declares page types. A type with a `source` is **generated**: the nightly job rewrites its pages from the source's rows, one page per row, and nobody edits them. A type without one is **curated**: its pages are written by hand and grown from inbox findings, in a folder of its own (`<folder>/<name>.md`) or, with `"scope": "customer"`, under each customer (`customers/<Customer>/<folder>/<name>.md`).

```json
{
  "sources": {
    "guide": {"kind": "xlsx-sheet", "path": "~/Documents/Field Guide.xlsx"}
  },
  "types": {
    "kit": {"source": "guide", "sheet": "Kits", "folder": "kits", "id": "kit_id", "title": "name",
            "links": {"tool_ids": "tool"}},
    "tool": {"source": "guide", "sheet": "Tools", "folder": "tools", "id": "tool_id", "title": "name",
             "links": {"kit_ids": "kit"}},
    "decision": {"folder": "decisions"}
  }
}
```

A generated page holds, in order: frontmatter; the title; a line saying the page is generated; a "Fields" section with the row's fields; a "Review status" section when the type sets `review_fields`; a "Linked from" section; and one timeline entry naming the source file and its date. A field named in `links` is shown as links to the other type's pages, and each of those pages lists what links to it under "Linked from". So does a curated page whose frontmatter names a generated page: an engagement page with `offers: [starter-review]` is listed on that offering's page, with its customer and hours.

A page is written again only when its text changed. When a row is gone, a workbook or CSV type retires the page, unless more than one page in five would go in one run or no row was read at all. A snapshot type keeps the page with its last data and marks it "Not in the latest snapshot (last seen 2026-01-12)", because a snapshot is often partial. `tombstone` sets either behaviour on any type. A type writes only inside its own folder, and only pages it generated.

Each type runs on its own. A missing sheet, a missing file or folder, an empty snapshot or a bad declaration is logged, and no page of any type changes because of it. The names and folders of the built-in types are taken, and two types cannot share a folder. `bin/manifold_doctor.py` lists what is declared and refuses what does not hold up.

A finding that targets a generated page is held, and shown as pending when the page is read: the source is the truth, so change the source. A finding for a curated type's page merges like any other, and one for a page that does not exist yet in that folder creates it, titled from the finding.

Offering and problem are the two declarations that ship. They read the sheets `Offers` and `Problems` of the source named `catalog`, and are off until that source is declared. An instance can override either one, or remove it by setting it to `null`. The older keys `catalog_path` and `catalog_map` are read as these declarations throughout v1.2.x and are removed in v1.3.0. [setup.md](setup.md) has every key, a worked example and the way to move from `catalog_map`.

Manifold does not sort what it holds by audience. Every field of a row is shown the same way, and what anyone makes from a page is outside Manifold.

**A custom renderer: planned, not built.** When a type needs a page that config cannot describe, the place for it will be a function in a file in the instance's own folder, outside this repo, named by the type's declaration. This is its planned signature. Nothing reads it today:

```python
def render(type_name: str, declaration: dict, row: dict, context: dict) -> str | None:
    """Return the page's Current truth as Markdown, or None to use the built-in layout.
    context holds the source's name and date, every type's rows, and this page's "Linked from" lines."""
```

**D365 seeding and a declared deal type.** Seeding (`bin/manifold_seed.py`) and a generated type can read the same opportunity export, and they do different jobs. Seeding proposes curated pages, once: a customer page and an engagement page per opportunity, which people then own and findings grow. A generated `deal` type, declared over a folder of opportunity snapshots with `customer_field` set to the account name, keeps one page per opportunity current every night and takes no edits. Use seeding to start the curated pages and a `deal` type to see the pipeline as it stands. An engagement page can name its deal in frontmatter (`deals: [opp-1001]`), and the deal page then lists it. Seeding is unchanged in this release; it is planned to read from a declared source in a later one.

## House rules

Each owner writes a few rules into the instructions of every surface that writes to the library. They are about what goes into Manifold and how it is kept. An invented example set:

1. Every finding says where it came from.
2. A finding is filed under the customer it is about.
3. Personal notes about people live in the private folder, outside the shared library.
4. Secrets are redacted on write and never pasted into a finding.
5. Something learned outside Manifold is saved as an external lead until someone checks it.

This is an example; write your own. The code backs three of them: it redacts common secret shapes on write, it holds a finding filed under the wrong customer, and it carries the external lead level through the merge.

## Customers

Customer folders are an optional adapter. Set `customers_dir` to the folder holding one subfolder per customer, and `customer_map_path` to a customer map kept outside this repo. It ties each customer folder to its other names. `examples/sample/customer-map.json`:

```json
{
 "customers": {
  "Contoso Ltd": {
   "account_ids": ["acct-contoso"],
   "account_names": ["Contoso Ltd"],
   "domains": ["contoso.example"],
   "aliases": [],
   "projects": {"Discovery": "opp-1001"}
  }
 },
 "entities": {}
}
```

A finding whose `customer` does not match the page it targets is held, with a reason such as `customer mismatch: finding Fabrikam Inc, page Contoso Ltd`. So is a new note for an unknown customer. This guards against misfiling, not against connection: when a finding really does belong on another customer's page, it carries `cross_customer: deliberate` and the merge accepts it.

## What to leave out

Your customer pages, people pages, house rules text and customer map stay out of any public repo, a fork of this one included.

Transcript capture is off by default, because a transcript can hold anyone's content. Turn it on for named folders only (`capture_scope`).

Personal notes about people (rapport notes) go to the private folder (`private_dir`, by default `private` inside the state folder), never the shared library. The person page keeps a one-line pointer in their place.
