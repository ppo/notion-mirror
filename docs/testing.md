# Testing

Two different things to test:

| What                             | Where                        | With which Notion content       |
| -------------------------------- | ---------------------------- | ------------------------------- |
| The code (automated)             | tool repo, `tests/`          | saved API responses, no access  |
| The tool against the real Notion | `.sandbox/` in the tool repo | Notion Kitchen Sink             |

A new data repo needs no test: `init` checks the token and the shared pages (see `specs.md` – Init Command).


## Automated Tests

- **Unit tests:** naming/sanitizing/collisions (incl. first free suffix, fullwidth, final `.md`), link rewriting (incl. database ID vs data source ID, paths to `files/`), Markdown conversions (toggles, colors, headings), media rewriting, unknown-block resolution (nested, 404, unsupported types), property → YAML/TSV mapping, TSV escaping, `default-settings.yaml` loads, settings merge + unknown keys, state migrations (one sample state file per past version), format-version checks (older tool refuses to run), runner detection (GitHub, local, inside Actions), workflow form fields = CLI options, values given by the workflow = inputs of the action, variables set by the action = those that the code reads, `defaults` in the replacement rules.
- **Run tests** (fake API):
    - Changes: new, changed, moved and deleted items, deleted row, swapped names, links to items added in the same run, renamed relation target.
    - Run without changes: no file written, no commit.
    - Finding items: sub-page unknown to Search, item that only Search knows, page moved during the run.
    - Deletions: item that can't be read → nothing deleted, incomplete query results, mass-delete guard.
    - Interruptions: `data/` unchanged while reading, repaired by the next run while writing.
    - `PAGE`: nothing outside the scope changes, parent not in the state.
    - `--render-only`, incl. an entry older than the state.
    - `--auto`: too early, old enough, unknown time. Which updates save the time.
    - Second run while one is in progress.
    - Unknown files: moved to `quarantine/`, same name twice, new page with the same name.
    - Custom emojis: none, several, one also used as a page icon, an item with the name `_emojis`.
- **Git tests** on temporary repos: rebase in progress, detached HEAD, leftovers of an interrupted run, user's own commits and changes kept, push rejected then rebased, conflict → rebase aborted, no remote, empty `data/` and `files/`, case-only rename.
- **`init` tests** on temporary folders, with fake `gh` and Notion: empty folder, second run changes nothing, existing files kept, existing `pyproject.toml` with and without the tool, or with uncommitted changes, missing `gh`, wrong token, no shared page, public repo. For the `local` runner: warnings about `.env`, other runner than before. Schedule file with both runners: launchd, cron, start times changed by the user.
- **`wipe` tests** (fake API): confirmation refused, unknown files, missing state, run in progress, started on GitHub, inside Actions, next run gives the same files.
- **`status` and `cron` tests** with a fake `gh`: exit codes, banners, disabled workflow, no network, schedule file of the machine. Schedules: simple and other patterns, time zones, months without the 31st.
- **Golden files:** rendering of the fixtures compared with committed expected outputs – any output change fails until the expected files are updated.
    - `tests/golden/kitchen-sink.json`: raw entries of the Kitchen Sink, sanitized. Most of the 26 simple rows are left out.
    - `tests/golden/kitchen-sink.txt`: all the files that they give, in one text.
    - To accept a new output: `uv run pytest --update-golden`, then review the diff.
- **Fixtures:** real API responses captured from the Kitchen Sink, sanitized.


## Notion Kitchen Sink

A page tree in Notion with one example of everything the tool must handle. Its content and how to create it: `kitchen-sink.md`.


### Repeated Runs

What changes in Notion must change in the mirror, and nothing else. A script tests this on the real Notion.

1. Start from a new Kitchen Sink: follow `kitchen-sink.md` – Creation, from step 4.
2. Run `uv run --env-file .env kitchen-sink/check.py`. It checks first that the connection of `.sandbox/` reads “Shared”, but not the root page. Then, for each step, it:
    1. changes the content in Notion
    2. runs the tool in `.sandbox/`
    3. checks the files, the links and the commit
3. Replace and delete images: follow “After You Ran the Tool” in the page “Manual”. Then run the tool.

- The script stops at the first problem. Each step makes a commit in `.sandbox/`, so `git show` there displays what happened.
- Steps: edit, add, rename, move, delete, restore, change a database, change nothing.
- Afterwards, the Kitchen Sink is different from its files. Create it again before the next test.
- The API can't move a page into a column, or rename an option of a select. Automated tests cover the first one. The second one needs no test, because each run renders everything.


## Development Runs

`.sandbox/` in the tool repo (git-ignored) is a data repo for development: its own Git repo (see `kitchen-sink.md` – Creation), no remote. Its `.env` contains the token of the “Dev data repo” connection (see `kitchen-sink.md` – Connections).

- Run the working copy: `uv run --project .. notion-mirror` – each run makes a commit, so `git show` displays what a code change did to the output.
- Never run unreleased code in the real data repo.


### On GitHub

You need this test only after a change in `init`, `action.yaml`, the templates or `runners/github.py`.

It has its own data repo, `.sandbox-github/` (git-ignored). With the workflow file in a data repo, the tool starts each run on GitHub (see `specs.md` – Forwarding). So `.sandbox/` can't do both.

1. Push the tool. If the action changed, move the tag `github-action` too. GitHub installs both from there.
2. Create `.sandbox-github/` with `git init`, and connect it to a private GitHub repo of your own.
3. In this folder, link the token: `ln -s ../.sandbox/.env .env`.
4. Run `uv run --project .. notion-mirror init`.
5. Start a run: `uv run --project .. notion-mirror`.
