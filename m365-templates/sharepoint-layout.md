# SharePoint library layout (template)

This is a template to adapt, not a working artifact. Replace each `{{PLACEHOLDER}}` with your own value, then create the folders by hand in the library. Nothing in Manifold creates the library for you.

| Placeholder | What goes there |
|---|---|
| `{{SITE_URL}}` | The SharePoint site that holds the library, for example `https://example.sharepoint.com/sites/manifold` |
| `{{LIBRARY_NAME}}` | The document library's name, for example `Manifold` |
| `{{OWNER_NAME}}` | The person the library belongs to, the same as `owner_name` in the config |
| `{{MIRROR_FOLDER}}` | The folder that receives the `.docx` mirror, the same as `mirror_dir` in the config, for example a library or folder named `Manifold mirror` |

## The folders

The library `{{LIBRARY_NAME}}` on `{{SITE_URL}}`, owned by `{{OWNER_NAME}}`. Its top folder is what `brain_dir` points at once it is synced.

```text
{{LIBRARY_NAME}}/
  customers/            one folder per customer: customer.md and engagements/
  people/               one page per person
  patterns/             approaches that worked, written once and reused
  offerings/            generated from the offer catalog
  problems/             generated from the offer catalog
  decisions/            an example: one folder for each page type you declare in the config
  notes/                dated notes, one folder per customer plus _general
  documents/            one page per deliverable file in the customer folders
  sessions/             Claude Code session summaries
  inbox/                findings waiting for the nightly merge
    _archive/           findings already merged
  ops/
    morning/            the nightly job's morning notes, one per day
  _import/              earlier .docx pages for the one-time import; not indexed
```

Beside it, not inside it: `{{MIRROR_FOLDER}}`, a folder in a library Work IQ indexes. The nightly merge writes one `.docx` copy of each page there. Nobody edits it.

## Who writes where

| Folder | People edit it | Written by Manifold |
|---|---|---|
| `customers/`, `people/`, `patterns/`, `notes/` | yes, by hand, keeping the page shape (frontmatter, `## Current truth`, the timeline marker, `## Timeline`) | the nightly merge adds timeline lines and new notes; seeding creates customer and engagement pages |
| `inbox/` | any surface may add one finding file; never edit or delete another's | the nightly merge reads it, moves merged files to `_archive/` and lists held ones in `_held.md` |
| `offerings/`, `problems/` and the folder of any other generated type | no: change the source instead | the nightly merge, from the type's source |
| the folder of a curated declared type, such as `decisions/` | yes, by hand, keeping the page shape | the nightly merge adds timeline lines, and creates a page that a finding names |
| `sessions/` | no | session summaries |
| `inbox/_archive/`, `ops/morning/`, `documents/` | no (add what a document was built from through Claude Code, not by hand) | the nightly merge only |
| `{{MIRROR_FOLDER}}` | no | the nightly merge only; the pages are the source of truth |
| `_import/` | drop the earlier pages here once | read by the one-time import, never written |

## What stays out of the library

- **The private folder** (`private_dir`), with rapport notes about people. It must not sync to a shared library.
- **The state folder** (`state_dir`), with the search index, the logs, the lock file and the working files. It changes all the time and is rebuilt from the pages; keep it on the local disk.
- **The customer map and the deny list.** They name every customer; keep them in your own folders, outside the library and outside any repo.

## Sync it to the PC

Manifold reads and writes ordinary files, so the library has to be a local folder:

1. Open `{{SITE_URL}}` in a browser and go to the `{{LIBRARY_NAME}}` library.
2. Choose **Add shortcut to My files**. The library then appears in File Explorer under your OneDrive folder, for example `C:\Users\you\OneDrive - Contoso\{{LIBRARY_NAME}}`.
3. In File Explorer, right-click the folder and choose **Always keep on this device**, so the nightly merge never meets a file that is only in the cloud.
4. Set `brain_dir` in the config to that folder.
