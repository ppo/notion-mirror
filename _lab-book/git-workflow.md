# Git Workflow – Proposal

How the tool should use Git in the data repo (`~/doc/Notion`). Follows the **Git Review** in `spec-review.md` (use cases 1-7, problem cases A-K) and answers your questions there. **Status:** applied to `specs.md` (Git Integration, Setup, Testing) with your changes – temp folder for the new-mirror test, `.sandbox/` for development, GitHub run check instead of a lock. **Then partly replaced** by “one place runs each data repo” (see `spec-review-2.md`): no more “remote wins” or GitHub run check.

Today’s spec, in one line: the tool pulls before the run, then commits and pushes its files (`pages/`, `files/`, `.state.json` – the “tool files” below).


## Key Facts

- **Only the tool writes the tool files.** You never edit them.
- **Tool files can always be rebuilt from Notion** – and since the two-phase change, mostly from the local cache, without calling Notion again. → Losing a tool commit costs seconds, not data.
- **GitHub runs never overlap each other** (`concurrency` in the workflow). They run at night (≈ 04:17 Brussels).


## Your Questions

### Test and Development Runs: in a Branch? (Use Cases 6 and 7)

| Option                                                          | How                                                                                                                                                | Downside                                                                                                                       |
| --------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| **A. Scratch data repo** (recommended)                          | `git init ~/doc/Notion-test` – local, **no remote**. The spec already says: no remote → no pull, no push. Run the tool there, look at the commits, delete the folder when done. | Starts empty: a test run fetches its pages once (fine for a test page tree).                                                  |
| B. Branch in the real repo                                      | A branch without upstream doesn’t push either.                                                                                                     | Test commits live in the real repo; `.state.json` differs per branch; forget to switch back and the next run commits on the test branch. |
| C. `--no-git` in the real repo                                  | Look at `git diff`.                                                                                                                                | Manual cleanup (`git restore` + `git clean`).                                                                                  |

**Recommendation: A, for both tests and development.**

- The real repo is only ever written by released versions → nothing to “revert to virgin state” before the first real export.
- Problem F disappears: a development build can’t push a bumped format version to the real repo.
- Spec changes: Setup step 6, Testing (manual end-to-end) and the `CLAUDE.md` dev command point to the scratch repo.

**Your test pages in Notion:** keep them under one top-level page (e.g. “Notion Export – Test”), shared with the integration.

- Real repo: add that page to `settings.exclude` → never exported there.
- Scratch repo: `notion-mirror <test page>` exports only it.
- It’s also where the test fixtures come from (spec: Testing). Tell me what yours contains (an outline is enough) and I’ll check it against the spec’s fixture list.


### A “Running” Lock to Prevent Overlapping Runs? (Problem C)

- **Lock shared via Git:** needs a commit + push to set it and another to clear it (2 noise commits per run), and a crashed run leaves it stuck. Stashes are local only – GitHub can’t see them.
- **Branch per run, rebased on success:** the conflict doesn’t go away, it just moves to the rebase.
- **How often would it happen?** Only if you run the tool locally exactly while the nightly GitHub run is running. Very rare.

**Recommendation: no lock.** The “remote wins” rule below handles it: the losing run’s commit is dropped and its work redone from the cache.


### Pull When the Laptop Wakes Up (Side Note)

Not part of the tool – it pulls before each run anyway. Useful so the local clone is fresh for **reading** (Claude Code, VS Code).

- On macOS, cron’s equivalent is a LaunchAgent ([launchd](https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/CreatingLaunchdJobs.html)): e.g. `git -C ~/doc/Notion pull --ff-only` every 30 min.
- No need to detect the connection: offline, the pull just fails quietly and the next attempt catches up.
- Lives outside `~/dev/notion-mirror` → for later, with your go.


## Proposed Handling

**One rule covers most cases: for the tool files, the remote always wins.** Your own files and commits are never touched.

**Start of a run:**

1. Refuse if the repo is in an unusual state (E).
2. Fetch the remote.
3. Tool files ← remote version: leftovers of an interrupted or `--no-git` run are discarded (A), and the tool’s own unpushed commits are dropped (B). Redone from the cache.
4. Update the branch to the remote (your own unpushed commits are kept and replayed on top).

**End of a run:**

1. Commit the tool files only (pathspec – already in the spec), push.
2. Push rejected (remote moved) → fetch, replay the commit, push again.
3. Still a conflict on tool files (C) → drop this run’s commit, exit `1`: “the remote changed during the run – run again” (fast, from the cache).

**Per case:**

| Case                                   | Handling                                                                                                                                 |
| -------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| A. Leftover output                     | Discarded at start (rule above).                                                                                                         |
| B. Unpushed tool commit                | Dropped at start. If your own unpushed commits sit **on top** of it → refuse (rare, you sort it out).                                     |
| C. Overlapping runs                    | Remote wins (end of run, step 3).                                                                                                        |
| D. Your own pending edits              | Left alone (autostash during the pull); never committed by the tool. If they conflict with the remote → refuse (your files, your call). |
| E. Unusual repo state                  | Refuse with a clear message: merge/rebase/cherry-pick in progress, detached HEAD. Another branch is fine (pushes to its upstream, if any). |
| F. Development run pushed              | Solved by the scratch repo. Optional safety net: an unreleased version never pushes – I’d skip it (KISS) unless you want it.             |
| G. No remote / offline                 | No remote → commit only (already in the spec). Remote unreachable → refuse (Notion is probably unreachable too).                         |
| H. GitHub run killed before committing | Accepted: the time budget stays below the job timeout; the next run redoes it.                                                           |
| I. Push refused (access)               | Fail with Git’s own message – nothing to handle.                                                                                         |
| J. File > 100 MiB                      | Already prevented by `settings.files.max_size_mb`.                                                                                       |
| K. Manual edit in tool files           | Overwritten at the next change of that page – documented, accepted.                                                                     |


## What Changes in the Spec (Once You Agree)

- Git Integration: replace “pull with autostash, replay leftovers and unpushed commits” with the remote-wins rule above.
- Setup step 6, Testing (manual end-to-end), `CLAUDE.md` dev command: use a scratch data repo.
- Settings/Setup: mention excluding the Notion test page in the real repo.
- Problem cases B and C no longer leave the local repo stuck (review finding 4).
