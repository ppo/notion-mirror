# Spec Review 2 – Fresh Eye

Second independent review of `docs/specs.md`. Settled and rejected points from `spec-review-1.md`, `git-workflow.md` and the spec aren’t re-proposed – except where I found a new fact (1).

**How I checked:** Notion’s public docs re-read; Git, YAML and name-cleaning behavior tested on small examples. Nothing tested against the real Notion API (no token yet).

**Status:** closed. All comments are answered and applied. Next step: `implementation-plan.md`.

**Severity:**

- **Blocker** = wrong output if built as written
- **Major** = real bug or contradiction
- **Minor** = gap or cleanup.

**Overall:** the design holds. Most findings are places where two good rules don’t fit together. The most important ones are 1-3.

| #   | Finding                                                      | Severity | Your call                    |
| --- | ------------------------------------------------------------ | -------- | ---------------------------- |
| 1   | Notion says Search is not a complete list                    | Major    | Complete it from the content |
| 2   | `--render-only` on the Mac can push old content              | Blocker  | One extra check              |
| 3   | A row edited during a run can stay outdated                  | Major    | Change what `fetched_at` is  |
| 4   | A full run, read literally, fetches nothing                  | Major    | Clarify                      |
| 5   | A database can be “confirmed deleted” by mistake             | Major    | Use the right API call       |
| 6   | Links to databases can’t be resolved                         | Major    | Store one more ID            |
| 7   | Links inside row properties and TSV files go stale           | Major    | Include them in `links_to`   |
| 8   | When is a database up to date? Not fully defined             | Major    | One rule                     |
| 9   | Moving files: swaps and case-only renames break              | Major    | Drop the move step           |
| 10  | When are images and files downloaded? Links expire after 1 h | Major    | During fetch                 |
| 11  | The Git commit fails when there’s no `files/` folder         | Major    | Small fix                    |
| 12  | `@v1` isn’t a pinned version                                 | Major    | Choose A or B                |
| 13  | Default settings example is invalid                          | Major    | Fix                          |
| 14  | Name cleaning leaves spaces at the edges                     | Minor    | Fix                          |
| 15  | `{1}` protection disappears when you customize replacements  | Minor    | Remove the rule              |
| 16  | Where does `notion-mirror <sub-page>` write?                 | Minor    | Same place as a full run     |
| 17  | Archived rows                                                | Minor    | To verify, then decide       |
| 18  | `--dry-run` compares with an outdated clone                  | Minor    | Warn                         |
| 19  | `status` can’t know the last run                             | Minor    | Reword                       |


## One Place Runs Each Data Repo – Proposal

From our chat (Pascal’s idea). It comes first because it simplifies the Git part and removes some findings.

**Rule:** each data repo is run from **one** place – GitHub, or one machine (Mac, VPS). A Git remote is only storage: it says nothing about where the tool runs.

| Data repo                      | Runs on     | Remote   | `notion-mirror` typed on your Mac        |
| ------------------------------ | ----------- | -------- | ---------------------------------------- |
| Yours (`~/doc/Notion`)         | GitHub      | yes      | starts the GitHub workflow, shows its link |
| Standalone install (Mac, VPS)  | the machine | optional | runs here, commits, pushes if there’s a remote |
| Test (`.sandbox/`, temp folder) | the machine | no       | runs here, commits                       |

- **Test or production:** the tool doesn’t need to know. A test is just another data repo.
- **How the tool knows where to run:** the data repo contains `.github/workflows/notion-mirror.yaml` → GitHub. Otherwise → here. No setting to keep in sync with the workflow file. Trade-off: it’s implicit, so the tool must say it clearly (“This repo runs on GitHub – starting the workflow…”).
    - 🤠 How does GitHub work? If a repo contains `.github/`, everything in it is automatically processed? If so, the workflow YAML file must be provided as an "example" or "template" (I guess in another folder, not just renamed). We could have a root folder also for the settings file.
    - 🧞‍♂️ Only `.github/` at the **root** of a repo is processed. In a subfolder, it’s inert – so the tool repo can hold the template as is. All data repo files (workflow, settings, `.gitignore`, `pyproject.toml`) are together in `src/notion_mirror/templates/`: inside the package, because your `install` command (11) needs them once the tool is installed.
- **What disappears from Git Integration:** “remote wins”, dropping unpushed commits, and the refusal while a GitHub run is in progress. Leftovers of an interrupted run are simply continued.
- **What stays:** pull before, push after, because you can still push `settings.yaml` from elsewhere.
    - 🤠 OK, for local run only, right? If you change locally, you've to push before the next GH run.
    - 🧞‍♂️ Right, GitHub only sees what’s pushed – the tool warns when it forwards a command and something isn’t pushed. But GitHub needs the pull too: when a run waits behind another one (e.g. daily behind monthly full), it starts from the commit of when it was **triggered**, so without the first run’s commit. Same code in both places, nothing special to write.
- **Not protected:** two machines running the same data repo. The push conflicts → stop with a clear message.
    - 🤠 A clear message from Git, right?
    - 🧞‍♂️ Yes, Git’s own message. The tool only undoes the half-done rebase before stopping, so the repo stays usable.
- **To settle:** for a repo that runs on GitHub, `--render-only`, `--dry-run` and `wipe` become workflow inputs, or aren’t available.
    - 🤠 If running on GH, a local execution must be forwarded as-is to GH.
    - 🧞‍♂️ Applied, and it makes the workflow simpler: one text input `args` instead of one input per option. `notion-mirror --full <page>` on your Mac → the workflow receives `--full <page>`. Trade-off: in GitHub’s “Run workflow” form, you type `--full` instead of ticking a box. `status` and `cron` still run locally: they only read.
    - 🤠 Can't you translate the CLI args into something that can be a form element?
    - 🧞‍♂️ Yes, applied. The form has one field per option: checkboxes, a text field for the pages, a list for the command. Each field has the name of its CLI option, so one generic function translates both ways. **Trade-off:** the options are declared in two places. A test checks that they match.
- **Later:** GitLab and other CI services.

**Effect on the findings:** 2 and 18 disappear. In 12, the Mac/GitHub version conflict disappears, so option B (`@v1`) becomes acceptable. All the others stay.

➡️ Your call: OK, including the workflow file as the signal?

🤠 Yes – see remarks above.

🧞‍♂️ Applied (Execution, Git Integration).


## Main Findings

### 1. Notion Says Search Is Not a Complete List – Major

**Context:** each run starts by asking Notion’s Search for the list of all pages. Everything depends on that list: what’s new, changed, moved, deleted. The spec has a “To verify: whether Search is exhaustive and current enough”.

