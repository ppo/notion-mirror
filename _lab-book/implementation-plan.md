# Implementation Plan

Order of work for the tool described in `docs/specs.md`. Each stage ends with something that you can run and review.

| Stage | What you get                                              | Modules                                                            |
| ----- | --------------------------------------------------------- | ------------------------------------------------------------------ |
| 1     | All your Notion content in `.raw/`                        | `cli.py`, `export.py`, `notion/`, `repo/cache.py`, `repo/files.py` |
| 2     | Readable Markdown, TSV and YAML in `pages/`               | `render/`, settings                                                |
| 3     | Repeated runs: moves, deletions, unfinished runs, commits | `repo/state.py`, `repo/git.py`                                     |
| 4     | Automatic nightly run on GitHub                           | `runners/github.py`, `action.yaml`, `templates/`, `repo/init.py`   |
| 5     | The rest of the CLI                                       | `status`, `cron`, `wipe`, `runners/local.py`                       |
| 6     | Updates during the day (webhooks)                         | function on Vercel                                                 |


## Why This Order

- **Reading comes first**, because it has the most unknowns. Stage 1 saves real responses, which answer most “To verify” items.
- **Rendering is then fast to improve:** `--render-only` renders everything again without calling Notion.
- **The first four stages are the goal:** an exact mirror, every night. Stages 5 and 6 can wait.


## In Each Stage

1. Check the “To verify” items of the stage with real responses. Report surprises before writing the code that depends on them.
2. Write the code and its tests.
3. You run it in `.sandbox/`, on the Kitchen Sink first, then on everything.
4. You review the diff and commit.


## Details

- **Setup of the project** (stage 1): `pyproject.toml`, Ruff, pytest, `ci.yaml`.
- **Kitchen Sink** (stage 1): compare the existing pages with the list in `docs/testing.md`, and add what’s missing.
- **First real data repo:** at stage 4. Before that, everything stays in `.sandbox/`.
- **`state.py` in stage 2:** not needed yet. Each render starts from an empty `pages/`.


## Your Call

➡️ OK with this order? Then I start with stage 1.
