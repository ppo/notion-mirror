# Notion Mirror – Specifications

Specs from a design discussion with Pascal. Everything here is validated unless marked **To verify**, **To be defined** or **To decide**.

- How to work on this project (rules for Claude Code): `CLAUDE.md`
- Notion's concepts, terminology and API facts: `notion.md`
- How to test: `testing.md`


## Table of Contents

- [Goal](#goal)
- [Repositories](#repositories)
- [Execution](#execution)
    - [Several Machines](#several-machines)
    - [Forwarding](#forwarding)
    - [Runner Adapters](#runner-adapters)
- [Project Structure](#project-structure)
    - [Tool](#tool)
    - [Data](#data)
- [Setup](#setup)
    - [Init Command](#init-command)
    - [Explanation for AI](#explanation-for-ai)
    - [Schedule](#schedule)
    - [Tool Installation](#tool-installation)
- [CLI](#cli)
    - [Status Command](#status-command)
- [Reading Notion](#reading-notion)
    - [Walk](#walk)
    - [Scope](#scope)
    - [Cost](#cost)
- [Updating the Mirror](#updating-the-mirror)
    - [Deletions](#deletions)
    - [Unknown Files](#unknown-files)
- [Run Lifecycle](#run-lifecycle)
    - [Interrupted Runs](#interrupted-runs)
- [Git Integration](#git-integration)
- [Raw Content](#raw-content)
- [Output Layout](#output-layout)
- [Naming](#naming)
    - [Sanitizing](#sanitizing)
    - [Collisions](#collisions)
- [Links](#links)
- [Page Markdown](#page-markdown)
    - [Front Matter](#front-matter)
    - [Body](#body)
    - [Conversions](#conversions)
- [Files](#files)
- [Custom Emojis](#custom-emojis)
- [Databases](#databases)
    - [Rows](#rows)
    - [TSV](#tsv)
    - [YAML](#yaml)
    - [Views](#views)
- [State File](#state-file)
- [Format Versions](#format-versions)
- [Settings](#settings)
- [HTTP Client](#http-client)
- [GitHub Actions](#github-actions)
    - [Composite Action](#composite-action)
    - [Workflow](#workflow)
- [Testing](#testing)
- [Known Limitations](#known-limitations)
- [Rejected Alternatives](#rejected-alternatives)
- [Open Points](#open-points)
    - [Updates During the Day](#updates-during-the-day)
    - [Open Source – To Decide](#open-source--to-decide)
    - [Files for Heavy Uploaders](#files-for-heavy-uploaders)
    - [Other Points](#other-points)


## Goal

Export Notion content to a Git repo:

1. **Primary:** make Pascal's notes usable by Claude (Claude Code, Claude Projects…) without manual Notion exports/imports. → Output must be clean, self-explanatory Markdown that an LLM reads well: plain structures over exotic syntax, no noise, nothing meaningful lost (e.g. colors).
2. **Secondary:** backup and version history → diff-friendly, stable output.

Requirements:

- **Exact:** the mirror shows the state of Notion at the time of the run. When exactness and speed conflict, exactness wins.
- Periodic and repeatable: one full update per day, plus on-demand runs – on GitHub or on one machine (Mac, VPS).
- Export everything shared with the integration, or only given page(s) with all their sub-pages.
- File and folder names without Notion IDs (except in `files/`, see Files); clean links; no signed URLs.
- The content stays usable without Notion and without this tool.


## Repositories

Code and data are separate repos – the tool can be open sourced, the notes stay private.

| Content                    | Repo                | Visibility | Local path            |
| -------------------------- | ------------------- | ---------- | --------------------- |
| **Tool:** source code      | `ppo/notion-mirror` | public     | `~/dev/notion-mirror` |
| **Data:** exported content | `ppo/notion`        | private    | `~/doc/Notion`        |


## Execution

Each data repo has **one place** where the tool runs: its **runner**.

- `github`: GitHub Actions. This is the default.
- `local`: a machine (Mac, VPS).
- Later: GitLab and other CI services.

A Git remote is only storage. It says nothing about the runner.

**How the tool knows the runner:** by the runner's own file in the data repo. No setting repeats it.

- `.github/workflows/notion-mirror.yaml` exists: `github`.
- No such file: `local`.

**Test or production:** the tool doesn't need to know. A test is just another data repo (see `testing.md`).


### Several Machines

The same data repo can be cloned on several machines. With the `local` runner, any of them can run `update`, but not at the same time:

- Each run starts with a pull and ends with a push. So one run after the other works.
- If two runs overlap, the second push conflicts. The tool stops with Git's error (see Git Integration).


### Forwarding

With the `github` runner, `update` and `wipe` typed on a machine start the GitHub workflow with the same options.

- The tool says so, and prints the link to the workflow's runs.
- GitHub only sees what's pushed. The tool warns about local changes or commits that aren't pushed.
- Exit codes:
    - `0`: workflow started.
    - `1`: `gh` is missing or not logged in. The tool prints the link to start the workflow by hand.
- Inside Actions (`GITHUB_ACTIONS=true`), nothing is forwarded.
- `init`, `status` and `cron` always run on the machine.


### Runner Adapters

One module per runner in `runners/`, with the same functions. The rest of the code doesn't know which runner it uses.

- Files that `init` creates.
- Start a run.
- Current, last and next runs (for `status` and `cron`).


## Project Structure

### Tool

```
~/dev/notion-mirror/
├── .editorconfig
├── .github/workflows/ci.yaml   # lint + tests
├── .gitignore
├── .python-version
├── .sandbox/                   # development data repo (git-ignored, see testing.md)
├── .sandbox-github/            # the same, to test the run on GitHub
├── action.yaml                 # GitHub Action used by data repos
├── CLAUDE.md
├── pyproject.toml
├── uv.lock
├── README.md
├── docs/
├── kitchen-sink/               # test content for Notion, and its scripts (see kitchen-sink.md)
├── src/notion_mirror/
│   ├── cli.py                  # entry point
│   ├── export.py               # orchestration of a run
│   ├── wipe.py                 # back to the initial state
│   ├── status.py               # overview, runs on GitHub
│   ├── prompt.py               # questions to the user
│   ├── settings.py             # settings, token
│   ├── notion/                 # reading Notion
│   │   ├── client.py           # API client
│   │   ├── ids.py              # IDs in URLs
│   │   ├── tree.py             # enumeration, scope
│   │   ├── fetch.py            # page fetching, unknown-block resolution
│   │   └── icons.py            # uploaded icons of callouts
│   ├── render/                 # writing the output
│   │   ├── naming.py           # file names
│   │   ├── links.py            # paths of all items, links between them
│   │   ├── markdown.py         # pages
│   │   ├── convert.py          # Notion's Markdown to plain Markdown
│   │   ├── properties.py       # property values
│   │   └── databases.py        # TSV, YAML
│   ├── repo/                   # managing the data repo
│   │   ├── init.py             # creation
│   │   ├── git.py              # pull, commit, push
│   │   ├── state.py            # state, checkpoints
│   │   ├── migrations.py       # state migrations
│   │   ├── cache.py            # raw cache
│   │   ├── files.py            # Notion-hosted files
│   │   └── quarantine.py       # unknown files
│   ├── runners/                # where the tool runs (see Runner Adapters)
│   │   ├── github.py
│   │   ├── local.py
│   │   └── schedule.py         # cron lines in words, next run
│   ├── default-settings.yaml   # package data
│   └── templates/              # data repo files, copied by `init` (package data)
└── tests/
```

- The Python package is `notion_mirror`, the CLI command is `notion-mirror`.
    - `[project.scripts] notion-mirror = "notion_mirror.cli:main"`
- Dependencies: `httpx`, `PyYAML`. Dev: `ruff`, `pytest`, `respx` (HTTP mocking).
- Python version: `requires-python` = the oldest version the code supports. Any compatible version works wherever the tool is installed (GitHub, Mac, VPS…) – `uv` installs one if needed. `.python-version` (tool repo, development only) = latest stable.
- The tool never assumes it runs in its own repo: all paths are relative to the current directory (= data repo root).


### Data

```
~/doc/Notion/
├── .github/                          # only with the `github` runner
│   ├── workflows/notion-mirror.yaml  # schedule + dispatch, uses the tool's action
│   └── dependabot.yml                # version updates
├── .notion-mirror/                   # what only makes sense with the tool
│   ├── settings.yaml                 # optional, see Settings
│   ├── state.json                    # state
│   ├── quarantine/                   # only if needed, see Unknown Files
│   └── raw/                          # raw content (not committed)
├── data/                             # pages and databases
│   └── _emojis.tsv                   # custom emojis, see Custom Emojis
├── files/                            # Notion-hosted files
├── .env                              # secrets (not committed)
├── .gitignore                        # .env, .venv/, schedule file
├── CLAUDE.md                         # explains the mirror to AI
├── pyproject.toml                    # Python project, with the tool as a dependency
└── uv.lock                           # exact version of the tool
```

- This document writes `settings.yaml`, `state.json`, `quarantine/` and `raw/` without their folder `.notion-mirror/`. Messages to the user give the full path.
- **Other tools** can work in the same data repo. Notion Mirror only writes in `.notion-mirror/`, `data/` and `files/`. The other files that `init` creates belong to the user.
- **To stop using the tool:** uninstall it, and delete `.notion-mirror/` and the workflow or schedule file. `data/` and `files/` stay as they are.
- `data/` and `files/` always exist and always contain a `.gitkeep`. So Git never fails on a missing or empty folder.
    - One function creates what's missing, `.notion-mirror/` too. `init` calls it, and so does every run before anything else.
- GitHub documents `dependabot.yml` only as `.yml`, not `.yaml`.


## Setup

How to create a new export project (= data repo).

1. **Create a Notion integration** at https://www.notion.so/developers/connections. You must be a workspace owner.
    - Authentication method: **API token**, not OAuth. OAuth is for apps that many Notion users install.
    - Capabilities (Configuration tab): **Read content** and **Read user information** (without email). No write capabilities.
    - Copy its API token (Configuration tab).
2. **Share your content:** give the integration access to each top-level page to export. Sub-pages inherit access.
    - All pages in one place: the integration's **Content access** tab.
    - Or page by page in Notion: page `•••` → Connections.
3. **Create the data repo:** in a new folder, run `uvx notion-mirror init`. It asks what it needs (see Init Command).
4. **Adapt**, if needed: `.notion-mirror/settings.yaml` and the schedule.
5. **Run the first export:** `uv run notion-mirror`. There is no state yet, so it exports everything.

No separate test: `init` checks the token and the shared pages. If the result isn't what you want, `wipe` goes back to the start.


### Init Command

`notion-mirror init [--runner github|local] [--schedule]` does everything that can be automated. Default runner: `github`.

- A data repo that exists already keeps its runner. It's `local` if there's no workflow file, but a state file or a `pyproject.toml` with the tool.
- From `github` to `local`: it refuses, and says to delete the workflow file first.
- From `local` to `github`: `--runner github` adds the workflow file.
    - An active schedule file can stay. From then on, it starts the run on GitHub.
- It never overwrites a file. It only changes an existing `pyproject.toml`, to add the tool (step 6).
- It skips the steps that are already done. So it can run again after a problem.

Steps:

1. Check what's required:
    - The programs `git`, and `gh` (logged in) for `github`. If one is missing, explain how to install it, and stop.
    - If the tool isn't in the committed version of an existing `pyproject.toml`: this file and `uv.lock` have no uncommitted changes. Otherwise, stop. The commit of step 7 would contain these changes too.
2. Get the token (see Tool Installation – Token). If absent, ask for it (hidden input).
3. Check the token: list the top-level pages that the integration sees, and ask for confirmation. This finds the most likely mistake: a page that isn't shared.
4. Run `git init`.
5. Create the files from the templates, and the folders.
    - If there is already a `CLAUDE.md` that doesn't mention `/files/`, print the text to add to it (see Explanation for AI).
6. Install the tool: `uv sync` creates `uv.lock` and `.venv/`.
    - If there is already a `pyproject.toml` without the tool, `uv add` adds it first.
7. Create the first commit, with only the files that `init` created or changed.
8. Finish the setup of the runner:
    - `github`:
        1. If there is no remote, offer to create a **private** GitHub repo (`gh repo create`).
            - If there is already a remote that's public, warn and ask for confirmation. This check comes before step 2.
        2. Push.
        3. Store the token: `gh secret set NOTION_TOKEN`. No copy stays on the machine.
    - `local`:
        1. Store the token in `.env`, unless it came from the environment.
        2. If there's a remote that anyone can read, warn that the repo is public. No question: public and private are both valid.
            - The tool asks the Git host without login. So it needs no `gh`, and works with any host.
            - If the host doesn't answer, the tool says nothing.
        3. Warn if `.env` isn't in `.gitignore`, or if the token isn't in `.env` (see Schedule).
9. With `--schedule`: create the schedule file (see Schedule). Warn if it already exists, or if `.gitignore` doesn't contain it.
10. Print what's left to do.
    - With `--schedule`: the command that activates the schedule file.
    - With `local`, without `--schedule`: say that nothing starts by itself, and name the option.


### Explanation for AI

`init` creates a short `CLAUDE.md` in the root of the data repo. It explains what AI can't guess:

- `data/` and `files/` are a mirror of Notion. Nothing must be changed or added there, because the next run undoes it.
- A path that starts with `/files/` starts from the root of the data repo, not of the disk.
- The path of a note changes when the page moves. Its ID stays the same: `_notion.id` in the front matter.

The file belongs to the user. The tool never changes it afterwards.


### Schedule

- `github`: in the workflow file. But GitHub can start a run hours late, or not at all.
    - So a machine can be a second trigger, with a schedule file.
- `local`: only with a schedule file.
- User guide: `schedule.md`.
- **Schedule file:** one file, for launchd on macOS or for cron on Linux.
    - Only `init --schedule` creates it, with both runners, in the root of the data repo.
    - `init` never activates it, but prints the command that does.
        - This command **moves** the file to the folder of the system. So the active file is the only one.
        - Until then, Git ignores the file.
    - To change it: run `init --schedule` again, or edit the active file. launchd must then load it again.
    - It calls `notion-mirror --auto`.
        - With `github`, that only starts the run there (see Forwarding). The machine isn't a second runner.
    - It starts at 05:17, 10:17, 14:17 and 18:17, in the time of the machine.
        - Several times, because the machine can be off or without network.
        - With `github`, each extra start costs ≈ 1 min there.
    - It contains full paths, because launchd and cron don't have the `PATH` of your shell.
        - So it's only valid for the machine where `init` created it.
    - launchd and cron don't load the variables of your shell.
        - So with `local`, `.env` is the reliable place for the token.
    - macOS: `notion-mirror.<folder>.plist`, moved to `~/Library/LaunchAgents/`.
        - The name contains the folder, because each job on a Mac needs its own name.
        - `caffeinate` keeps the Mac awake during the run.
        - Log: `~/Library/Logs/notion-mirror.<folder>.log`
        - Not cron: on a Mac, it skips the runs during sleep, may not reach the login of `gh`, and doesn't read `/etc/cron.d/`.
    - Linux: `notion-mirror-<folder>`, moved to `/etc/cron.d/`.
        - The command needs `sudo`, because the file must belong to root.
        - The name has no dot, because cron on Debian ignores such files.
        - The line contains the user who runs the tool.
        - Log: `journalctl -t notion-mirror`
- **Failed run:** nothing starts it again before the next scheduled run.
    - Nothing is lost: each run reads everything.
    - Short network problems are handled during the run (see HTTP Client).


### Tool Installation

The data repo is a small Python project, managed by [uv](https://docs.astral.sh/uv/).

- The tool is a dependency in `pyproject.toml`. Other tools can be there too.
- `uv.lock` pins its exact version. So every place uses the same version, with the same command.
- **Run:** `uv run notion-mirror …` in the data repo. The rest of this document writes just `notion-mirror`.
- **Source:** [PyPI](https://pypi.org/). Before the first public release: the branch `main` of the tool's Git repo. There is no version tag before this release.
- **Upgrade:** `uv lock --upgrade-package notion-mirror`, commit, push. Dependabot (`uv` ecosystem) can propose it as a PR. Format Versions handles the consequences.
- **Token:** `NOTION_TOKEN` from `.env` in the current directory. If absent, from the environment.
    - `.env` comes first, because it belongs to this data repo. A variable of the shell is the same everywhere, so it could mirror the wrong content.
    - Minimal built-in `KEY=VALUE` parser, no dependency.
- **Development:** see `testing.md`.


## CLI

```
notion-mirror init [--runner github|local] [--schedule]
notion-mirror [update] [--auto] [--dry-run] [--render-only] [--force-delete] [--verbose] [PAGE ...]
notion-mirror status
notion-mirror cron
notion-mirror wipe
```

Commands – all run in the data repo root (see Execution for where they're executed):

- `init`: creates or completes a data repo – see Init Command.
- `update` (default when no command is given): updates the mirror – options below.
- `status`: overview of the data repo – see Status Command.
- `cron`: GitHub runs of the workflow – in progress or queued (with start time), last run (end time, result), next scheduled run and schedule (see Status Command). For scripting: exit `0` no run in progress, `4` run queued or in progress, `1` check impossible (the runner isn't `github`, `gh` missing or not logged in, offline).
- `wipe`: back to the initial state. The next `update` exports everything again.
    1. Ask for confirmation, before forwarding. Inside Actions, don't ask.
    2. Check Git and the state, take the lock and pull, like a run.
    3. Move unknown files to `quarantine/`, like a run.
    4. Delete `state.json`, and the content of `data/`, `files/` and `raw/`. But not `settings.yaml` and `quarantine/`.
    5. Commit and push, like a run.

Options of `update`:

- `PAGE` (positional, 0-n): page ID (with or without dashes) or full Notion URL (extract the 32-hex ID). None = everything shared with the integration.
- `--auto`: update everything, but only if the last full update is old enough. Otherwise, say so and stop with exit code `0`. For runs that nobody starts by hand (see Schedule).
    - Old enough: it started at least 23 h ago. That's 24 h minus a margin, because two starts are never exactly 24 h apart.
    - So several triggers can work together: the first one that comes after this time does the update.
    - The check is in the run, not in the trigger. Runs never overlap, so two triggers can't both do the update.
    - The start time is saved at the end of each full update, with or without `--auto` (see Raw Content).
        - Also if some pages couldn't be read. Otherwise, one unreadable page would make each start a full update.
        - Not after a fatal error or an interruption: the next start tries again.
        - Not with `PAGE`, `--dry-run` or `--render-only`.
    - If the time is unknown or in the future, everything is updated.
- `--dry-run`: read Notion, then print the plan (added/updated/moved/deleted). Change nothing in the mirror, and download no files. The next run reads everything again.
- `--render-only`: re-render everything in scope from the raw cache + state, **no API calls** (e.g. after a converter change). Missing cache entries are reported, not fetched. An entry whose `last_edited_time` is older than in the state counts as missing: another machine has exported a newer version. Same for files not downloaded yet (e.g. after raising `settings.files.max_size_mb`): their cached links have expired, so they're reported, not downloaded.
    - After an interrupted run, `raw/` contains old and new content. The tool renders both, with a warning. The next run corrects it.
    - It deletes nothing: neither items nor files.
- `--force-delete`: bypass the mass-delete guard (see Updating the Mirror – Deletions).
- `--verbose` (`-v`): verbose logging.
- `--render-only` deletes nothing, so it can't be combined with `--force-delete` (usage error).
- `--auto` can't be combined with `PAGE` or `--render-only` (usage error).
- All other combinations are valid.
- Paths are fixed, relative to the current directory (= data repo root). See Project Structure – Data.
- Exit codes (`update`): `0` success; `1` errors (fatal, or some pages failed – successful pages are still written); `2` usage error.
- Progress, on stderr:
    - In a terminal: one live line with the numbers of pages, databases and rows read so far.
    - Elsewhere, e.g. in the log of GitHub: a line at the start of each phase, and one with the numbers at most every 15 s. Each line starts with the time since the start of the run.
- End-of-run summary: counts of added/updated/moved/deleted pages, files, API calls, duration. On GitHub, it's also on the page of the run, as Markdown (`$GITHUB_STEP_SUMMARY`).
- The duration goes from the start of the tool to the end of the writing. It doesn't include the commit and the push, because the commit message contains it.


### Status Command

`notion-mirror status` – what a user wants to know at a glance. With the `github` runner, starts with `git fetch` and warns when the clone is behind (the overview describes the clone).

- If GitHub can't be reached, it says so, and shows the rest.
- Times are in the time zone of the machine, except in the schedule.
- **Banners** (top, only when relevant):
    - GitHub run in progress or queued; next scheduled run soon; last run ended recently. “Soon” and “recently” mean less than 1 h.
    - New tool release available. Only from the first release on PyPI: before, there's nothing to compare with.
- **Updates:**
    - Last change: last commit of the tool (a run that changes nothing makes no commit).
    - Last run and next run: from `cron`, only with the `github` runner. There's no next run if the workflow is disabled on GitHub.
    - Schedule (from the workflow's `schedule` – see below).
    - Schedule on this machine, with both runners: path and start times of the installed schedule file, read from it.
        - No file: say so, and name `init --schedule`.
        - It doesn't say if launchd has loaded the file.
- **Stats:** X pages, X databases, X files (rows not shown).
- **Tool:** installed release vs the release of the last run, settings that differ from the defaults.
- **Scope** (end): mirrored roots – derived from the state (items whose parent isn't mirrored), no API call – and `settings.exclude`.
- **Schedule display:** the workflow's cron lines, humanized for the simple patterns, raw otherwise – no cron library:
    - `M H * * *` → `daily at HH:MM UTC`
    - `M H D * *` → `monthly on day D at HH:MM UTC`
    - anything else → field by field: `Day: X, Month: X, Weekday: X`, then `at HH:MM UTC` if minute and hour are plain numbers, otherwise `Hours: X, Minutes: X` – e.g. `17 3 * * 1-5` → `Day: *, Month: *, Weekday: 1-5 at 03:17 UTC`.
    - If the line has a [`timezone`](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule), it replaces `UTC`.
    - The next run and its banner only for the two simple patterns (easy to compute); GitHub often starts scheduled runs late, so “soon” is approximate.


## Reading Notion

Each run reads **everything** in scope. It never uses edit dates to decide what to read, because some changes don't update them (e.g. a formula, a synced block edited elsewhere).

Notion has no single call that lists a whole workspace, and Search misses items (see `notion.md` – Search). So the tool walks the tree from the top.


### Walk

1. **Find the starting points** with Search: the pages and databases at the top of the workspace, or whose parent isn't accessible. Notion guarantees that Search returns them, because they're shared directly.
    - They go directly in `data/`.
2. **Read each page:**
    1. Retrieve the page: title, dates, parent, icon, cover.
    2. Get its Markdown and resolve its unknown blocks (see Conversions).
    3. Its `<page>` and `<database>` tags are its children. Mentions and plain links aren't.
3. **Read each database:**
    1. Retrieve the database: title, description, icon, cover, data source.
    2. Retrieve the data source: schema.
    3. List the views, and retrieve the first one: column order and sort.
    4. Query all rows, with all their properties. Each row is a page: only its Markdown is still to be read (step 2.2).
    5. List the templates. Each template is a page: read it like in step 2.
4. **Repeat** until there's nothing left to read.
5. **Compare with Search:** if Search returned an item that the walk didn't reach, read it too. Its `parent` gives its place in the tree.

Details:

- **Item without a clear parent:** a page inside a synced block can appear in several pages. Its place is the one given by its `parent`, resolved from block to page if needed (Retrieve a block).
- **Linked database:** the API returns it like a database, but its data source belongs to another database. Skip it: only the original is read (see Output Layout).
- **Database = one item**, if it has a single data source.
    - Its key is the data source ID, its name is the title of the **database**, its parent is the database's parent.
    - Both IDs are stored, because links and `PAGE` can contain either one.
    - Multiple data sources: see Output Layout.
- **Database templates** (Notion's feature to create a row from a model): pages that belong to a database, but aren't rows. A query doesn't return them.
    - They go in the same folder as the rows, with `template: true` in `_notion`.
    - They aren't in the TSV, because they aren't rows.
    - Search returns them too, and they look like rows. Only the list of templates tells the difference.
- **More than 25 references** in a property: Retrieve a page property.
- **Archived rows:** treated as deleted (see `notion.md` – Trash and Archive).


### Scope

- No `PAGE`: everything shared with the integration.
- With `PAGE`: only these pages and what's below them.
    - Nothing outside the scope is written, moved or deleted.
    - An item's path is always its full path in the tree. If a parent isn't in the state, it's retrieved. It gives its name to the folder, but its own file isn't written.
- `settings.exclude` always wins: an excluded item isn't read, and neither is anything below it.


### Cost

| Item           | API calls                                                                                               |
| -------------- | ------------------------------------------------------------------------------------------------------- |
| Page, template | 2: page, Markdown                                                                                       |
| Row            | 1: Markdown                                                                                             |
| Database       | 5 + 1 per 100 rows: database, data source, list of views, first view, list of templates, then the query |

Unknown blocks and long references add a few calls. Example: 1,200 pages, 2,000 rows and 60 databases take ≈ 4,800 calls, i.e. ≈ 28 min at the default speed.


## Updating the Mirror

Once everything is read, the tool compares it with the state, and brings the mirror to the same state as Notion:

- **New item** (not in the state): write its files.
- **Existing item:** render it again. Write its files only if their content differs, so Git only sees real changes.
- **Moved or renamed item** (its path differs from the state; includes everything below it): write its files at the new path, delete the old ones.
- **Item not found:** see Deletions.

Every item in scope is rendered on every run. So links, settings and tool upgrades need no special handling: the next run applies them everywhere.


### Deletions

An item in the state and in scope that the run didn't find is deleted, after these checks:

1. **Complete reading:** if anything couldn't be read, delete nothing in this run.
2. **Confirmation:** retrieve each missing item. A page can move while the tool reads.
    - It returns 404, or it's in the trash or the archive: delete its files, and remove it from the state.
    - Something above it is in the trash: same.
    - It still exists: read it, with everything below it, and keep it.
    - It's excluded now: delete it without retrieving it.
3. **Mass-delete guard:** if more than `settings.deletion.max_items` items would be deleted, delete none, but do everything else.
    - Typical cause: the integration was disconnected from a top-level page.
    - The run ends with an error, so you get a notification. The next run checks again.
    - The confirmation stops as soon as the limit is exceeded, because nothing will be deleted anyway.
    - Confirm with `--force-delete`.


### Unknown Files

The data repo is a replica of Notion: nobody else writes in `data/` and `files/`. But if someone does it by mistake, the tool must not destroy their work.

- **Unknown file:** a file in `data/` that isn't in the state, or a file in `files/` without the ID that the tool gives.
    - Hidden files (e.g. `.DS_Store`) and `data/_emojis.tsv` don't count.
- Each run moves the unknown files to `quarantine/`, where they keep their path: `quarantine/data/todo.md`.
    - If the name exists there already, the file gets a suffix (see Naming – Collisions).
- The run isn't blocked, and its exit code doesn't change. The summary lists the files, and the commit message gives their number.
- `quarantine/` is committed. Otherwise, a run on GitHub would lose the files.
- The folder only exists if there was an unknown file. The tool never deletes anything in it.


## Run Lifecycle

**Order of work:**

1. Check Git, take the lock, then pull.
2. **Read** Notion into `raw/` (see Reading Notion). Download new Notion-hosted files to `files/`.
3. **Plan:** compute the final path of every item, and what to add, update, move and delete.
4. **Render** all items in scope, in memory, from `raw/` and the plan.
5. Move unknown files to `quarantine/`. **Delete** the files of deleted items, the old files of moved ones, and the folders that are empty then.
6. Save the state.
7. **Write** the files whose content changed. Delete what no item uses anymore in `files/`.
8. Commit and push.

Rules:

- **Read everything first, write after.** All final paths are known before the first page is written, so all links are right immediately. And if reading stops for any reason, `data/` hasn't changed: the mirror is never half updated.
    - Exception: `files/` can already contain new files that no page uses yet. The next complete run uses or deletes them.
- **Lock:** one run at a time per folder.
    - The run holds `raw/.lock` with `flock`. A second run stops with exit `1`: “already running”.
    - The operating system releases the lock when the process ends, also after a crash.
- **Moves are not file moves:** old files are deleted, new ones rendered. All deletions come before any writing, so swapped names (`A` → `B`, `B` → `A`) can't overwrite each other. Git detects renames by content: the history is the same.
- **Item that can't be read** (error after all retries): its files stay as they are, and nothing is deleted in this run. The run ends with exit `1`.
    - A row also keeps its line in the TSV.
- **State:** saved atomically (temp file + `os.replace`), after the deletions and before the new files. So after an interruption at any point, it contains every file that the tool wrote.
- **Interruption during steps 5-7:** the next run repairs it, because it compares what it renders with the files, not with the state.


### Interrupted Runs

After an interruption while reading (crash, Ctrl-C, no network), the next run starts again and reads everything.

- It doesn't continue the previous run. What that one read is old, so it must be read again anyway to be exact.
- Nothing is lost: `data/` hasn't changed.


## Git Integration

Same code path on a machine and on GitHub (`git.py`, via the `git` CLI). Skipped entirely on `--dry-run`. A data repo is always a Git repo.

**Tool files** = `data/`, `files/`, `quarantine/`, `state.json`: written only by the tool, one run at a time (see Execution). The user's own files and commits are never touched.

- **Before the run:**
    - Refuse (exit `1`, clear message) if the current directory isn't the root of a Git repo, a merge, rebase or cherry-pick is in progress, or HEAD is detached.
    - `git pull --rebase --autostash` – on GitHub too: a run that waited behind another one starts from the commit of when it was triggered, not from the latest.
    - If the remote can't be found (no network): try again for up to 5 min, like for Notion (see HTTP Client).
    - Leftovers of an interrupted run (uncommitted tool files, unpushed commit) are kept: the run brings everything to the right state.
- **After the run:** if tool files changed → commit only them, even if other changes are staged. Then push.
    - The commit is prepared in a separate index (`GIT_INDEX_FILE`), so what the user staged stays staged.
    - Paths that don't exist anymore are removed from the index first, compared with the real case of the names on the disk. Otherwise Git on macOS ignores a case-only rename (`ideas` → `Ideas`), and links break on GitHub.
    - `git commit -- <paths>` isn't used, because it has the same problem with the case.
    - Files are added even if a `.gitignore` matches them: a page can have any title.
    - Without a new commit, the tool only pushes if a commit of tool files is still waiting.
    - Message: `Notion Mirror <tool release>[ (selected pages)]: N added, N updated, N moved, N deleted – <duration HH:MM:SS>`. The commit history is the run log (no run info in the state).
    - Message of `wipe`: `Notion Mirror <tool release>: wiped`.
    - Push rejected (e.g. `settings.yaml` pushed meanwhile) → `git pull --rebase --autostash`, push again.
- **Conflict** (before or after the run) → `git rebase --abort`, show Git's own message, exit `1`. It can only happen if something else wrote in the tool files, e.g. a run on another machine at the same time.
- **No remote/upstream** → only commit.
- Commit identity: the user's Git config locally; `github-actions[bot]` in Actions (set by the action).
- Manual edits in tool files are overwritten by the next run.


## Raw Content

Path: `.notion-mirror/raw/`

What the tool read from Notion. Not committed: it largely duplicates `data/`. Deleting it is always safe.

The folder contains its own `.gitignore` with `*`. So the `.gitignore` of the data repo doesn't have to name it, for example in a project that existed before `init`.

It has three uses:

- Separate reading from writing (see Run Lifecycle).
- `--render-only`: test a change in the converter without reading Notion again.
- `--auto`: know when the last full update started.

Content:

- One JSON file per item, `raw/<id>.json`:
    - `id`, `last_edited_time`, `fetched_at`
    - `fetch` format version. An entry with another version than the tool's counts as missing (see Format Versions).
    - page or row: metadata, properties, and the Markdown **after** unknown-block resolution
    - database: metadata, schema, first view, row order
- `raw/large-files.json`: the size of each file that's too large to download, by file ID. So `--render-only` can show it too.
- `raw/last-full-update`: the time when it started, in UTC.
- Signed file URLs in it expire after ≈ 1 h. That's fine: files are downloaded while reading, and identified by the stable part of the URL.
- Entries of deleted items are removed.
- **On GitHub:** kept between runs with `actions/cache`.
    - Restore with prefix `notion-raw-`, save under `notion-raw-<run_id>-<run_attempt>`, as entries can't be overwritten.
    - Limits: 10 GB per repo (oldest entries deleted first), 7 days without access.


## Output Layout

```
data/
├── _emojis.tsv                     # see Custom Emojis
├── Projects.md
├── Projects/
│   ├── Van Build.md
│   ├── Van Build/
│   │   └── Wiring.md
│   ├── Ideas.md
│   ├── Ideas.{1}.md                # 2nd sibling page titled “Ideas”
│   ├── Tasks.tsv                   # database “Tasks”: data
│   ├── Tasks.yaml                  # database “Tasks”: information
│   └── Tasks/                      # database “Tasks”: rows
│       ├── Fix the roof.md         # row
│       └── Fix the roof/           # sub-pages of a row
│           └── Notes.md
└── Inbox.md

files/
├── diagram.{12a3b4d5efa678bcd90ef1ab234c567d}.png
└── diagram.{98f7e6d5c4b3a2910f8e7d6c5b4a3921}.png
```

- Every exported item `Name` owns its files `Name.<ext>` and an optional sibling folder `Name/` for its children (created only when needed):
    - Page → `Name.md` (+ `Name/` for sub-pages).
    - Database → `Name.tsv` + `Name.yaml` (+ `Name/` for rows) – inline and full-page DBs alike.
- **To be defined if encountered:** databases with multiple data sources (possible since API 2025-09-03).
- Linked database views (not the source) → not exported as data; just a link to the source DB if exported.


## Naming

Single source of truth for every file and folder name (pages, databases, rows, `files/`).


### Sanitizing

One function `safe_filename(title) -> str`. Replacement lists and their defaults: `default-settings.yaml`. Applied in this order:

1. Normalization:
    - Unicode **NFC** normalization (macOS NFD pitfall).
    - Fullwidth forms (U+FF01-U+FF5E, e.g. `＂` `？` `：` `｜`) → their ASCII equivalents (NFKC on these characters only), so the next steps handle them.
    - Line breaks and tabs → a space. Other control characters removed (incl. NUL).
    - Invisible format characters removed (Unicode category Cf: zero-width space, BOM, bidirectional marks…).
        - Except the zero-width joiner (U+200D), needed by emoji sequences like `👨‍👩‍👧`.
2. Custom replacements (regex): `settings.naming.replacements`, in order.
    - A list in `settings.yaml` replaces the default one, like any list.
    - The item `defaults` inserts the default rules at that position. So your rules can come before or after them, and you still get their updates.
3. Mandatory replacements: `settings.naming.reserved`.
    - Always applied – links and paths depend on them.
    - The set of characters is fixed by the tool – only their replacement can be overridden, individually.
    - A replacement containing a mandatory character, or an unknown character → settings error.
4. Cleanup: whitespace collapsed to a single space; leading `-`, dots and spaces removed; trailing dots and spaces removed.
5. Max `settings.naming.max_length` characters.
    - Cut on a character boundary, then trailing dots and spaces removed again.
    - Whole filename incl. suffix and extension under 255 bytes.
6. Protect our file extensions: Final `.(md|tsv|yaml)` (any case) → `_<ext>`: a page titled `Foo.md` gets `Foo_md.md` and `Foo_md/`, instead of a folder `Foo.md/` that clashes with the file of page `Foo`. Not for `files/`.
7. Empty result → `settings.naming.empty`.

- Target: macOS (and Linux) – any Unicode is fine there except `/` and NUL. Not Windows-safe by default: `"` and reserved names (`CON`, `NUL`, `COM1`…) are allowed. **To decide** if a Windows user appears.
- Emojis are kept as-is; the page icon is not prepended.


### Collisions

- Compared among siblings, **case-insensitively** (APFS default), on the item name **without extension** – an item owns `Name.*` + `Name/`, so page `Foo` and DB `Foo` collide.
    - Not in `files/`: the ID in the name makes it unique (see Files).
- Suffix `.{<n>}` before the extension, starting at 1: first item keeps the plain name, next ones get the first **free** number – applied identically to all files and the folder of the item.
- Assignment ordered by `created_time` then ID, and **persisted in state** so a suffix never jumps to another item.
- `_emojis` is reserved directly in `data/`, for `_emojis.tsv`. An item with this name gets a suffix.
- Only names get suffixes – titles (front matter, `# Title` heading) stay exactly as in Notion.


## Links

- **Paths:** the same rule in Markdown, TSV and YAML.
    - To a page or a database: relative to the file that contains the path.
    - To a file in `files/`: from the root of the data repo, `/files/<filename>`.
        - So the path is the same everywhere: one search finds all the pages that use the file. It doesn't change when a page moves.
        - It works on GitHub. In VS Code, the data repo must be the open folder. Simple Markdown previewers don't show the images.
- All local links use **angle-bracket destinations**, without any encoding: `[Wiring](<Van Build/Wiring.md>)` (CommonMark; works in GitHub, VS Code, Obsidian). `<` `>` `?` `#` can't occur in names (sanitized).
- Titles in links and in the title heading: characters with a meaning in Markdown are escaped with `\`.
- A target is local if it exists in the state file (anything exported, not only the current run's scope) or in this run's plan → local link. Otherwise (never exported, not shared with the integration) → keep the Notion URL unchanged.
    - A Notion URL can contain the ID of the database or of its data source: both are looked up.
    - A linked database leads to its original, by the ID of the data source in its tag.
    - A tag with a label becomes a normal link to the Notion URL. A mention without label stays a tag.
- Notion block anchors (`#<block-id>`) are dropped: they can't resolve locally (the Markdown has no block IDs to anchor to).
- Conversions (local targets; path and title come from the target's state entry):
    - Child page `<page url="…">Title</page>` → `[Title](<…/Title.md>)`.
    - Database `<database …>Title</database>` → `[Title](<…/Title.tsv>)`.
    - Mentions of pages/databases `<mention url="…">Label</mention>` → `[Title](<…>)`.
    - Plain Markdown links to a URL of Notion containing a page ID → `[text](<…>)`.
        - Hosts: `notion.com`, `notion.so` and `notion.site`, with their subdomains. The API returns `app.notion.com`.
- **Labels:**
    - Tags (`<page>`, `<database>`, `<mention>`): the target's current title, like in Notion.
    - Plain Markdown links: the text written by the user is kept, only the destination changes.
- Not 1:1 re-importable into Notion – accepted (not an objective; Notion tags could be recreated later from `.md`/`.tsv` extensions if ever needed).


## Page Markdown

Front matter, then body.


### Front Matter

- Written with `yaml.safe_dump(…, sort_keys=False, allow_unicode=True, width=float("inf"))` – default output, no custom formatting.
- `_notion` first (Notion metadata, can't clash with DB property names), then `title` – or, for DB rows, all properties (see Databases).
- `_notion` keys in this order: `id`, `url`, `created`, `updated`, `icon`, `cover`.
    - `template: true` comes last, only for database templates.
    - `icon`: emoji as-is; custom (uploaded) icon → downloaded to `files/`, path of the file; external URL → kept. Omitted when none.
        - Icon of Notion's own set: the API gives no image, only its name and color → `<name> (<color>)`.
    - `cover`: same rules. Omitted when none.
- Dates: ISO 8601 UTC with `Z`, as strings.


### Body

- After the front matter: `# <Title>`, blank line, `---`, blank line, then the content. Title = exact Notion title (no icon, no suffix); DB rows use the title property value; empty → `Untitled`.
    - The API's Markdown doesn't contain the page title.
- Heading levels kept as in Notion (Heading 1 → H1, no shifting); pages may contain several H1s.
- Formatting: LF line endings, exactly one trailing newline. 2 blank lines before headings, except: page title, first after a `---`, or consecutive headings.


### Conversions

Goal: plain Markdown wherever it doesn't lose information (primary objective: LLM readability).

- **Headings:** `#`…`####`.
    - The API already writes plain headings like this. Only colored ones are tags: `<h2 color="orange">`.
- **Toggle headings** → regular headings (toggle state dropped).
- **Toggle lists** → regular bullet list items: summary = item text, children = nested content (indented under the item). They're often mixed with bullet items in Pascal's notes, so the result must be a single coherent list.
    - How the API writes them: see `notion.md` – Markdown Syntax.
    - Tags between the items of a list have blank lines around them. They're removed, so that the list stays together.
- **Colored list items** (`<ul>`, `<ol>`, `<todo>`) → regular list items.
- **Quotes** with a color or several blocks (`<quote>`) → `>`.
- **Paragraphs** (`<p>`) → regular paragraphs.
    - An empty one (`<p />`) is only space: removed.
    - One with nested blocks stays a tag, because Markdown has no equivalent.
- **Text formats:** `<b>` → `**`, `<i>` → `_`, `<s>` → `~~`, `<code>` → backticks.
    - The tag stays where the Markdown characters would have no effect, e.g. for an italic part of a word.
    - `<u>` and `<br />` stay, because Markdown has no equivalent that works everywhere.
- **Media:**
    - `<image>` → `![caption](<…>)`. With a colored caption, the tag stays.
    - `<pdf>`, `<file>`, `<audio>`, `<video>` → link with the caption, or the filename.
    - `<bookmark>`, `<link-preview>` → link with the caption, or the URL.
    - `<embed>` stays.
- **Colors** must never be lost. When a converted block carries a color, keep it as inline `<span color="…">…</span>` around its text (e.g. `## <span color="red">Title</span>`, `- <span color="blue_bg">Item</span>`). Inline colors already in `<span>` stay as-is.
- **Everything else** (callouts, columns, styled tables, equations, synced blocks…) stays as Notion-flavored Markdown. What's inside these tags is converted.
- **Code** never changes. Placeholders replace it during the conversion.
- **Approach:** line-based transformer – tracks indentation and open tags, converts only the constructs above and copies every other line unchanged. No full parse + re-serialization: no parser exists for Notion-flavored Markdown, and re-serializing would reformat everything.
- **Notion-hosted media/files** → see Files.
- **Meeting notes:** exported as returned, without transcripts (Pascal doesn't use them); `include_transcript` stays `false`, the placeholder is kept as-is.
- **Unknown blocks / truncation** (see `notion.md` – Markdown Endpoint) – resolve every `<unknown …/>` placeholder found in the Markdown, which is the source of truth (`unknown_block_ids` is capped at 100):
    1. By `alt` (block type):
        - `bookmark`, `external_object_instance` (link preview) → Retrieve a block (`GET /v1/blocks/{id}`) → plain Markdown link on its own line: `[caption or URL](<URL>)`.
        - `embed` → Retrieve a block → `<embed source="URL">caption</embed>` (Notion-flavored Markdown).
        - `breadcrumb` → removed (no content).
        - `link_to_page` → Retrieve a block → `<mention url="…" />` to the page.
        - Anything else (truncated content) → markdown endpoint with the block ID → splice the returned Markdown in place of the placeholder, keeping the placeholder's indentation for nested content.
    2. Repeat on spliced content (it can contain placeholders itself), with a visited set and a max depth.
    3. 404 `object_not_found` (block not shared with the integration), bare `<unknown>`, `template`, or any other failure → keep the placeholder unchanged (self-explanatory for an LLM) and log a warning once per type.
    - **To verify:**
        - whether the spliced Markdown includes the block itself or only its children
        - indentation of nested results
        - whether non-shared child **pages** appear as `<unknown>` or `<page>`
        - `alt` values other than `breadcrumb` and `external_object_instance`


## Files

Path: `files/`

Kept deliberately simple: Pascal almost never uploads files to Notion (files live in Google/Proton Drive and are being moved out of Notion). Options for heavier users: see Open Source.

- Flat folder at repo root. Name: `<name>.{<id>}.<ext>`
    - `<name>` and `<ext>`: original filename (URL-decoded basename of the URL path), sanitized per Naming.
    - `<id>`: the file's identity (see below), without dashes.
    - So two files never have the same name, and the tool knows which files it already has without the state file.
    - If the sanitized name changes (e.g. after a change in the settings), the file with the same ID is renamed.
- Any `source`/URL on Notion's file hosts (S3 `prod-files-secure…`, `file.notion.so`, etc.) → download, replace by local link (per Links), **no query string/signature**. External URLs untouched.
    - Hosts seen in a real workspace: `prod-files-secure.s3.us-west-2.amazonaws.com`, `s3-us-west-2.amazonaws.com`.
- Uploaded icons of callouts: the Markdown has no usable link (see `notion.md` – Common Facts). Only for the pages that have one, read their blocks to find it.
- Download while reading, right after the item's content. Signed URLs expire after ≈ 1 h, and reading everything can last longer.
- **Identity** = the stable part of the Notion file URL (the file UUID in the path), never the signed query string. Same identity → don't re-download.
    - It's the same in every run, and wherever the same upload is used.
    - It changes when the file is replaced, even by a file with the same name.
- Delete files no longer referenced by any exported item. Files have no page of their own in Notion, so there's nothing to confirm: the pages that used them are already up to date. Not when something couldn't be read, or with `PAGE`.
- File that isn't in `files/` (too large, download failed) → link to the Notion page that contains it. The URL of the file itself expires after ≈ 1 h.
    - The label is the caption, or else the filename. If the file is too large, its size follows: `[video.mp4 (456 MB)](<page URL>)`.
    - An image becomes a normal link.
    - In a “Files” property, there's only the page URL. For a row, it's the URL of the row.
- Skip (with warning) files > `settings.files.max_size_mb` – checked with `Content-Length` before downloading (GitHub rejects files > 100 MiB, which would block every following push).


## Custom Emojis

Path: `data/_emojis.tsv`

In a text, Notion only gives the name of a custom emoji (`:name:`). This file links each name to its image.

- It isn't a database of Notion. The `_` shows it, and the name is reserved (see Naming – Collisions).
- One row per custom emoji of the workspace, sorted by name. Columns: `name`, `file` (path of the image), `id`.
- Same format as the databases' TSV files (see TSV).
- The images are in `files/`, like all other files.
- Source: List custom emojis, on every run of everything.
- The file always exists. Without custom emojis, it only contains the column names.
- The texts themselves aren't changed.


## Databases

### Rows

Filename: `<Row Title>.md`

Same as pages (front matter, title heading, body), but after `_notion` come **all properties**, under their real names (the title property replaces `title`), in column order (see TSV).

Property mapping (YAML; empty values → `null` / `[]`, keep keys present for stable diffs):

| Type                               | YAML value                                                                                |
| ---------------------------------- | ----------------------------------------------------------------------------------------- |
| title, rich_text                   | plain text (no Markdown formatting)                                                       |
| number                             | number                                                                                    |
| select, status                     | option name                                                                               |
| multi_select                       | list of names                                                                             |
| date                               | `start` (date or datetime, in its own time zone); range → `{start, end}`                  |
| checkbox                           | bool                                                                                      |
| url, email, phone_number           | string                                                                                    |
| people, created_by, last_edited_by | list of names (fallback to user ID if name unavailable)                                   |
| relation                           | list of relative paths if exported, else Notion URLs (fetch all pages if > 25 references) |
| files                              | list of paths (Notion-hosted) or URLs (external)                                          |
| formula                            | computed value (string/number/bool/date)                                                  |
| rollup                             | computed value(s) (number, date, or list)                                                 |
| unique_id                          | `PREFIX-123`                                                                              |
| created_time, last_edited_time     | ISO datetime                                                                              |
| place                              | `{name, address, lat, lon}`, as Notion provides them (TSV: `name, address (lat, lon)`)    |
| verification                       | state, and the name of the user who verified                                              |
| button                             | left out, because the API gives no value – only in the schema of `<DB Name>.yaml`         |
| others                             | JSON of the API's value – log once per type                                               |


### TSV

Filename: `<DB Name>.tsv`

- **Columns:**
    1. `_icon` – only if at least one row has an icon. The API doesn't say whether a view shows the icons.
    2. All properties, in the first view's column order (`configuration.properties`), hidden ones included (after the visible ones); fallback: title first, then the order returned by the API.
    3. `_file` (relative path to the row's `.md`).
    4. Notion metadata: `_id`, `_created`, `_updated`.
    - Tool columns start with `_`, like `_notion` in front matter, so they can't clash with property names.
- **Rows:** all rows (view filters are **not** applied), from Query a data source with the first view's `sorts` (Notion does the sorting – no reimplementation of its sort rules) and `filter_properties` = all properties (100 rows per call). First view without sorts → by the title column, then `created_time`, then ID. More than 25 references → Retrieve a page property (see `notion.md` – Endpoints).
    - The API returns the views in the order of the tabs. So the first view is the first tab.
- Values: same mapping as YAML, flattened to text – dates ISO, date range `<start>, <end>`, booleans `true`/`false`, empty = empty cell.
- Lists (every list-type property, even with a single item): compact JSON array, e.g. `["Roof", "Urgent"]` (`json.dumps(..., ensure_ascii=False)`). Unambiguous and self-explanatory; JSON already escapes quotes, tabs and newlines, so list cells skip the TSV escaping below.
- Escaping: `\` → `\\`, tab → `\t`, newline → `\n`, CR removed. No quoting.
- UTF-8, LF, trailing newline.


### YAML

Filename: `<DB Name>.yaml`

What the TSV can't hold about the database. Same format as front matter, with these keys:

1. `_notion`: `id`, `data_source_id`, `url`, `created`, `updated`, `icon`, `cover`
2. `title`
3. `description`
4. `schema`: the properties, in the TSV's column order. For each one:
    - `name` and `type`
    - `options`, for select, multi-select and status
    - `formula`: its expression
    - `relation`: path of the target database, or its Notion URL if it isn't exported
    - `rollup`: relation, property and function

The schema comes from the data source, without extra API calls. The database views could be added later.


### Views

Not exported. The first view only sets the TSV's column order and row sort (see TSV).


## State File

Path: `.notion-mirror/state.json`

Committed. Pretty-printed (indent 2, sorted keys) for readable diffs. Shape:

```json
{
  "versions": {
    "tool": "1.2.5",
    "state": 3
  },
  "items": {
    "<id>": {
      "type": "page | row | template | database",
      "database_id": "<id>",
      "path": "data/Projects/Van Build.md",
      "parent": "<id>",
      "title": "Van Build",
      "last_edited_time": "2026-12-07T18:40:00Z"
    }
  }
}
```

- `database_id`: databases only (the key is the data source ID).
- Purpose:
    - find what moved, was renamed or was deleted
    - keep collision suffixes stable
    - link to items outside the scope of a `PAGE` run
- It contains nothing that changes on every run (e.g. the date of the run). So a run without changes makes no commit.
- If the state file is missing → export everything; refuse to run (exit `1`) if `data/` isn't empty (`.gitkeep` doesn't count), with an explanatory message: `state.json` is missing but `data/` isn't empty – the state file was deleted, or this isn't a new export; restore `state.json` (e.g. from Git) or empty the folder.
    - `files/` doesn't count: an interrupted first run already leaves files there.
- `versions`: see Format Versions.


## Format Versions

A tool upgrade usually needs no special handling: the next run renders everything again. Two formats need a version, because the tool reads back what an older release wrote. Each one is an integer in the code.

| Version | Stored in            | Bump when                                     | Effect when the stored value is lower           |
| ------- | -------------------- | --------------------------------------------- | ----------------------------------------------- |
| `state` | `state.json`         | the structure of the state file changes       | migration functions run in sequence (see below) |
| `fetch` | each file in `raw/`  | what's read or stored in `raw/` changes       | the entry counts as missing                     |

- **State migrations:** (from version 2 on) one small function per step in `migrations.py`, named `<format type>_<target revision>()`, e.g. `state_3(state: dict) -> dict` (from 2 to 3), registered in order.
    - On load, the tool applies every step from the stored version to the current one. So upgrades can skip releases.
    - Each migration is a pure dict transformation, tested with a sample state file of the previous version.
    - Why not start from an empty state instead: the state holds the current paths and suffixes. Without them, the tool can't tell which files to delete.
- **State newer than the tool** → refuse to run, error message: upgrade the tool. Only happens after a downgrade, as `uv.lock` gives the same version everywhere.
- `versions.tool` is informational (also in commit messages).
- **Safeguard against a forgotten bump:** code whose change requires a bump carries a `⚠️ VERSION:` comment naming the version (see `CLAUDE.md`).


## Settings

Path: `.notion-mirror/settings.yaml`

Referenced in this spec as `settings.<key path>`, e.g. `settings.naming.max_length`.

Two files, loaded in this order:

1. `default-settings.yaml` in the tool package – every key with its default value and a short explanation; single source of truth for defaults and for the list of valid keys. This document only describes what the settings do.
2. `settings.yaml` in the data repo (optional, committed) – only the keys to override.

- Merge: mappings merged key by key; scalars and lists replace the default.
    - An empty key (`null`) is an empty list for the settings that are lists.
- A key in `settings.yaml` that doesn't exist in the defaults → error (catches typos).
- A changed setting applies everywhere at the next run. Newly excluded items are deleted (mass-delete guard applies).
- `settings.exclude` contains IDs. A URL also works: the tool extracts its ID, like for `PAGE`.
- **Not settings:** collision suffix, runner (see Execution), schedule (GitHub only reads it from the workflow file – single source of truth), token (secret: `.env`/env).


## HTTP Client

- `httpx.Client` with base URL `https://api.notion.com/v1`, headers `Authorization: Bearer $NOTION_TOKEN`, `Notion-Version: 2026-12-01`, sensible timeouts.
- Client-side throttle: `settings.api.requests_per_second`, for all calls together.
- Retries: see `notion.md` – Limits and Errors; max ≈ 6 attempts; log each retry at verbose level.
    - No network (e.g. a Mac that just woke up): try again for up to 5 min, then stop with exit `1`.
- Generic pagination helper (`start_cursor` / `has_more` / `next_cursor`).
- Count API calls for the summary.
- Up to 4 requests in parallel, with one shared throttle for all of them.
    - Measured on a real workspace (Dec 2026): 143 pages per minute one by one, 174 with 2 in parallel, 175 with 4 or 8. Notion refused none.
    - 4 instead of 2 leaves a margin for slow responses.


## GitHub Actions

### Composite Action

Path: `<tool repo>/action.yaml`

What a run needs around the tool on GitHub. The tool itself comes from the data repo's `uv.lock` – so the action stays the same for most releases.

Data repos use it with the tag `github-action`. When the action changes, we move this tag. So data repos don't have to change their workflow. For the same reason, a change must stay compatible with the existing workflows.

- Inputs:
    - `token` (required)
    - `options`: the workflow's inputs as JSON (see Workflow)
- Outputs: `status` (`complete | errors`), and the counts `added`, `updated`, `moved`, `deleted`.
    - After a fatal error, there is only `status`.
- Steps:
    1. `astral-sh/setup-uv`.
    2. Set the Git identity to `github-actions[bot]`.
    3. Restore the raw cache (`actions/cache`).
    4. Run `uv run --locked notion-mirror` with the options (pulls, commits and pushes itself – see Git Integration). Any exit code other than `0` fails the job.
    5. Save the raw cache, also after a run with errors: `--auto` needs the time of the last full update. Not after a cancelled run.
- Action versions (`setup-uv`, `cache`, `checkout`): latest major at implementation time.


### Workflow

Path: `<data repo>/.github/workflows/notion-mirror.yaml`

- Created by `init` (template in the tool package).
- Triggers:
    - `schedule`: once per night (e.g. `17 3 * * *` UTC), with `--auto`.
    - `workflow_dispatch`: a form with one field per option – also used by Forwarding.
- **Form fields = CLI options:** each field has the name of its option. So one generic function translates in both directions, without code per option.
    - `command`: choice, `update` (default) or `wipe`. `wipe` has no options: it fails if one is filled in.
        - Forwarding sends it only for `wipe`, because older workflows don't have this field.
    - `pages`: text, IDs or URLs separated by spaces
    - `auto`, `dry-run`, `render-only`, `force-delete`, `verbose`: checkboxes
    - A test compares the fields with the CLI options, so that they can't diverge.
- `permissions: contents: write`; `concurrency: { group: notion-mirror, queue: max }`.
    - No `timeout-minutes`: [GitHub's limit](https://docs.github.com/en/actions/reference/limits) of 6 h applies. That's ≈ 60,000 API calls.
    - `queue: max`: runs wait for each other. By default, GitHub cancels a waiting run when a newer one arrives.
- Steps: `actions/checkout` → `uses: ppo/notion-mirror@github-action` with `token: ${{ secrets.NOTION_TOKEN }}` and `options: ${{ toJSON(inputs) }}`. For a scheduled run, the tool uses `--auto` by itself.
    - It recognizes this run by `GITHUB_EVENT_NAME`, not by the missing form values. So a run started by hand can never be skipped by mistake.
- **Failure notification:** built into GitHub, no code. A run with errors fails the job → GitHub notifies by email/web (setting: notify only for failed workflows). Notifications of scheduled workflows go to the user who created the workflow or last changed its `schedule`. Re-run manually via `workflow_dispatch`. Ref: https://docs.github.com/en/actions/concepts/workflows-and-actions/notifications-for-workflow-runs


## Testing

See `testing.md`.


## Known Limitations

- Not exported: comments, page history, page permissions, database views, linked database views, meeting note transcripts, blocks not shared with the integration (placeholder kept), and any block content neither the markdown endpoint nor the block fallback returns.
- A change in Notion **during** a run can be missed. The next run gets it.
- After a `PAGE` run, what's outside the scope stays as it was until the next run of everything:
    - links to a page that was renamed or moved
    - the line of a row in the TSV of its database
- Toggle state (open/closed, toggle headings) is not preserved.
- The alignment of images is not preserved: the API doesn't return it.


## Rejected Alternatives

Decided during the design discussion (08-19 Dec 2026) – don't re-propose without new facts.

- **Existing tools and services** (cookie/`token_v2` exporters, SaaS Git backups, API-based exporters): see `existing-solutions.md`.
- **HTML export:** noisy diffs; unnecessary since Notion-flavored Markdown keeps colors.
- **Collision suffixes:** `.2` (ambiguous with dotted titles), `[n]` (glob chars, breaks Obsidian links), `(n)` (common in titles), `__n` (looks like an ID), ` {n}` (less clear) → `.{n}`.
- **Slug/URL-safe file names:** ruin French titles.
- **Top-level `databases/` folder** or `<DB Name>/__<DB Name>.tsv`: loses tree context, name clashes.
- **A folder `notion/`** for the whole mirror: the long-term goal is to leave Notion.
- **File paths:** relative ones like `../../../files/…` (long, and they change when the page moves); `@/files/…` (a convention of JavaScript projects, which no Markdown tool knows).
- **Toggles:** custom `#>`/`#<` syntax (not a CommonMark heading; open/closed state not in the API); `<details>` for toggle lists (doesn't mix with bullet lists).
- **Two runners for the same data repo** (e.g. GitHub + Mac): two raw caches, conflicts to handle → one runner per repo.
- **Reading only the changes** (Search + edit dates): faster, but not exact.
    - Search returned only a third of the items of a real workspace (Dec 2026).
    - Some changes don't update the edit date.
- **Continuing an interrupted run:** exact only if everything read before the interruption is read again. That takes as long as a new run.
- **Views file** (`<DB Name>.views.yaml`, raw view responses): unreadable (property IDs only).


## Open Points

- Results of every “To verify” item – report to Pascal before implementing what depends on them.
- How Claude will consume the export: Claude Project synced from the GitHub data repo vs Claude Code on a local clone – may influence output details (e.g. an index file).
- Updates during the day with webhooks: see below.


### Updates During the Day

**Later**, if a mirror of up to one day old is a problem. Until then, `notion-mirror PAGE` updates a page by hand. The complete design: `_lab-book/updates-during-the-day.md`.

Notion's webhooks say which pages changed, so GitHub only reads those. The daily full update stays the reference, because Notion doesn't guarantee that every event arrives.

1. Notion sends each event to a small function on Vercel.
2. The function checks the signature and collects the page IDs, with [Vercel Workflows](https://vercel.com/docs/workflows). It waits 15 min after the first change.
3. It starts the GitHub workflow once, with all these IDs and `--auto`.

- The function never sees any content. It has two secrets: Notion's webhook token, and a GitHub token limited to the Actions of the data repo.
- Each data repo has its own function. The code is in Python.
- **One gateway:** `notion-mirror` itself installs and updates the function on Vercel.
    - What isn't secret is in `settings.yaml`, the secrets are in `.env`.
- `--auto` then accepts `PAGE`: if no full update is due, it updates only these pages, without what's below them.
- **To decide:** the commands and settings for Vercel, and what happens with a renamed or moved page.


## Open Source – To Decide

Not validated – options to discuss before publishing the tool. Pascal's own setup doesn't depend on any of this.


### Files for Heavy Uploaders

Flat `files/` works for Pascal (almost no uploads). Users who paste screenshots and attach PDFs get many `image.{<id>}.png`: meaningless names and one huge folder.

| Option                  | Example                                   | Pros                                    | Cons                                                    |
| ----------------------- | ----------------------------------------- | --------------------------------------- | ------------------------------------------------------- |
| A. Flat (current)       | `files/image.{<id>}.png`                  | Simplest                                | Meaningless names, one big folder                       |
| B. Mirror the page tree | `files/Projects/Van Build/image.png`      | Context from the path, small collisions | Files move when pages move; shared files need one place |
| C. Next to the page     | `data/Projects/Van Build/image.png`       | Closest to the content                  | Mixes files with sub-pages in `Name/` folders           |
| D. Content-addressed    | `files/3f9a…c2.png`                       | Stable, natural de-duplication          | Unreadable names                                        |

- Recommendation: `settings.files.layout: flat | tree` (A default, B for heavy uploaders); a file used by several pages lives under the first page by `created_time`.
- Size: `settings.files.max_size_mb` exists; add `settings.files.download: false` (keep a placeholder with the Notion page URL instead of the expiring signed URL). Document Git LFS as an option for big binaries – binaries stay in Git history forever.


### Other Points

- **License:** MIT (simple, permissive).
- **Distribution:** PyPI (decided). Published from GitHub Actions with trusted publishing: no token to manage. The name `notion-mirror` was free on 23 Dec 2026.
- **Docs:** README with setup for a new user (integration, `init`, workflow).