**New fact:** Notion’s docs answer it, and the answer is no. [Search optimizations and limitations](https://developers.notion.com/reference/search-optimizations-and-limitations) lists “exhaustively enumerating” all documents as something Search is **not** made for, and says indexing isn’t immediate. Only pages shared directly with the integration are guaranteed.

**Example:** you create `Wiring` under `Van Build`. Search doesn’t return it. `Van Build.md` shows a link to Notion instead of a local file, and `Wiring` is missing from the mirror with no warning.

**Proposal:** keep Search (cheap, and probably right most of the time) and fill its holes with what the tool already sees:

- **Known item missing from Search:** the spec already calls Retrieve a page before deleting. If the page still exists, use that response as its metadata and continue normally.
- **Unknown item:** when the content of a fetched page contains a `<page>` or `<database>` tag that Search didn’t return → retrieve it and add it to the run.
- **Rows:** a database query returns all its rows – any row that Search didn’t return is added.

**Trade-off:** almost no extra API calls (only when Search has a hole), but the list of items can grow during the fetch phase, so final paths are only known once fetching ends. That fits the two phases (render comes after), but moves and deletions must then come after fetch too (see 9).

**Remaining gap:** a missing page is only noticed when its parent is fetched. **To verify** on the Kitchen Sink: that adding a sub-page changes the parent’s `last_edited_time`. If not, the monthly full run catches it.

➡️ Your call: OK? It replaces the “full mode also walks the tree” idea of Enumeration step 4.

❓ Can we query the trash (search in trash) to see what has been deleted?

- 🧞‍♂️ Yes, Search has a trash filter (100 per call). But it has the same weakness: Notion says that these results also lag. And a page that’s no longer shared isn’t in the trash. So each deletion would need confirming anyway → no gain.
- 🤠 It feels so wrong. Isn't there a clean way to query the API to get the true state of my workspace?
- 🧞‍♂️ Yes: read the tree from the top. See New Points › D.

🤠 OK, it seems good. But the specs don't explain why we're using Search rather than retrieving shared pages and traversing them. I guess it's a trick to reduce API calls (cf. credits). And we've to do that because Notion's API doesn't provide an endpoint to list the last changes (added, modified, deleted).

- 🧞‍♂️ Exactly, now explained in the specs (Enumeration and Scope). It’s about time rather than credits: the API has no documented quota, only ≈ 3 requests/s. For 2,000 pages, traversing = at least 2,000 calls (≈ 13 min) every night; Search = 20 calls.  
The closest thing to “list the last changes” is webhooks, but they need a server that’s always on.
- 🤠 See New Points › D.
- 🧞‍♂️ Answered there.

🧞‍♂️ Applied.


### 2. `--render-only` on the Mac Can Push Old Content – Blocker

✅ _Disappears with “One Place Runs Each Data Repo” above._

**Context:** `.raw/` isn’t committed, so there are **two** of them: one on GitHub, one on your Mac. The nightly GitHub run updates only its own. Normally that’s harmless: before using a cached page, the tool compares it with Notion’s current edit date. But `--render-only` makes no API calls, so it can’t compare.

**Example:**

1. Last week, you run the tool on your Mac → `Van Build` is in the Mac’s `.raw/`.
2. Monday, you edit `Van Build` in Notion. GitHub exports it during the night.
3. Tuesday, you run `notion-mirror --render-only` on your Mac. It pulls Monday’s version, rewrites the page from last week’s cache, commits and pushes.

The mirror goes back one week. The next nightly run doesn’t repair it: the state says the page is up to date. It stays wrong until you edit the page again or the monthly full run.

**Proposal:** with `--render-only`, a cached page is used only if its `fetched_at` isn’t older than the one in `.state.json`. Otherwise it’s reported as missing, like the spec already does for missing entries.

**Trade-off:** none in correctness. In practice, `--render-only` on the Mac will report many pages if GitHub does most of the runs – that’s the honest answer.

➡️ Your call: OK?


### 3. A Row Edited During a Run Can Stay Outdated – Major

**Context:** for a database row, the properties come from the database query, and the text comes from a second call, sometimes much later (up to 100 min in a big run). `fetched_at` records the time of the **second** one. A row counts as changed when its edit date is after `fetched_at`.

**Example:**

- 14:00 – the tool gets the row `Fix the roof`: `Status: In progress`.
- 14:20 – you set it to `Done`.
- 14:50 – the tool gets the row’s text → `fetched_at` = 14:50.
- Next run: edited at 14:20, fetched at 14:50 → “unchanged”. The mirror keeps `In progress`.

Same for a page’s icon and cover, which come from Search at the very start.

**Proposal:** `fetched_at` = time of the **oldest** response used for the item, i.e. the Search or query response that gave its metadata.

**Trade-off:** an item edited during a run may be fetched once more on the next run. Harmless, and already accepted for same-minute edits.

➡️ Your call: OK?

❓ Don't we have all the data when we fetch a page/row? If so, these are the real ones and should replace what we found in the list phase (search or query).  
We fetch only if the search/query result indicates that it has changed, right? So if a change is made only after the list phase, that change won't be mirrored.

- 🧞‍♂️ **Do we have everything when we fetch a page?** No. The Markdown call returns only the content: no title, icon, dates or properties. Those come from the list phase. Getting them again would take a second call per page, i.e. twice as long.
- 🤠 Is that really a problem? See New Points › D.
- 🧞‍♂️ It depends on D. If each run reads everything, the problem doesn’t exist anymore. If a run compares dates, the rule stays. It costs nothing: one stored time.
- 🧞‍♂️ **A change after the list phase isn’t mirrored:** right for this run, and that’s fine if the next run catches it. The bug was that the next run could miss it too: the tool noted 14:50, so the 14:20 change looked already done. By noting 14:00 (when the properties were read), the next run sees “changed at 14:20” and fetches the row again.

🧞‍♂️ Applied: no extra call, only the recorded time changes.


### 4. A Full Run, Read Literally, Fetches Nothing – Major

**Context:** a full run exists to catch what Notion doesn’t signal with a new edit date. But the spec also says “an item is fetched only if it has no valid cache entry”, and an entry is valid when the edit date hasn’t changed.

**Example:** monthly full run, 2,000 pages, 5 edited since yesterday. 1,995 cache entries are “valid” → only 5 pages are fetched.

Run Lifecycle does say that a full run re-fetches items older than `full_run.started`, so the intention is clear – the two rules just contradict each other.

**Proposal:** add one condition to the cache rule: during a full run, an entry is valid only if it was fetched since the full run started. This also covers a full run interrupted after fetching but before rendering.

➡️ Your call: OK?

🤠 OK

🧞‍♂️ Applied.


### 5. A Database Can Be “Confirmed Deleted” by Mistake – Major

**Context:** when an item disappears from Search, the tool confirms with Retrieve a page: “not found” → really deleted. But databases are stored under their **data source** ID. Asking for a *page* with that ID should always answer “not found”.

**Example:** Search forgets the database `Tasks` once → Retrieve a page says 404 → `Tasks.tsv` is deleted although the database still exists. The mass-delete guard doesn’t help: that’s one item.

**Proposal:** confirm pages and rows with Retrieve a page, databases with [Retrieve a data source](https://developers.notion.com/reference/retrieve-a-data-source). No trade-off.

➡️ Your call: OK?

🤠 OK. What about files?

🧞‍♂️ Applied. Files aren’t items in Notion: they only exist inside pages. When no mirrored page uses a file anymore, it’s deleted – nothing to confirm with Notion.


### 6. Links to Databases Can’t Be Resolved – Major

**Context:** a Notion database has two IDs: the **database** (what you see in the URL) and its **data source** (the rows). The state uses the data source ID as key. Links you paste, and probably mentions, contain the database ID.

**Example:** a page contains `[my tasks](https://www.notion.so/<database ID>)`. The tool looks for this ID in the state, doesn’t find it, and keeps the Notion link instead of `<Tasks.tsv>`. Same problem if you put a database URL in `settings.exclude` or pass it as `PAGE`: not recognized.

**Proposal:** store `database_id` in the state entry of each database, and accept both IDs everywhere. Trade-off: one more field in the state.

➡️ Your call: OK?

❓ I'm not sure to understand correctly. "Database" is the "page" – the container, with the schema and config. "Data source" is the list of rows? "Row" is an entry in the data source and is linked to a page? How is the TSV created – from the data source? How are our row pages created – embedding the properties of the row entry as front matter in its linked page?  

- 🧞‍♂️ Almost:
    - **Database** = the container: title, icon, description, views. Not the schema.
    - **Data source** = the table inside it: the **schema** and the rows.
    - **Row** = it isn’t linked to a page, it **is** a page. Its parent is the data source, and it has property values on top of its content.
    - **TSV:** from one query on the data source, which returns all rows with all properties.
    - **Row `.md`:** the properties from that same query as front matter + the page’s content (Markdown call).

🤠 It could be a good idea to create a `docs/notion.md` where we explain the key concepts with a clear terminology. Moving "Notion API" from specs to there too.

- 🧞‍♂️ Done: concepts, IDs, trash, API facts and references.

❓ Can't we retrieve one ID from the other – e.g. data source from database?

- 🧞‍♂️ Yes, both ways – and the tool already gets the database ID when it builds the tree. Storing it just avoids asking again for each link. Applied: one field, no extra call.


### 7. Links Inside Row Properties and TSV Files Go Stale – Major

**Context:** `links_to` lists the pages that a page links to, so that it can be re-rendered when one of them is renamed or moved. The spec doesn’t say that it covers **relations** – yet they’re exported as file paths, both in the row’s front matter and in the TSV.

**Example:** the row `Fix the roof` has `Related: [../Materials/Sikaflex.md]`. You rename that page to `Sikaflex 221`. Neither the row nor `Tasks.tsv` was edited → both keep a path that no longer exists.

**Proposal:**

- `links_to` includes relation targets, for rows **and** for databases (all relations of their rows).
- It also includes targets that aren’t mirrored (yet), otherwise the rule “a link target was *added* → render” can’t work.

**Trade-off:** `links_to` gets long for big databases with many relations (bigger `.state.json`). Alternative without the long list: a database’s targets are found through its rows’ `links_to`. I prefer that one (DRY).

➡️ Your call: OK, with the alternative?

🤠 OK for DRY

🧞‍♂️ Applied.


### 8. When Is a Database up to Date? Not Fully Defined – Major

**Context:** the spec says that a database is re-processed when “its schema or any row changed”. Three cases aren’t covered:

- **Row deleted:** no remaining row changed → the TSV keeps the deleted row.
- **Cached database data:** a page has an edit date to compare with, but the spec says that a database’s own edit date isn’t reliable. So when is its cached row order still valid? Example: your Mac processed new rows, then GitHub re-renders `Tasks.tsv` from its older cache → the new rows disappear.
- **Row file vs TSV:** the query returns fresh properties for all rows. If a calculated field changed (e.g. a rollup), the TSV shows the new value, and the row’s `.md` the old one.

**Proposal:** one rule for both “re-process” and “cache valid”. A database is up to date if, since its `fetched_at`: same schema, same set of rows, no row edited. When it’s queried, the fresh properties go into every row’s cache entry, and rows whose properties differ are re-rendered.

**Trade-off:** a formula based on `now()` can make many rows change each time the database is re-processed: bigger diffs, but the files agree with each other.

➡️ Your call: OK?

❓ How are formulas encoded in the TSV and front matter – as formula or as their current value?

- 🧞‍♂️ Current value, in both. The formula itself is in the database’s schema – it could go in the new `<DB Name>.yaml` one day (25).
- 🤠 Is it easy to get and store the schema? If so, isn't it better to do it directly?
- 🧞‍♂️ Yes and yes, applied. The API returns it with the data source, without extra calls. `<DB Name>.yaml` now has a `schema`: name and type of each property, the options of a select, the expression of a formula, the target of a relation. Useful for Claude too: it sees all possible values, not only those in use.

🤠 OK. Trade-off is fine – it shouldn't happen often.

🧞‍♂️ Applied.


### 9. Moving Files: Swaps and Case-Only Renames Break – Major

**Context:** when a page is renamed or moved, the tool first moves its files, then renders them again.

**Example 1 – swap:** you rename `2026` to `2026 Archive`, and `2027` to `2026`. If the second move comes first, it overwrites `2026.md`, and the first move then takes the wrong file.

**Example 2 – case only:** you rename `ideas` to `Ideas`. macOS sees both names as the same file, and Git on the Mac (`core.ignorecase=true`, also in this repo) doesn’t notice the change. GitHub keeps `ideas.md` while links say `<Ideas.md>` → broken on GitHub, where case matters. (Known Git behavior – not tested on your Mac.)

**Proposal: drop the move step (KISS).** Moved items are re-rendered from the cache anyway, so moving the files first brings nothing. Instead, after fetch: delete the old paths, write the new ones, remove empty folders. Git detects renames by content, not by how the file was moved, so the history is the same.

- Swaps: solved, because all old paths are removed before anything is written.
- Case-only: also remove the old path from Git’s index (`git rm --cached`) before `git add`.
- The “source missing + target present” rule disappears.

**Trade-off:** if the cache is missing, a moved page must be fetched again. In a partial run, items without content yet must keep their old file and path until the next run. A crash between delete and write leaves files missing locally until the next run writes them (the state still has the old paths, so it knows what’s left to do).

➡️ Your call: OK?

🤠 OK

🧞‍♂️ Applied.


### 10. When Are Images and Files Downloaded? – Major

**Context:** links to files stored in Notion expire after about 1 hour. The spec has two phases (fetch everything, then render everything), but doesn’t say in which one files are downloaded. Fetch can last 100 minutes.

**Example:** `Van Build` is fetched at minute 2 and rendered at minute 95. Its image link has expired → the page must be fetched again just to get a new link.

Icons and covers are worse: their links come from Search at the start, and fetching the page’s Markdown again doesn’t renew them – only Retrieve a page does.

**Proposal:** download files during fetch, right after the page’s content, directly into `files/`, and record them in the state at once. If an icon or cover link has expired → Retrieve a page.

**Trade-off:** “nothing is written before render” then applies to `pages/` only (the spec’s wording already says `pages/`). A crash can leave an unused file – the cleanup removes it.

➡️ Your call: OK?

🤠 OK

🧞‍♂️ Applied.


### 11. The Git Commit Fails When There’s No `files/` Folder – Major

**Context:** after a run, the tool executes `git add -A pages files .state.json`. You almost never upload files to Notion, so `files/` may not exist – or may be empty, which Git ignores.

**Tested:**

- `files/` missing → `fatal: pathspec 'files' did not match any files`, nothing is staged.
- `files/` empty → `git add` works, but `git commit -- pages files .state.json` fails: `pathspec 'files' did not match any file(s) known to git`.

So your very first export could fail at the last step.

**Proposal:** pass only the paths that exist or are already tracked by Git. Add a “no files” case to the Git tests.

Same section, same kind of fix: after a rejected push, the spec runs `git pull --rebase` without `--autostash`. With an uncommitted edit in `settings.yaml`, Git refuses (tested) → add `--autostash`, like at the start of the run.

➡️ Your call: OK?

🤠 Create an `install` command that creates all the required folders (+ creates the GH and settings files from the examples/templates folder)?

- 🧞‍♂️ Good idea, applied – as `init` rather than `install`: like `git init`, it prepares a folder, and “install” could be confused with installing the tool. It creates the config files, never overwrites one, and adds `.github/` only with `--github`.
- 🤠 Rather make GitHub the default. And have a generic arg for the running mode/location/run-at – so that it's already ready for GitLab, VPS, etc.
- 🧞‍♂️ Applied: `init [--runner github|local]`, `github` by default. A VPS is `local`. GitLab would be a third value.
- 🧞‍♂️ It doesn’t replace the Git fix, though: Git ignores empty folders, and `files/` becomes empty again if you delete your last image. So `init` doesn’t create `pages/` and `files/` (the first run does), and the Git fix is applied too.
- 🤠 Or `init` creates them AND every run and git operations do it too. It's just calling an init function. We always make sure the file system is right, so no need to handle special cases. No?
- 🧞‍♂️ Yes, with one addition: a `.gitkeep` in both folders. Git can’t see an empty folder, so creating it isn’t enough. I tested it: with `.gitkeep`, the Git commands work with and without files. Applied, and the special case is gone.


### 12. `@v1` Isn’t a Pinned Version – Major

_Partly solved by “One Place Runs Each Data Repo” above: the Mac is no longer blocked._

**Context:** the spec says that the data repo’s workflow is “pinned to a release tag” with `ppo/notion-mirror@v1`, and that Dependabot proposes each update. But by convention `v1` is a **moving** tag: it always points to the latest `1.x`.

**Example:** you publish `v1.3.0` and move `v1`. The nightly run uses it at once, without a PR. If `v1.3.0` changed the output format, your Mac (still on `1.2.5`) then refuses to run: “older than the state”. That’s the opposite of what Format Versions describes (Mac first, GitHub waiting for the PR).

| Option                    | Pros                                                         | Cons                                                      |
| ------------------------- | ------------------------------------------------------------ | --------------------------------------------------------- |
| **A. Exact:** `@v1.2.5`   | You decide when; matches the rest of the spec; readable log  | One PR to merge per release                               |
| **B. Moving:** `@v1`      | Nothing to do on GitHub                                      | Surprise updates; Mac blocked until upgraded; tag to move |

**Recommendation: A.** You’re the author, so there are few releases and you know when they happen.

➡️ Your call: A or B?

🤠 Is that actually required as we have the "Format Versions" (I think we added that after)?

- 🧞‍♂️ No, not required. Format Versions already makes any upgrade safe. Pinning only lets you choose **when** it happens. And your next remark gives it for free.

❓ BTW, the tool installation is not well documented. Does it create a Python project in the data repo? It should.

- 🧞‍♂️ It didn’t: the tool was installed globally on your Mac, and separately by the GitHub action. Your way is better, applied:
    - The data repo gets a `pyproject.toml` (the tool is its only dependency) and a `uv.lock` (exact version). GitHub, Mac or VPS: same version, same command `uv run notion-mirror`. (Checked with a dummy package installed from a Git tag.)
    - Upgrade: `uv add git+https://github.com/ppo/notion-mirror --tag v1.3.0`, commit, push.
    - The GitHub action only keeps what’s around the tool (cache, Git identity, exit code), so `@v1` is fine there.
    - **Trade-offs:** three Python files/folders in your notes repo (`.venv/` is ignored by Git). And I don’t know yet if Dependabot can propose upgrades from a Git tag – To verify. If not, `status` tells you when there’s a new release.
- 🤠 Perfect! I think it's quite easy to publish and manage a PyPi package, right? So let's assume we will do that (when we'll release this as open source).
- 🧞‍♂️ Applied. Yes, it’s easy: GitHub publishes each release to PyPI, without a password to manage ([trusted publishing](https://docs.pypi.org/trusted-publishers/)). The name `notion-mirror` is still free today. The commands become shorter: `uvx notion-mirror init`. Before the first release, we install from the Git tag.


### 13. Default Settings Example Is Invalid – Major

`default-settings.yaml` is declared the single source of truth, but the example in the spec doesn’t match the Sanitizing section:

- **It can’t be loaded:** in YAML, `"'\1'"` in double quotes is an error (tested with PyYAML). Regex values need single quotes: `'\{(\d+)\}'`.
- `<tag>` becomes `'tag'` in the example, `“tag”` in the table.
- `reserved` shows `"!": "-"`, but `!` isn’t in the fixed list → by the spec’s own rule, that’s an error.
- `settings.naming.empty` is missing.
- “Not settings: collision suffix (tied to the reserved characters)” – `{}` isn’t reserved anymore.

**Proposal:** fix the example and write the real default list there, since it’s the source of truth.

➡️ Your call: OK?

🤠 In the spec, `default-settings.yaml` explains the general structure but the source of truth of each setting is its related section in the spec. FYI, we reworked the sanitizing rules… and apparently forgot to update the settings section… that's exactly why I want to DRY and have a single source of truth that is referenced where needed.

❓ I think it's better/safer to have everything defined in `default-settings.yaml` (final, ready-to-go version). This makes also the sections that explain the details lighter and therefore easier to understand. What do you think?

- 🧞‍♂️ Agreed, better than my proposal. `src/notion_mirror/default-settings.yaml` now exists in its final form, with the reason for each rule as a comment. The tables and default values are gone from the specs: they only say what each step does. I tested that it loads and that the rules give the expected names.  
Trade-off: to read the Sanitizing rules, you need two files.


## Gaps

### 14. Name Cleaning Leaves Spaces at the Edges – Minor

- **Start:** step 4 trims spaces, **then** removes a leading `-`. Title `– Inbox` → `- Inbox` → ` Inbox` (starts with a space, tested).
- **End:** step 5 cuts at 100 characters **after** trimming. If the cut falls just after a word, the file is called `Some long title .md`.

**Proposal:** remove leading `-`, dots and spaces together, and trim the end again after the cut.

➡️ Your call: OK?

🤠 OK

🧞‍♂️ Applied.


### 15. `{1}` Protection Disappears When You Customize Replacements – Minor

**Context:** a page really titled `Ideas {1}` could be confused with the tool’s own suffix, so a default rule turns it into `Ideas (1)`. But that rule is in the **custom** list, and your `settings.yaml` replaces the whole list. If you add your hashtag rule and forget to copy this one, the protection is gone.

**Proposal:** remove the rule. It isn’t needed if the tool picks the first **free** suffix: with a real `Ideas {1}` present, the second `Ideas` becomes `Ideas {2}`.

**Trade-off:** a reader can’t tell a real `{1}` from a suffix by the file name alone. The exact title is in the file anyway.

➡️ Your call: remove (recommended), or move it to the mandatory rules?

🤠 Change the collision suffix to `.{<n>}` (clearer and less likely to happen in a title) and remove the custom replacement.  
BTW, I was thinking about allowing to either replace or add custom replacement rules. Because we might like the default ones but want more – and copy/paste them breaks the potential updates in the library.

- 🧞‍♂️ Both applied: `Ideas.{1}.md`, and the custom rule is gone.
- 🧞‍♂️ Replace or add: two lists. `replacements` is yours (empty by default), `default_replacements` is the tool’s. Add your hashtag rule to the first one and you keep getting updates of the second; redefine the second only if you don’t want the defaults. Yours run first, so you write them against the title as you see it in Notion.
- 🤠 FYI, I modified your version of `default-settings.yaml` – see my comments there. It's not clean to have those two keys for basically the same thing… especially as you can define the same things in both. And `default_replacements` is actually just a (weird) way to say "don't apply the defaults".
- 🧞‍♂️ Agreed, one key is better. See “Comments in the Other Files”.

### 16. Where Does `notion-mirror <sub-page>` Write? – Minor

**Example:** Setup step 6 runs the tool on one page in an empty folder. If that page is `Projects > Van Build`, is the result `pages/Projects/Van Build.md` or `pages/Van Build.md`? The spec doesn’t say.

**Proposal:** always the full path, `pages/Projects/Van Build.md`, even if `Projects.md` itself isn’t exported. The path of a page then never depends on how the tool was called. Otherwise the same page would jump between two places in the real repo.

**Trade-off:** in a test folder, you get a few nested folders for nothing.

➡️ Your call: OK?

🤠 OK

🧞‍♂️ Applied.


### 17. Archived Rows – Minor

Notion’s [Query a data source](https://developers.notion.com/reference/query-a-data-source) leaves out **archived** pages by default, and says that archived is “separate from” being in the trash. The spec only knows the trash.

**Example:** you archive the row `Fix the roof`. It’s no longer in the query, so not in `Tasks.tsv`. Retrieve a page says that it exists and isn’t in the trash → its `.md` file stays.

The docs aren’t consistent (another page treats “archived” as an old name for the trash) → **To verify** on the Kitchen Sink. If archived rows really exist, I’d treat them as deleted: gone from the active view, still in the Git history.

➡️ Your call: OK to add as To verify?

🤠 OK

🧞‍♂️ Applied.


### 18. `--dry-run` Compares with an Outdated Clone – Minor

✅ _Disappears with “One Place Runs Each Data Repo” above._

**Context:** `--dry-run` skips all Git operations, and your Mac’s clone is usually behind GitHub.

**Example:** your clone is 5 days old. The dry run announces “38 updated”, though GitHub already did 36 of them.

**Proposal:** in a dry run, only do `git fetch` (it doesn’t touch your files), and warn: “Clone is 5 commits behind – run `git pull` for an exact plan”.

➡️ Your call: OK?


### 19. `status` Can’t Know the Last Run – Minor

**Context:** `status` reads the last incremental run from the commit history. But a run that changes nothing makes no commit (as intended).

**Example:** no Notion edits for 4 days, a run every night → `status` says that the last incremental run was 4 days ago. It looks broken, but isn’t.

**Proposal:** call it “last change”, and show the real last run from GitHub – the `cron` command already fetches it.

➡️ Your call: OK?

🤠 Let's have: last change, last run, next run

🧞‍♂️ Applied. Last and next run only for a repo that runs on GitHub: on a machine, nothing records runs that change nothing, and the tool doesn’t know the scheduler.


## Nits

No reply needed if you agree – comment only where you don’t.

20. **10,000-result limit:** a database query stops there, and marks the response `request_status: incomplete`. Search has the same field. Treat “incomplete” as an error (no deletions this run) instead of silently cutting the TSV.
    - 🤠 OK
    - 🧞‍♂️ Applied.
21. **GitHub cache key:** `notion-raw-<run_id>` is the same when you click “Re-run”, and entries can’t be overwritten → add `run_attempt` to the key.
    - 🤠 Isn't better to use `YYMMDD-hhmmss`? Otherwise OK.
    - 🧞‍♂️ I’d keep the run ID: GitHub provides it, while a date needs an extra step to compute it. And the name doesn’t matter, since GitHub always restores the most recent entry. Applied with `run_attempt`.
22. **First export:** Setup step 7 offers local or Actions. Recommend Actions: it fills the cache where the nightly runs happen. After a local export, GitHub starts with an empty cache.
    - 🤠 Doesn't this disappear with “One Place Runs Each Data Repo” above?
    - 🧞‍♂️ Yes, it’s gone.
23. **Front matter example:** plain `yaml.safe_dump` doesn’t produce it (tested): lists come out one item per line, and dates in quotes. Pick one: keep the example and write a small custom formatter, or accept the default output. I’d accept the default: one line per item gives better diffs.
    - 🤠 Documentation problem. The idea is obviously to use the output of the Python helper. You must have (once again 😜) added unneccesarily too verbose content that are not DRY/single source of truth; leading to these kinds of confusions. Why do you do that? Isn't saying something like "front matter is properties exported via `yaml.safe_dump`" clear enough for you? Is giving an example really useful – especially knowing that the spec is meant for you later to generate the code?
    - 🧞‍♂️ You’re right, and no, the example wasn’t useful. I tend to illustrate every rule, and a hand-written example is a second source of truth that nobody checks. Both front matter examples are removed: the specs now name the function and list the keys. I saved this as a rule for the project: no example that repeats a rule.
24. **Page titled `Foo.md`:** with sub-pages, its folder `Foo.md/` clashes with the file of its sibling page `Foo`. Ignore a final `.md` or `.tsv` when comparing names for collisions.
    - 🤠 In sanitizing, add a step to rename our known extensions (`.md` and `.tsv`) as `_<ext>`. So the file of a title `Foo.md` becomes `Foo_md.md` and its folder `Foo_md`. OK?
    - 🧞‍♂️ Yes, better than mine. Applied, also for `.yaml` because of 25.
25. **Database information lost:** description, icon and Notion URL have no place in a TSV → add to Known Limitations.
    - 🤠 Create a `<DB Name>.yaml` file? Later, if needed, we can store other information there too – like views, or even the schema.
    - 🧞‍♂️ Applied: IDs, URL, dates, icon, cover, title, description.
26. **Title:** the spec is still called “Notion Export to Git”.
    - 🤠 Changed.


## To Verify First, with the Kitchen Sink

These can change the design, so I’d check them before writing any code:

1. Does Search return everything? Compare with the actual tree (1).
    - 🤠 Can show if there are problems but not a real validation if there's no problems.
    - 🧞‍♂️ True, reworded that way in `testing.md`.
2. Does adding a sub-page change its parent’s `last_edited_time` (1)?
3. Which ID do database mentions and links contain (6)?
4. What does the Markdown look like for toggle lists and list children? Already in the spec, still undocumented.
5. Archived rows (17).

🤠 Please create a `docs/testing.md` that explain what we need to properly test the tool (at least this kitchen sink in Notion). Also if something special is required to test a new data repo (that assumes the tool is working properly, so no kitchen sink required there).

- 🧞‍♂️ Done. The Kitchen Sink has a content list, plus a list of changes to make between two runs (rename, swap, move, delete…). A new data repo only needs a dry run on any small page.


## New Points

Found while updating the specs. Not applied yet.


### A. A Renamed Database Can Keep Its Old Name

**Context:** the title of a database comes from an extra call (Retrieve a database), and the specs keep the answer in `.raw/`. Nothing says when to ask again.

**Example:** you rename the database `Tasks` to `To-Dos`. The tool uses the cached answer → the file stays `Tasks.tsv` until the monthly full run. Same if you move the database.

**Proposal:** don’t cache it, ask on every run. **Trade-off:** one call per database per run – 50 databases ≈ 20 s.

➡️ Your call: OK?

🤠 OK. Why is there this problem with DBs but not with Pages (and not with Rows too I guess)?

🧞‍♂️ Because Search returns the title of a page or a row, on every run. For a database, it returns the title of the **data source**, which can differ from the title of the database. So the tool needs an extra call, and that answer was cached.

🧞‍♂️ Applied: no cache.


### B. Two Runs at the Same Time on One Machine

**Context:** GitHub never runs two at once. On a VPS, nothing prevents a manual run while the scheduled one is working in the same folder. “Remote wins” used to limit the damage, and it’s gone now.

**Proposal:** a lock file in `.raw/`, held by the operating system (`flock`): the second run stops with “already running”. It’s released automatically if the tool crashes, so it can’t get stuck. A few lines of code. **Trade-off:** none that I see for Mac and Linux.

➡️ Your call: OK?

🤠 OK

🧞‍♂️ Applied.


### C. Is `--no-git` Still Useful?

**Context:** it existed for test and development runs. These now use their own repo without a remote, where a commit does no harm and even helps to compare two runs. On a repo that runs on GitHub, the option makes no sense (usage error for now).

**Proposal:** remove it (KISS). **Trade-off:** the tool then always requires a Git repo, even on a machine where someone only wants the files.

➡️ Your call: remove it?

🤠 OK

🧞‍♂️ Applied.


### D. Is More API Calls Really a Problem? (by 🤠)

**Context:** many decisions are made to reduce API calls because Notion allows only ≈ 3 requests/s – but there's no quota/credits. You said: For 2,000 pages, traversing = at least 2,000 calls (≈ 13 min); Search = 20 calls.

**Analysis:** We need to have stats about my Notion content. How can I get how many items (pages, databases, files) I have? Can you write a Python script for that?

**Questioning:**
- 13 minutes, running automatically during the night, on GitHub – what's the problem?
- Shouldn't we do that at least for the full run?
- But the real important question is: what do we need to do to be sure to fully mirror the exact content of Notion? If there are technical problems to achieve that, then we'll find solutions.
- What is the right way to have the exact state of the content on Notion?

🧞‍♂️ **You’re right.** I optimized the number of calls, but your goal is an exact mirror. 13 minutes at night is no problem.

**The right way to get the exact state**

Notion has no single call for it. The reliable way is to read the tree from the top:

1. Get the top-level pages from Search. Notion guarantees those, because they’re shared directly.
2. Read the content of each page. It names all its sub-pages and databases.
3. Query each database. It returns all its rows.
4. Repeat until there’s nothing left.

What this walk doesn’t reach is deleted, or not shared anymore. No guessing.

**Options**

| Option                      | What a run reads                                    | Exact?                                       | API calls                                                |
| --------------------------- | --------------------------------------------------- | -------------------------------------------- | -------------------------------------------------------- |
| **A. Everything**           | The whole tree, with all contents                   | Yes, for all that the API returns            | 2 per page, 1 per row, ≈ 5 per database                  |
| **B. Walk + changes**       | The whole tree, but only the contents that changed  | Almost: it trusts Notion’s edit dates        | 1 per page, ≈ 5 per database, 1 per changed page or row  |
| **C. Search** (specs today) | Search’s list, and only the contents that changed   | No: Search can miss items                    | 1 per 100 items, ≈ 5 per changed database, 1 per change  |

Example with 500 pages, 1,500 rows and 20 databases, at 2.5 calls per second:

- A: ≈ 2,600 calls, 17 min.
- B: ≈ 600 calls, 4 min.
- C: ≈ 1 min.

B misses changes that don’t update a page’s edit date, e.g. a synced block edited elsewhere. So B still needs a regular run that reads everything.

**Recommendation: A, if a run takes less than ≈ 30 min.** Otherwise B, with a weekly run of A.

- A is also the simplest to build. These parts of the specs disappear:
    - incremental and full modes
    - edit dates and `fetched_at`
    - confirmation of deletions
    - most cache rules (the cache stays, for interrupted runs and `--render-only`)
- There’s still a commit only when something changed: the tool compares the files.

**Trade-offs of A:**

- A manual run takes as long as the nightly one. `notion-mirror <page>` stays fast for a few pages.
- It uses more GitHub minutes (see F).

**The script:** `_lab-book/notion-stats.py`. It only reads, and it saves nothing. It prints:

- the number of pages, rows, databases and files
- what Search misses, compared with the walk
- the expected duration of a run with A and with B

How to run it:

1. Create the integration and share your top-level pages (Setup, steps 1 and 2, in `specs.md`). We need them anyway.
2. In `~/dev/notion-mirror`, run `uv run _lab-book/notion-stats.py`. It asks for the token.
3. Wait: it reads everything, so it takes about as long as a run with A. Ctrl-C shows partial results.
4. Paste the output here or in the chat.

I tested it with simulated Notion responses only, as I have no token. A first run can reveal surprises.

➡️ Your call: run the script. Then we choose A or B, and I rewrite these sections of the specs. They’re marked “Under review” for now.

🧞‍♂️ **Your statistics settle it.** Search returned 1,083 items, but the walk found 3,188. The previous design would have missed two thirds of your notes. You were right to insist.

**Decision: option A, read everything on every run.** Applied in the specs:

- **New sections:** Reading Notion, Updating the Mirror, Run Lifecycle.
- **Search** only gives the starting points. At the end, it’s also a cross-check: the 9 items that the walk missed are read too.
- **Gone:**
    - `--full` and the monthly run
    - edit date comparisons
    - `links_to`, the settings hash and the `render` version in the state
- **All or nothing:** `pages/` is only written once everything is read. An interrupted run changes nothing, and the next one continues it.
- **Deletions are still confirmed.** I said that this would disappear, but a page can move while the tool reads. So each missing item gets one extra call before its files are deleted.

**Duration:** ≈ 34 min per run at the speed of the script, one request at a time. With requests in parallel, Notion’s limit allows ≈ 26 min. One run per night is ≈ 800-1,000 of your ≈ 2,000 free GitHub minutes per month.

**What the statistics also show:**

- **9 items missed by the walk:** most look like database templates, judging by their titles. A query doesn’t return those.
    - ➡️ Your call, once the test confirms it: export the templates? I’d say yes, as you want an exact mirror. They’d go in the folder of the database’s rows, but not in the TSV.
- **27 blocks without Markdown** (buttons, aliases, one Google Drive embed…): the tool has a fallback for some types. The others stay as a visible placeholder.
- **3 very long pages** are cut by Notion. The specs already handle that: the missing parts are read separately.

**Quick tests:** `_lab-book/notion-tests.py`, ≈ 5 min, read-only. It answers four questions:

1. How fast can we go with 1, 2, 4 and 8 requests in parallel?
2. Does Notion return the same Markdown twice for an unchanged page? If not, every night would create a useless commit.
3. What are the 9 missed items?
4. How many custom emojis do you have, and how do they appear in the texts?

➡️ Run `uv run --env-file .env _lab-book/notion-tests.py`. The report `notion-tests.txt` contains no titles and no content.

🧞‍♂️ **Test results** – all good, applied:

- **Speed:** 143 pages per minute one by one, 174 with 2 requests in parallel, no gain above that. Notion refused none. So a run takes ≈ 28 min.
- **Stability:** 120 pages read twice, 0 differences. So no useless commits.
- **The 9 missed items** are all database templates. Notion has a separate call to list them, which the tool now uses.
- **Custom emojis:** you have 28. They appear as `:name:` in the texts, as expected.

🧞‍♂️ **Templates are exported**, like everything else. My question was badly worded: I meant Notion’s template feature (the “New ▾” button of a database), not your page “Database Templates”. They go in the folder of the rows, with `template: true` in the front matter.


### E. Custom Emojis (by 🤠)

Are custom emojis files too? So nothing special to do about that?  
How are they encoded when used in a text?

🧞‍♂️ Almost nothing special:

- **In a text:** the Markdown contains only the name, like `:bufo:`. No image, no link. The mirror keeps it as is, and Claude can read it.
- **As a page icon:** Notion gives an image URL. The tool downloads it to `files/`, like any uploaded icon. This was already in the specs.

If you ever want the images in the texts too, Notion has a call that lists all custom emojis with their images. I’d skip it.

🧞‍♂️ Added to `notion.md`. The exact form in the text is one more thing to check with a real response.

🤠 I guess it's just a mapping name-file (and metadata), so it should be easy to process. You can store that in a file at the root. TSV or YAML? Both are fine with me.

🧞‍♂️ TSV, applied: `emojis.tsv` at the root, with `name`, `file` and `id`. It’s a simple table, so the same format as your databases. The images go to `files/`, like the others.


### F. Update Frequency (by 🤠)

I'm thinking about changing the full run from monthly to weekly, and incremental more often during the day.

There's no quota on Notion, what about GitHub?  
If no limits, is it a problem to execute these more often? Incremental every 1–4 hours?

That said, I think it's smarter that I run the command manually when I really need to have it up-to-date… and you could execute that too, right? Or you can ask me to.

🧞‍♂️ **GitHub does have a limit.** A private repo on the Free plan has [$12 of usage per month](https://docs.github.com/en/billing/concepts/product-billing/github-actions), i.e. ≈ 2,000 minutes on a standard Linux machine. All your private repos share it. Without a payment method, GitHub blocks further runs until the next month.

Minutes per month, by duration of a run:

| Frequency     | Runs per month | 5 min per run | 15 min per run | 30 min per run |
| ------------- | -------------- | ------------- | -------------- | -------------- |
| Once a night  | 30             | 150           | 450            | 900            |
| Every 4 hours | 180            | 900           | 2,700 ❌        | 5,400 ❌        |
| Every hour    | 720            | 3,600 ❌       | 10,800 ❌       | 21,600 ❌       |

**Your last idea is the best one:** one run per night, plus a manual run when you need it.

- With A (see D), each nightly run is a full run. So “weekly or monthly” isn’t a question anymore.
- With B: changes every night, everything once a week.

**Can I start it?** Yes, in Claude Code on your Mac: I run the same `notion-mirror` command as you. From a chat like this one, I need your approval to work on your Mac first. I haven’t tested that yet.

➡️ Your call: OK for one run per night + manual runs?

🤠 OK, let's start with that and we'll see.

🧞‍♂️ Applied: one schedule, every night.


### G. Webhooks (by 🤠)

Could Webhooks be helpful?

🧞‍♂️ Not for exactness, but later for freshness.

**What they do:** Notion calls a URL of yours when a page changes, usually within a minute. The message says which page changed, not its new content. So we’d still read the page through the API.

**Why they can’t replace the nightly run:** Notion [doesn’t guarantee](https://developers.notion.com/reference/webhooks-events-delivery) that every event arrives, nor the order.

**What they need:** a public server that’s always on. GitHub Actions can’t receive them directly. A small function on Vercel could, and start the workflow for the changed pages.

**What they’d bring:** a mirror that’s a few minutes behind Notion, instead of up to a day. The nightly run would still correct everything.

**Trade-offs:**

- one more service to host and monitor
- more GitHub minutes: a run after each editing session
- many small commits

➡️ Your call: keep it for later? I recommend it. A manual run gives the same result when you need fresh data. I noted it in the specs (Open Points).

🤠 We can easily setup something on Vercel… This could be useful for during the day targeted updates.

🧞‍♂️ Agreed, as a second stage. The plan is in the specs (Open Points – Updates During the Day):

1. Notion sends the events to a small function on Vercel.
2. The function collects the page IDs for 15 min. Otherwise, each pause in your typing would start a run.
3. It starts one GitHub run for all these pages.

- **Cost:** Vercel’s free plan covers it. On GitHub, ≈ 1-2 min per run (estimate). With 10 runs per day, that’s 300-600 min per month, on top of ≈ 850 for the nights.
- **Security:** no content goes through Vercel, only page IDs.
- **Opalstack isn’t needed.**

🧞‍♂️ This also revealed a problem in the current design. If you start two manual runs while another one is running, GitHub cancels the first of the two. Fixed with one option in the workflow (`queue: max`).



## Comments in the Other Files


### `specs.md`

- **Several machines** – “it can, but it will result in a Git error. Right?”
    - 🧞‍♂️ Right. Rewritten as you say it (Execution – Several Machines). One run after the other works.
    - 🧞‍♂️ This brings back finding 2: `--render-only` with an old cache on one of the machines. So I added the one-line check: a cached page older than the state counts as missing.
- **`.sandbox/`** – “Do we actually need that?”
    - 🧞‍♂️ Not strictly: a temporary folder works too. The advantage of a fixed folder is that the token stays in its `.env`. You empty the rest with `wipe`, instead of deleting the folder and typing the token again.
    - ➡️ Your call: keep it (recommended), or use temporary folders?
    - 🤠 OK, keep, we'll see.
- **Sub-folders in `src/notion_mirror/`** – “later if?”
    - 🧞‍♂️ I’d do it now: there’s no code yet, so it’s free. Applied: `notion/` (read), `render/` (write), `repo/` (data repo), `runners/`.
- **Generic name or adapter for `github.py`?**
    - 🧞‍♂️ Adapter, applied: one module per runner, with the same functions. Starting a run is very different on GitHub and on a machine, so one generic module would be full of exceptions.
- **Is the check step really needed?**
    - 🧞‍♂️ No, removed. The likely mistake isn’t the tool, it’s the setup: wrong token, or a page not shared. So `init` lists the top-level pages it sees and asks you to confirm. No limited first run needed, and `wipe` undoes everything.
- **Template for cron, procedure for launchd**
    - 🧞‍♂️ Applied, for both: launchd has no UI, it uses a file too. `init` creates the right one (macOS: launchd, Linux: cron) and prints the command to activate it. It doesn’t activate it itself.
    - 🧞‍♂️ On a Mac, launchd is better than cron: it runs a missed job when the Mac wakes up.
        - 🤠 Great. What happens if the script fails – e.g. no Internet? Does automatically retry later?
        - 🧞‍♂️ launchd doesn’t retry: it waits for the next scheduled run. But nothing is lost, as each run reads everything.
        - 🧞‍♂️ Short outages are handled by the tool: it tries again for up to 5 min. That covers a Mac that just woke up and has no Wi-Fi yet. Applied (Schedule, HTTP Client).
        - 🧞‍♂️ launchd can restart a failed job, but it then does so again and again until it works. I’d avoid that.
- **`init` does everything it can, including the Python install**
    - 🧞‍♂️ Applied (Init Command). It can also create the private GitHub repo, after asking you.
    - 🧞‍♂️ With GitHub, the token goes only to GitHub’s secrets, not to a file on your Mac.
    - 🧞‍♂️ **System environment variable:** it works, and `init` uses it if it’s set. But cron and launchd don’t load your shell’s variables, so `.env` is the default for `local`.


### `default-settings.yaml`

- **Only IDs in `exclude`**
    - 🧞‍♂️ Applied. On the command line, `PAGE` still accepts a URL: there, you paste the link that you just copied in Notion.
    - 🤠 Actually, let's accept both but officially only talking about IDs (cleaner in the settings) 😉
    - 🧞‍♂️ Applied. The same function already extracts the ID for `PAGE`.
- **`null` instead of `[]`**
    - 🧞‍♂️ Agreed, applied. You only uncomment a line, without removing brackets first.
- **`"defaults"` in the list, or a key `extend_replacements`?**
    - 🧞‍♂️ The item in the list, applied. One key instead of two, and you choose the position. It also follows the general rule: your list replaces the default one.
    - 🧞‍♂️ **Trade-off:** if you forget `defaults`, you lose the default rules. The comment in the file says it.
- **`[ '#\w+', '' ]` instead of `{ pattern: …, replace: … }`?**
    - 🧞‍♂️ Agreed, applied. Shorter, and one comment explains the order.
