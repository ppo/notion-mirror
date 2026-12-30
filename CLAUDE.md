# CLAUDE.md

Tool that exports Notion content to Markdown/TSV in a Git repo, via the official Notion API. Meant to be open sourced. Full specs: `docs/specs.md` – read it before working on anything; it wins over assumptions. Notion's concepts and API: `docs/notion.md`. Testing: `docs/testing.md`. Default settings: `src/notion_mirror/default-settings.yaml`.


## Working With Pascal

- Pascal is an experienced web developer: no need to explain basics.
- Pascal makes the technical decisions. Anything not specified (extra dependency, structural change, deviation from the spec) → propose with a short rationale and **wait for validation**.
- Start with a short implementation plan (modules, order of work), get it validated, then build in stages.
- **Verify API behavior against real responses before building on assumptions.** Check every “To verify” item in the specs early with a small test page tree and report findings before implementing what depends on them.
- Everything in the specs is validated, except items marked **To verify**, **To be defined** or **To decide** – don't implement **To decide** items.
- **Explain drawbacks/trade-offs before applying a change**, not after.
- DRY and KISS in specs and code: one source of truth per rule, reference instead of repeating; no options/flags without a real need.
- Pascal reviews files with inline comments prefixed `🤠`; answer in chat, or inline with `🧞‍♂️` when more practical.
- Small agreed spec changes: edit `docs/specs.md` in place – Pascal keeps it staged in Git and reviews the diff.


## Conventions

- Python: PEP 8, type hints, `"` for strings, small focused modules, no clever magic. Lint/format with Ruff.
- Every function, class and method has a short docstring, tests included.
- Code, comments and docs in American English.
- For docs, make them easy to read:
    - Use sub-lists instead of compacting several points into one line with `;`, `–` or `()`
    - Use numbered lists for sequences. `→` is OK only for a from-to pair, or up to 3 very short items
    - Align Markdown table columns
    - Follow the ASD-STE100 writing rules (short sentences, active voice, one instruction per sentence, one term per concept), without strict dictionary compliance
- Tests: `pytest` + `respx` (HTTP mocking), fixtures from real API responses.
- **Format versions** (see specs “Format Versions”): any change to the state file's structure or to what's stored in `.notion-mirror/raw/` must bump the matching version (`state`, `fetch`). Code that triggers a bump when changed carries a `⚠️ VERSION: <name>` comment – keep these comments accurate.


## Repo Scope

- This repo holds the tool only. Exported notes live in a separate **private** data repo.
- Never commit exported content, real (unsanitized) API responses or anything personal here – the repo will be public. Fixtures must be sanitized.
- Never commit secrets (`.env`, tokens).


## Commands

- Install deps: `uv sync`
- Lint/format: `uv run ruff check .` / `uv run ruff format .`
- Tests: `uv run pytest`
- Accept a new rendering, then review the diff: `uv run pytest --update-golden`
- Test repeated runs on the real Notion: `uv run --env-file .env kitchen-sink/check.py` (see `docs/testing.md`)
- Run against real data, from `.sandbox/` (git-ignored development data repo – never the real one): `uv run --project .. notion-mirror [PAGE ...]`
