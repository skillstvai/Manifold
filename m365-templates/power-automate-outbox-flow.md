# Outbox flow for Power Automate (template)

This is a template to adapt, not a working artifact: a description of a flow, not an export you can import. Replace each `{{PLACEHOLDER}}`, then build the flow by hand in Power Automate. Nothing here has been run as a flow.

The flow exists for a surface that cannot create files in the library itself, such as a chat assistant, a form or a phone shortcut. It turns one message into one inbox finding. The nightly merge then treats it like any other.

| Placeholder | What goes there |
|---|---|
| `{{OUTBOX_SOURCE}}` | Where findings arrive: a SharePoint list named, for example, `Manifold outbox`, or a shared mailbox |
| `{{LIBRARY_NAME}}` | The library that `brain_dir` syncs (see `sharepoint-layout.md`) |
| `{{SURFACE}}` | A short name for what sent the finding, such as `chat` or `routine`; letters, digits and hyphens |
| `{{WINDOWS_TIME_ZONE}}` | Your time zone as Power Automate names it, for example `Central Standard Time`. Use the zone your config's `timezone` names |

## Trigger

**When an item is created** in `{{OUTBOX_SOURCE}}` (for a list), or **When a new email arrives** in it (for a mailbox). Each item carries:

- `Title`: one line, the finding's title.
- `Text`: the finding itself.
- `Page`: the id of the page it is for, as a path inside the library (for example `customers/Contoso Ltd/customer.md`), or `new` for a new note.
- `Customer`: the customer's folder name, exactly as it is spelled under `customers/`, or `_general`.
- `Source`: one line saying where the finding came from.

For a mailbox, the subject is the title, the body is the text, and the other three come from lines at the top of the body; or fix them in the flow for that mailbox.

## The one action

**Create file** in `{{LIBRARY_NAME}}`, folder `inbox/`.

File name, `<yyyy-MM-dd-HHmmss>-<surface>-<slug>.md`:

```text
@{formatDateTime(convertFromUtc(utcNow(), '{{WINDOWS_TIME_ZONE}}'), 'yyyy-MM-dd-HHmmss')}-{{SURFACE}}-@{toLower(replace(trim(triggerBody()?['Title']), ' ', '-'))}.md
```

Keep the slug to letters, digits and hyphens; strip anything else in the expression, or the file name may be refused.

File content, exactly this shape (it is what `bin/manifold_inbox.py` writes and what the nightly merge reads):

```text
---
type: inbox-finding
status: unverified
page: @{triggerBody()?['Page']}
customer: @{triggerBody()?['Customer']}
surface: {{SURFACE}}
source: @{triggerBody()?['Source']}
created: @{formatDateTime(convertFromUtc(utcNow(), '{{WINDOWS_TIME_ZONE}}'), 'yyyy-MM-dd HH:mm')}
---

# @{triggerBody()?['Title']}

@{triggerBody()?['Text']}
```

Every frontmatter value is one line. `type: inbox-finding` and `status: unverified` never change: nothing that arrives this way is verified.

## What makes the nightly hold a file

A file the merge cannot place stays in `inbox/` untouched and is listed, with its reason, in `inbox/_held.md`. Two causes matter most for a flow:

1. **A `page` that does not exist.** `Page` must be the path of a page that is already in the library (or `new`). A typo, or a page that has been renamed, holds the file with `target page does not exist`.
2. **A `customer` that does not match.** The finding's `Customer` must be the customer of the page it targets. A finding filed under a different customer than its page is held with `customer mismatch`; a new note for a customer the library does not know is held with `unknown customer`.

Fix the file in `inbox/` (or the page), and the next nightly run merges it. A finding for a page outside `customers/`, `people/`, `patterns/`, `notes/`, `documents/` and the folders of your curated declared types is held too: a generated page, such as an offering or a problem, comes only from its source. Inside a curated declared type's folder, a `Page` that does not exist yet is not held: the merge creates that page.
