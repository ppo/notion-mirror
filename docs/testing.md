# Testing

Two different things to test:

| What                             | Where                        | With which Notion content       |
| -------------------------------- | ---------------------------- | ------------------------------- |
| The code (automated)             | tool repo, `tests/`          | saved API responses, no access  |
| The tool against the real Notion | `.sandbox/` in the tool repo | Notion Kitchen Sink             |

A new data repo needs no test: `init` checks the token and the shared pages (see `specs.md` – Init Command).


## Automated Tests

- **Unit tests:** naming/sanitizing/collisions (incl. first free suffix, fullwidth, final `.md`), link rewriting (incl. database ID vs data source ID), Markdown conversions (toggles, colors, headings), media rewriting, unknown-block resolution (nested, 404, unsupported types), property → YAML/TSV mapping, TSV escaping, `default-settings.yaml` loads, settings merge + unknown keys, state migrations (one sample state file per past version), format-version checks (older tool refuses to run), runner detection (GitHub, local, inside Actions), workflow form fields = CLI options, `defaults` in the replacement rules.
- **Run tests** (fake API):
    - Changes: new, changed, moved and deleted items, deleted row, swapped names, links to items added in the same run, renamed relation target.
    - Run without changes: no file written, no commit.
    - Finding items: sub-page unknown to Search, item that only Search knows, page moved during the run.
    - Deletions: item that can't be read → nothing deleted, incomplete query results, mass-delete guard.
    - Unfinished runs: continued, too old → started again, `pages/` unchanged.
    - `PAGE`: nothing outside the scope changes, parent not in the state.
    - `--render-only`, incl. an entry older than the state.
    - Second run while one is in progress.
    - Custom emojis: none, several, one also used as a page icon.
- **Git tests** on temporary repos: rebase in progress, detached HEAD, leftovers of an interrupted run, user's own commits and changes kept, push rejected then rebased, conflict → rebase aborted, no remote, empty `pages/` and `files/`, case-only rename.
- **`init` tests** on temporary folders, with fake `gh` and Notion: empty folder, second run changes nothing, existing files kept, missing `gh`, wrong token, no shared page.
- **Golden files:** rendering of the fixtures compared with committed expected outputs – any output change fails until the expected files are updated.
    - `tests/golden/kitchen-sink.json`: raw entries of the Kitchen Sink, sanitized. Most of the 26 simple rows are left out.
    - `tests/golden/kitchen-sink.txt`: all the files that they give, in one text.
    - To accept a new output: `uv run pytest --update-golden`, then review the diff.
- **Fixtures:** real API responses captured from the Kitchen Sink, sanitized.


## Notion Kitchen Sink

A page tree in Notion with one example of everything the tool must handle. Its content and how to create it: `kitchen-sink.md`.


### Scenario

Run the tool, make these changes in Notion, run it again, and review the Git diff:

1. Edit a page; edit only a property of a row.
2. Add a sub-page, a row, a database.
3. Rename a page that others link to, and a relation target; change only the case of a title; swap the titles of two siblings.
4. Move a page with sub-pages; move a page into a column.
5. Delete a page and a row; archive a row (if Notion offers it); restore one of them.
6. Change the first view's sort, a select option's name, a database's title.
7. Replace and delete images: follow “After You Ran the Tool” in the page “Manual”.
8. Run again without any change → no commit.


## Development Runs

`.sandbox/` in the tool repo (git-ignored) is a data repo for development: `git init` inside, no remote. Its `.env` contains the token of the “Dev data repo” connection (see `kitchen-sink.md` – Connections).

- Run the working copy: `uv run --project .. notion-mirror` – each run makes a commit, so `git show` displays what a code change did to the output.
- Never run unreleased code in the real data repo.
