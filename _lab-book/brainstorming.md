# Brainstorming

These are brainstorming notes of random ideas. Nothing here is planned: the plan is in `implementation-plan.md`.

The marker at the beginning of a heading gives the status:

- ✅ approved, to be planned/implemented later
- ❌ rejected
- ⏹️ rejected but will be revisited later for final decision
- no marker: not decided yet

Each idea has its own commit. The message is the marker, if there is one, and the title of the idea: `Brainstorming: <marker> <title>`.


## ❌ Encode Colors With a Custom Syntax

### Initial Idea

Encode all colors with something short, like `[red]…[/red]`, instead of keeping tags like `<h2 color="red">`. Other brackets are possible, like `[[…]]`.

- **Why:** the main objective of the mirror is to work with AI. Keeping all information from Notion comes second.
- **Names:** `red` for the text and `bg-red` for the background. Or `fg-red` for the text, because it explains itself.


### Notes

**Today:** colored headings, paragraphs, quotes and list items become Markdown with a `<span>`, e.g. `## <span color="red">Title</span>`. Callouts and parts of tables keep Notion’s `color="…"`.

**Options:**

| Notation                     | Extra characters | In a Markdown preview                | Risk                  |
| ---------------------------- | ---------------- | ------------------------------------ | --------------------- |
| `<span color="red">…</span>` | 25               | Tags hidden, color only with CSS     | None                  |
| `[red]…[/red]`               | 11               | Brackets visible, never a color      | Can turn into a link  |
| `<fg-red>…</fg-red>`         | 17               | Tags hidden, color only with CSS     | None                  |

- `[red]Title[/red](2024)` becomes a link with the text “/red”, because brackets mean “link” in Markdown.
- `[[…]]` is a wiki link in Obsidian and similar tools.
- `<span color="red">` has no effect by default, not even for the text color. Only the old `<font color="red">` does. So `<span>` and `<fg-red>` need the same amount of CSS.
- `<fg-red>` is our own notation. `<span color="red">` is the one that Notion documents.
- `<fg-red>` works in headings, paragraphs, lists, quotes, links and table cells. Tested in Chrome, with one CSS rule per color: `fg-red { color: red }`.
- `<span color="red">` needs an attribute selector in CSS: `span[color="red"]`. The newer `attr()` function reads the color from the attribute, but doesn’t work with Notion’s names for backgrounds, like `yellow_bg`.

**Claude’s advice:** `<fg-red>` and `<bg-red>` if we want something shorter. The gain for AI is small, because it understands all of these.

- Table rows and columns can’t be inside a color tag: browsers move the tag out of the table, and the color is lost.
- So callouts, table rows and table columns keep an attribute, but with the same names: `color="bg-yellow"` instead of `color="yellow_bg"`.

**Decision:** 🤠 rejected. Keep Notion’s `color="…"` everywhere, with `<span>` around text.

- Callouts and tables need an attribute anyway. Short tags would add a second syntax, with its own CSS rules.
- With the attribute, one CSS rule per color is enough for all tags: `[color="red"] { color: red }`.

**Related:**
- 🧞‍♂️ AI can’t guess what a color means to you. A short legend in the `CLAUDE.md` of the data repo would help more than any notation.
- 🤠 I don’t have real meaning associated with colors – it’s not like emoji annotations.


## ⏹️ Continue Interrupted Runs Where They Stopped

### Initial Idea

All content = A-Z. A run is interrupted after E, and A-E is completely saved. The next run continues with F-Z, then does A-E again.

- **Progress:** if a run can’t do everything in one session, the tool keeps progressing. Otherwise, it would always process A-E.
- **Recent content:** at the end, everything has been checked as recently as possible.


### Notes

**Current choice:** each run starts again from the beginning. An interrupted run changes nothing in `pages/`.

- F-Z + A-E is everything. So it takes as long as starting again from A, but needs more code.
- After a crash caused by our code, what was saved can be wrong. Starting again solves that too.
- Notion has no usage limit, only a limit on speed. So starting again only costs time.

**When it becomes useful:** only if a run can’t finish in one session. That’s far away: GitHub allows [6 h per job](https://docs.github.com/en/actions/reference/limits), and a full run should take about 30 min.

**Decision:** 🤠 probably too complicated for what it’s worth. Keep it for later.

**Revisit:** if runs are regularly interrupted before the end, or get close to the 6 h of GitHub.


## ✅ Write File Paths From the Root

### Initial Idea

`pages/Shared/Databases/Renamed Database.tsv` contains `../../../files/filename.png`. That kind of path is ugly, because it leads to another root. Can we write it from the root, like `/files/filename.png` or `@/files/filename.png`?

- **Doubt:** it probably doesn’t work in regular Markdown editors and previewers.


### Notes

**Today:** all paths are relative to the file that contains them, in Markdown, TSV and front matter.

**Where does `/files/…` work?**

| Tool                          | `/files/…`                                              | `@/files/…` |
| ----------------------------- | ------------------------------------------------------- | ----------- |
| GitHub                        | Yes, from the root of the repo                          | No          |
| VS Code, editor and preview   | Yes, if the data repo is the open folder                | No          |
| Obsidian                      | Yes according to users, if the data repo is the vault   | No          |
| Simple Markdown previewers    | No, they look at the root of the disk                   | No          |
| TSV and front matter          | Nothing makes these paths clickable, so nothing to lose | Same        |

- `@/` is a convention of JavaScript projects, not of Markdown.

**Advantages of `/files/…`:**

- The path of a file is the same everywhere. So one search finds all pages that use it.
- When a page moves, its links to files don’t change. The Git diff is smaller.

**Drawbacks:**

- Images don’t show in simple previewers, or in VS Code when another folder is open.
- AI can read `/files/…` as a path from the root of the disk. The `CLAUDE.md` of the data repo must explain it in one sentence.

**Links between pages:** better relative. They usually lead to something close, so they’re short. From the root, each row of a TSV would repeat the full path of its database in `_file`.

**Claude’s advice:** one rule for Markdown, TSV and front matter. A path that stays in `pages/` is relative. A path that leads to `files/` starts from the root: `/files/filename.png`.

**Decision:** 🤠 approved, with this rule.
