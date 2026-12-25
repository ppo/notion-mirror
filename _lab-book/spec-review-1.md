# Spec Review 1 – Fresh Eye

Independent review of `docs/specs.md` (with `CLAUDE.md`). No file edited. Ordered by impact. Rejected alternatives in the spec and `.GI/kickoff-handoff.md` are not re-proposed. API facts in the spec were taken as given, not re-verified.

Severity: **Blocker** = wrong output or stuck runs if built as written · **Major** = real bug/contradiction · **Minor** = gap or cleanup.

**Status:**

- **Applied in `specs.md`:** everything you agreed on, incl. 1 (two phases), 3 (`last_run` → commit message), 6, 7, 8, 9, 11, 26, 27.
- **Waiting for your call** (➡️): 2 – drop Notion block fragments? reserve and remove `#`?
- **Git (4, 5):** proposal in `git-workflow.md`.


## Bugs and Contradictions

### 1. Links to items processed later in the same run stay Notion URLs – Blocker

- “A target is local if it exists in the state file” + “an item is recorded in state only once its files are written” + pages are rendered during fetch (step 5).
- → Page A linking to new page B, fetched after A, gets B’s Notion URL. Step 7 (“Link re-rendering”) only covers targets that were moved/renamed/deleted, not **added**. A is never re-rendered until it changes itself.
- On the first full run, that’s roughly half of all internal links.
- Options:
    - **A (recommended):** local = in state **or in this run’s plan** (paths are all known after step 3, from Search). Partial run → some links temporarily point to files not yet written; the next run fills them. Simplest, no extra pass.
    - **B:** add “added” to the link-target triggers in step 7 (re-render from cache). More work per run, but no dangling links on partial runs.

🤠 Find the best way to deal with that.  
What I see is delaying links processing at the end: update the cache (export Notion's Markdown) → render the pages/databases → process links.

❓ How do we handle relative links when pages/databases are moved to another location?

🧞‍♂️ **Your approach is the right one.** A run becomes two phases:

1. **Fetch:** download what changed in Notion into the cache (`.cache/`). Nothing is written in `pages/` yet.
2. **Render:** write the `.md`/`.tsv` files from the cache. At that point the tool knows the final path of every item (state + this run’s enumeration), so every link is written correctly right away.

There’s no separate “process links” step: links are written while rendering. The current step 7 (“Link re-rendering”) simply becomes “pages that need rendering”.

- Interrupted run: a crash during fetch loses nothing – the next run renders the cached pages without API calls. When the time budget is reached, the tool stops fetching and renders what it has.
- One consequence: a cache entry must be valid when its `last_edited_time` matches what Notion reports **now** (enumeration), not what the state says. Otherwise, after a crash, new pages (not in the state yet) would be fetched again.

🧞‍♂️ **Moved pages** – example: `Wiring` moves from `Projects/Van Build/` to `Archive/`. Two kinds of links change:

- **Links inside `Wiring.md`** to other pages: their relative path depends on where Wiring is (`../Ideas.md` becomes `../Projects/Ideas.md`) → Wiring is re-rendered.
- **Links from other pages to Wiring:** the state records, for each page, which pages it links to (`links_to`). The tool finds every page that links to Wiring and re-renders it.

Same for all sub-pages of a moved page, since their paths change too. All from the cache, no API calls (nothing changed in Notion for these pages). This is what the spec already does; with the two phases, it’s just part of rendering.

➡️ Your call: OK to rewrite the spec with the two phases?  
🤠 Yes.
🧞‍♂️ Applied in `specs.md` (Run Lifecycle, Incremental Algorithm, Raw Markdown Cache, Links).


### 2. `#` (and `?`, `%`) in names break the “no encoding” links – Blocker

- Links are `[x](<path>)` “without any encoding”. A `#` in a path is a fragment separator in GitHub, VS Code, Obsidian: `[x](<C# tips.md>)` → file `C`, anchor ` tips.md`. The hashtag rule only removes `#word`, so `C#`, `# 1`, `Foo #` survive. Same for `?` once a user edits the default replacements.
- Also: link **labels** containing `[` or `]` aren’t escaped – `[Draft [v2]](<…>)` breaks.
- Options:
    - **A (recommended):** add `#` and `?` to the non-configurable reserved characters (step 4 – it already exists exactly because “links depend on them”). `%` is mostly harmless (only `%XX` hex pairs get decoded) – reserve it too or accept.
    - **B:** percent-encode link destinations. Correct, but uglier links and contradicts the current decision.
    - Plus: escape `[` `]` `\` in labels (one helper, in Links).

🤠 Escape labels. `?` reserved character.

❓ Can we have the fragment/hash outside like this `[x](<path>#hash)`? If not, what happens in that case?  
❓ Does anyone really handle fragment/hash (ex: GitHub, VS Code, Obsidian) – meaning linking to that part of the document? If not, can't we just use `[x](<path>#hash)` even if it's not 100% syntactically correct?

🧞‍♂️ **Escaped labels and `?` reserved:** applied in `specs.md`.

🧞‍♂️ **`[x](<path>#hash)`:** not possible. When a link destination starts with `<`, it must end with `>`. Anything after it breaks the link, and GitHub and VS Code show the whole thing as plain text. But the fragment can go **inside** the brackets: `[x](<Van Build/Wiring.md#abc>)` – valid, works everywhere. The problem I raised was only about `#` **in file names**. With a page titled `C# tips`, the link `<C# tips.md>` is read as file `C` + anchor ` tips.md` → broken.

🤠 I was thinking about doing this: `[x](<C# tips.md>#abc)` – OK, not possible.

🧞‍♂️ **Do tools follow fragments?** Yes – GitHub, VS Code and Obsidian jump to a heading when the fragment matches its name (`#my-heading`). But Notion’s fragments are **block IDs** (`#1f3a…`), not heading names, so they never go anywhere locally. They only tell a reader “this link points to a specific block”. Harmless → I’d keep them as they are.

🤠 We can't change the fragments from block ID to heading name because the block can be a paragraph, image, etc. So for them to work, we would have to create something `<a id="1f3a…" ></a>` before the block, right? As we don't want to do that for all blocks, we have to know whether a block is linked to. Is that something we want to do? 🤔 If not, what's the point in keeping the fragments?
🧞‍♂️ Right, an anchor before the block would be needed. Knowing which blocks are linked is easy (the tool sees all links). The blocker is elsewhere: **the Markdown doesn’t contain block IDs** for ordinary blocks (paragraphs, images…) – as far as Notion’s docs show, to confirm on a real response – so the tool can’t find where to put the anchor without the block API – one extra call per block. Not worth it.

🧞‍♂️ **Point of keeping them: almost none.** They only say “this link targeted a specific spot”, which neither you nor an LLM can find locally.

➡️ Your call: drop Notion block fragments (the link points to the page)? Recommended – cleaner links, one rule less. Trade-off: that “specific spot” info is lost (still visible in Notion).

➡️ Your call: reserve `#` too (removed from names, like `?`)? Recommended – otherwise any title containing a lone `#` (`C#`, `Plan #`) produces a broken link.

❓ Can we replace `#` with another character like `#️⃣` or `⌗`? 🤔 False good idea? Will that happen often? If not often, is that actually better or worse – as we won't think about that?
🧞‍♂️ **False good idea**, I think:

- Searching your files for “C#” won’t find `C⌗ tips.md` – you’d have to remember the trick.
- `#️⃣` is an emoji made of 3 characters; it displays inconsistently in terminals and editors.
- Rare in titles anyway – and the file name is only a path: the exact title (`C# tips`) stays in the front matter and the `# Title` heading inside the file.

➡️ Your call: reserve `#` and **remove** it (`C# tips` → `C tips.md`), like `?`. Recommended.


### 3. `last_run` in the committed state → a commit every day and guaranteed conflicts – Major

- `last_run` (start/end/duration/status) changes on every run, so “if the tool’s paths changed → commit” is always true: one noise commit per day even when Notion didn’t change. Bad for the secondary goal (readable history).
- It’s also what makes any local + Actions run on the same day conflict (see 4).
- Nothing reads it: resume uses `full_run.started`, incremental needs nothing. Mode/partial/counts are already in the commit message and step summary → it duplicates them (DRY).
- **Recommendation:** drop `last_run` from the state. Trade-off: no “last run” info in the file itself – `git log -1` gives it.

❓ Can we find the start time in Git logs? I guess not.  
❓ Are the details (start, end, duration) actually useful? Only for full run. For incremental and specific pages, they have no real meaning.  
❓ Make this info a CLI command?

🧞‍♂️ **Start time in Git?** No. Git only records the commit time, i.e. the end of the run.

🧞‍♂️ **Useful?** Agreed: only the duration of a full run matters, to size the time budget. For other runs it’s noise.


🧞‍♂️ **CLI command?** Not needed – the duration is already visible in two places: the end-of-run summary (terminal, and GitHub’s run page shows each run’s duration), and it can go in the commit message: `Notion export (full): 12 added, 3 updated, 0 moved, 1 deleted – 01:42:10`.

➡️ Your call: drop `last_run` from the state and add the duration to the commit message?

🤠 I was thinking: "We could just log some stats. Full runs only? Just start/end, or also num added/moved/deleted/…?" Then saw that we can write that in the commit message. 🤔 What's cleaner? KISS: Will be do something with logs now? No. If we need later, can we retrieve that from Git? Yes. So let's do it in commit messages. Right?
🧞‍♂️ Right. Applied: `last_run` removed from the state; the commit message now carries the tool release, mode, counts and duration – the commit history is the run log.


### 4. Local repo gets stuck after a rebase conflict – Major

- Spec: conflict on push → “keep the commit local, exit 1”; next run: “a local commit left unpushed is replayed on top of the remote”; on conflict → refuse to run. → Locally, every following run refuses until Pascal resolves a `.state.json` conflict by hand. (In Actions the runner is discarded, so it self-heals.)
- `.state.json` conflicts are likely whenever both sides refetched anything (`fetched_at`, `path`, suffixes…), even without `last_run`.
- The data repo’s tool paths are **derived** data: losing a local export commit only costs API calls.
- **Recommendation:** on a conflict limited to tool paths, discard the local export commit (`git reset --hard @{upstream}` scoped to that commit) and continue from the remote; refuse only if the conflict touches other files. Trade-off: a local run’s work is thrown away and redone by the next run.

🤠 I would like to completely review Git aspects. I'm the only user and the data repo is not supposed to be modified manually – so it should never happen, so we can handle special problematic cases knowing that it will be at worst very rare. Please start fresh, summarize the normal use cases, then just list the problematic ones (no handling process yet).

🧞‍♂️ Done – see **Git Review** at the end of this file.


### 5. Auto commit + push contradicts “review the Git diff” – Major

- Setup 6.1-6.2: run on a subtree, then “Review the Git diff” – but the run already committed **and pushed**. Same in Testing (“Manual end-to-end … review the Git diff”).
- `CLAUDE.md` dev command `uv run notion-mirror` also pushes. With an unreleased `render`/`fetch`/`state` bump in the working copy, it pushes a state that the pinned Action then refuses (“older tool → refuse”) → scheduled runs fail until a release + Dependabot merge.
- Options:
    - **A (recommended, no new flag):** Setup step 6, Testing and the `CLAUDE.md` dev command use `--no-git`. Optionally the tool refuses to push from a non-release version (e.g. `0.0.0.dev`/dirty) – one check.
    - **B:** local default = commit, no push. Adds a behavior difference between local and Actions (spec wants one code path).

🤠 We'll see within or after the Git aspects full review.


### 6. Scoped `--full` + checkpointing silently becomes a whole-workspace full run – Major

- `notion-mirror --full <PAGE>` interrupted → `full_run.started` is set, but the scope isn’t stored. Next scheduled (unscoped) run “continues the full run first”: everything with `fetched_at < started` is re-fetched → whole workspace.
- Also: “items with `fetched_at >= full_run.started` are skipped” – an item edited **after** it was fetched by a multi-day full run is skipped until the full run ends (delay, not loss).
- Options: store `full_run.scope` (list of IDs, empty = all) and only continue when the current run’s scope covers it; **or (KISS)** don’t checkpoint scoped full runs – a scoped full run is small by nature. Plus: “skipped **unless changed** (incremental rule)”.

❓ "Multi-day full run"? Is that really possible? Isn't that a too extreme case that has in practice no chances to ever occur?

🧞‍♂️ **You’re right, extreme.** Rough numbers: 2.5 requests/s × 100 min ≈ 15,000 requests per run. A page costs 1-2 requests (more for very long pages). So one run handles roughly 7,000+ pages. A full run only spreads over several days on a much bigger workspace (or the very first export of one). → I drop the “skipped unless changed” refinement.

The scope problem is real, though, and can happen to you: you run `notion-mirror --full <page>` locally and press Ctrl-C. The next scheduled run then re-fetches the **whole** workspace.

➡️ Your call – simplest fix: a full run limited to some pages (`--full <page>`) doesn’t record `full_run`. If it’s interrupted, you just run it again (it’s small by nature).

🤠 OK.

🧞‍♂️ Applied.


### 7. Database vs data source model is undefined – Major (blocks implementation)

- Since 2025-09-03, database = container, data source = schema + rows. Search returns **data sources** (parent = `database_id`), rows have `data_source_id` parents, views are listed by `database_id`, `<database>` tags carry both URLs.
- Enumeration only handles `workspace`, `block_id`, `data_source_id` parents – no `database_id` hop (data source → Retrieve database → its page/block parent, title, inline flag).
- State `type` lists both `database` and `data_source`, but the layout has a single “Database” item. Which title names the files (database or data source title – they can differ)? Which ID is the state key?
- “A DB is re-processed if its schema changed”: how is a schema change detected (data source `last_edited_time`?) – not marked **To verify**.
- **Recommendation:** one sentence: “single-source DB = one item, keyed by data source ID, named by database title, parent = database’s parent”, add the `database_id` hop to step 2, and mark schema-change detection **To verify**.

🤠 OK. Can you directly verify schema-change detection?

🧞‍♂️ **Applied** in `specs.md`: one DB = one item, keyed by data source ID, named by the database title, its parent = the database’s parent.

🧞‍♂️ **Direct check: not possible from here.** No Notion integration token exists yet (none in `~/dev/notion-mirror`, and the data repo is outside the folder I may use). The docs don’t say what updates a data source’s `last_edited_time` either.

🧞‍♂️ **Better: we don’t need it.** Search already returns the **full schema** of each data source (Notion’s 2026-12-01 upgrade guide: “Search results that are data sources keep their full schema”). The tool can compare that schema with the cached one: exact, no extra API call, no reliance on undocumented behavior.

➡️ Your call: detect schema changes by comparing Search’s schema with the cache?

🤠 OK.

🧞‍♂️ Applied.


### 8. Link labels go stale on renames – Major

- Rendering from cache reuses the tag’s label: `<page url>Old</page>` → `[Old](<New.md>)` after a rename (paths come from state, labels from cache). Same for mentions that carry a label. Notion itself always shows the current title.
- **Recommendation:** for page/DB tags and mentions of exported items, label = current title from state (state already stores `title`). One rule, fixes the Known Limitation about mentioned page titles too.


🤠 OK… but isn't that a cache problem? Shouldn't the cache be updated to have the new label?

🧞‍♂️ **Not really a cache problem.** The cache holds exactly what Notion returned for page A when A was fetched. Renaming page B doesn’t change A in Notion (A’s `last_edited_time` stays the same), so the tool has no reason to fetch A again – and A’s cache is still correct.

To “update the cache”, the tool would have to re-fetch every page linking to B each time B is renamed: more API calls, for the same result as using B’s current title, which the tool already knows (state). Notion does the same: a link always shows the linked page’s current title.

➡️ Your call: OK to apply (label = current title from the state)?

🤠 OK, we talked about this and it's already in the specs.


## Design Gaps

### 9. Conversions need a Notion-Markdown transformer – strategy unspecified

- Toggle → bullet (re-indent children), toggle heading → heading, color → `<span>`, “2 blank lines before headings”, unknown-block splicing with indentation: all must skip fenced code blocks and understand nested tag/indent structure.
- This is the biggest implementation risk and the spec doesn’t say how: line-based state machine (fence-aware) vs. a real parser.
- **Recommendation:** state it – line-based, code-fence aware, golden-file tested; anything not recognized passes through unchanged. Honest note: toggle → bullet is the only conversion that needs structural rewriting; everything else is local.

❓ Does "state it" solved the problem? What's best, real parser or line-based? Why don't we use the best option?

🧞‍♂️ Fair – “state it” only records a decision, it doesn’t make it. The two options:

- **Full parser:** read the whole Markdown into a tree (blocks and their children), change the tree, write Markdown back.
    - No parser exists for Notion-flavored Markdown (custom tags `<callout>`, `<columns>`, `<toggle>`…). Generic ones (e.g. [markdown-it-py](https://github.com/executablebooks/markdown-it-py)) don’t know these tags.
    - Writing Markdown back from a tree reformats **everything** (spacing, list markers, escaping) → noisy diffs, and risk of changing content we never meant to touch.
    - So “real parser” = writing our own parser + writer for Notion’s Markdown. Big, and every construct we don’t know is a risk.
- **Line-based:** read line by line, keep track of only what matters (inside a code block? indentation level? inside a `<toggle>`?), transform the few things we convert, copy every other line unchanged.

**Best here: line-based** (➡️ your call). We change about 4 things and must keep everything else exactly as Notion wrote it. A parser wins when you transform most of a document, not a few spots.

🤠 OK for line-based. (especially true also because there's no official parser)
🧞‍♂️ Applied (Conversions – Approach).

⚠️ **Real open question found while checking:** Notion’s docs only describe **toggle headings** (`<toggle heading="h2">`). **Plain toggle lists aren’t documented**, nor how children of list items are indented. We don’t know yet what we’ll be converting → first thing to check with a real API response, before writing the converter. Added as **To verify** in `specs.md`.

🤠 I guess there will be a `</toggle>` but OK, to verify.


### 10. TSV: reimplementing Notion’s sort is hidden complexity

- “Sorted by the first view’s `sorts`” means reproducing Notion semantics: select/status by option/group order (not alphabetical), people, relations, rollups, formulas, empty-value placement. Views without sorts use manual order, which the fallback (by title) doesn’t match.
- Also unspecified: where row properties come from (Retrieve page per row? cached page objects?).
- **Recommendation:** build the TSV from **one** Query a data source call set: `sorts` = first view’s sorts, `filter_properties` = all properties, no filter. Notion sorts for you, all properties in 100-row pages. Trade-off: 1 query per 100 rows of each re-processed DB, even if rows are cached. Must still handle > 25 references.

🤠 OK.


### 11. API call plan: Retrieve page is probably redundant

- For plain pages, Search already returns title, icon, cover, url, timestamps (only properties are cut since 2026-12-01). For rows, the data source query of 10 returns all properties.
- → Content = markdown endpoint only; roughly halves calls on full runs. **To verify** that Search returns `icon`/`cover`.

🤠 I don't understand what you're saying. Please in another way.

🧞‍♂️ For each page, the tool needs two things:

1. its **metadata**: title, icon, cover, dates (+ properties for DB rows);
2. its **content**: the Markdown.

The spec doesn’t say where the metadata comes from. The obvious way is “Retrieve a page”: 1 API call per page, + 1 call for the Markdown = **2 calls per page**.

But the tool already has the metadata:

- **Normal pages:** each run starts with Search, which lists every page **with** title, icon, cover and dates (100 pages per call).
- **DB rows:** finding 10 (agreed) queries each DB for all its rows **with** all properties (100 rows per call).

So only **1 call per page** (the Markdown) instead of 2 → a full run takes about half the time. To verify: that Search really returns icon and cover (it should – only properties are trimmed).

➡️ Your call: OK?

🤠 OK. (Of course, if we've everything we need from the Search, no need to make a separate API call to get the same information.)
🧞‍♂️ Applied (Incremental Algorithm – API calls per item), with a **To verify** that Search returns icon and cover.


### 12. Deletions trust Search absence

- Search lag (already a **To verify**) → a page missing for one run is deleted, then re-added next run: churn in history, the guard won’t catch < 10 items.
- **Recommendation:** before deleting, confirm with Retrieve page (404 or `in_trash`). One call per deletion – rare and cheap.

🤠 OK.


### 13. Moves/deletions phase isn’t checkpointed

- Checkpoints only “during the fetch phase”. Crash after moving files but before saving state → state paths point to files that no longer exist.
- **Recommendation:** save state right after step 4, and make moves tolerant (source missing + target present = done).

🤠 OK.


### 14. Change rule assumes synced clocks

- `fetched_at` is local time, `last_edited_time` Notion’s. A local clock ahead by 30 s can miss an edit made right after the fetch, until the monthly full run.
- **Recommendation:** take `fetched_at` from the API’s `Date` response header of a request made just before the content request, or subtract a 1-minute margin (cost: a few extra refetches).

🤠 Take from the response header. Practically, there will never be a huge difference between Notion, GitHub and my local computer – as we all use time servers.


### 15. Formulas, rollups and relations go stale

- They change without the row’s `last_edited_time` (`now()`, related rows edited). Not listed in Known Limitations – add “formula/rollup values refresh when the row or DB is re-processed, at the latest on the full run”.

🤠 OK.


### 16. TSV metadata columns can clash with property names

- `icon`, `file`, `notion_id`, `created`, `updated` vs. a property named `File` or `created`. Front matter solved exactly this with `_notion`.
- **Recommendation:** same convention – `_icon`, `_file`, `_id`, `_created`, `_updated` (or `_notion_*`).


🤠 OK for `_` prefix.


## Over-Engineering Candidates (KISS)

17. **`.views.yaml`:** raw view JSON (property IDs, no names) isn’t readable by Pascal or an LLM, refreshes only when the DB re-processes, and costs 1 + N calls per DB. Option: drop until a need appears (the first view is still used for TSV order). Trade-off: view config isn’t backed up.
    - 🤠 OK.
18. **Full-mode content cross-walk:** a second enumeration method + discrepancy report, before knowing whether Search is reliable. Option: implement only if the “Search exhaustive” **To verify** fails. Parsing `<page>` tags during a full run is nearly free; the extra data source queries aren’t.
    - 🤠 OK.
19. **`block_parents` in the committed state:** a cache in a committed file (noise in diffs, never pruned). Option: move it to `.cache/` – a miss costs one Retrieve block.
    - 🤠 OK.


## Nits

20. Commit with a pathspec (`git commit -- pages files .state.json`), otherwise anything Pascal had staged elsewhere in the data repo gets committed too.
    - 🤠 OK.
21. Input names: workflow `force_delete` vs action `force-delete`, `max-duration`. Pick one style.
    - 🤠 Dash.
22. State key `pages` holds rows and DBs too → `items`.
    - 🤠 OK.
23. Flag combinations undefined: `--render-only` with `--full`, `--dry-run`, `--max-duration`, `PAGE` → list which are usage errors (exit 2).
    - 🤠 It's not clear whether you're asking me to tell you which combinations should produce an error or to do it. Please do what you think is right.
    - 🧞‍♂️ Applied: `--render-only` makes no API calls, so it can’t be combined with `--full`, `--force-delete` or `--max-duration` (usage error). Every other combination is valid.
24. `--render-only` after raising `files.max_size_mb`: files never downloaded need fresh URLs (API) → say “reported, not downloaded”.
    - 🤠 Not clear. What do you mean by "need fresh URLs"?
    - 🧞‍♂️ Links to files hosted by Notion are temporary: each one carries a signature valid ≈ 1 hour. The cache keeps the Markdown as fetched, so its file links expire after an hour. Example: a 120 MB video was skipped (over the limit). You raise the limit to 200 and run `--render-only`. To download the video, the tool needs a working link – the cached one has expired, and only a new API call gives a new one, which `--render-only` doesn’t do. So the tool just reports “not downloaded, run a normal export”. Applied in `specs.md`.
    - 🤠 OK, it's an expiring link for security reasons.
25. Meeting notes: “not exported” but “placeholder kept as-is” – reword to “transcripts not exported”.
    - 🤠 OK.
26. State missing but `pages/` not empty → full run leaves orphans. Warn (or refuse) instead of silently adding.
    - 🤠 Why would `pages/` be not empty without state? 🤔 Refuse.
    - 🧞‍♂️ Only by accident: state file deleted by hand, or `pages/` copied from elsewhere. Applied: refuse.
    - 🤠 Refuse and provide insight message like you explained "state file deleted or new install so `pages/` must be empty".
    - 🧞‍♂️ Applied, with the message in the spec.
27. Python: “latest supported by GitHub runners” must become a concrete `.python-version` + `requires-python` at implementation.
    - 🤠 OK… in the data repo, right?
    - 🧞‍♂️ No, in the **tool** repo (`.python-version` + `requires-python` in `pyproject.toml`). The data repo has no Python: the action installs the tool, and `uv` picks the Python version from the tool’s files. Nothing to do in the data repo.
    - 🤠 OK, we're anyway tight to GitHub so this is about keeping the tool repo up-to-date with GitHub. That said, if the tool runs locally, we should be able to use any Python version (as far as it allows to run the code). So for me it's an installation problem – on GitHub or locally… or on a VPS or anywhere.
    - 🧞‍♂️ Agreed, applied: `requires-python` = the oldest version the code supports; any compatible version works anywhere; `.python-version` only for development (latest stable).
28. Files > `max_size_mb`: check `Content-Length` before downloading, not “before committing”.
    - 🤠 OK.


## Git Review

Fresh start, as asked (🤠 on finding 4): normal use cases first, then the problem cases – no handling yet.

**Who writes to the data repo:**

- The tool: on GitHub (scheduled or manual runs) and on your Mac (normal runs, and development runs from the tool’s working copy).
- You, by hand: `settings.yaml`, the workflow file – rarely. Never `pages/`, `files/`, `.state.json`.
- Dependabot: a PR bumping the action version, merged by you on GitHub.

**Useful fact for later:** everything the tool writes (`pages/`, `files/`, `.state.json`) can always be regenerated from Notion. Losing a tool commit only costs API calls and time, never data.


### Normal Use Cases

1. **Scheduled run on GitHub** (daily incremental, monthly full): fresh checkout of the latest commit → export → commit → push. Nothing else is writing at the same time.
2. **Manual run on GitHub** (“Run workflow”, optionally with pages, full, force-delete): same as 1.
3. **Partial run** (time budget reached): commit and push what’s done; the next run continues. Same Git steps as 1.
4. **Normal run on your Mac:** your clone is usually behind (GitHub pushes daily) → pull first, export, commit, push.
    - 🤠 OK, this is a side note: We should create a cron on my computer that Git pulls when I first open my laptop and have an Internet connection (waiting a bit till the connecion is established). Assuming that the GitHub Action runs during the night.
5. **Config change:** you edit `settings.yaml` or the workflow, commit, push – or merge a Dependabot PR on GitHub. Doesn’t touch the tool’s files.
6. **First export / trying the tool:** you want to look at the result **before** it’s committed and pushed.
    - 🤠 We should create special Pages in Notion for that initial step. With sub-pages, a database with rows, links & mentions, toggle headings & lists, etc. FYI, I already created something like that — must be reviewed for this. Everything should be reverted to virgin state before the first real export. Executed in special branch?
7. **Development run:** the tool’s working copy (unreleased code) run against your real data, to test a change. Its output shouldn’t be pushed as is.
    - ❓ Executed in a branch?

→ Cases 1-5 want “commit + push automatically”. Cases 6 and 7 don’t.


### Problem Cases

All rare, given you’re the only user and nobody edits the tool’s files.

- **A. Leftover output:** a previous local run was interrupted (Ctrl-C, crash) before committing, or ran with `--no-git` → uncommitted changes in `pages/`, `files/`, `.state.json`.
- **B. Unpushed commit:** a previous local run committed but couldn’t push (offline, GitHub down, push rejected).
- **C. Overlapping runs:** a local run and a GitHub run happen at the same time (or the local run starts before the GitHub one pushed). Both changed `.state.json` and some pages → the second push is rejected, and replaying one run on top of the other conflicts.
    - ❓ Would it help to have a "running" state – preventing running at the same time on GitHub and locally? Can we have a state shared via Git without poluting the commits? Using stashes maybe? Or should GitHub, local, any runs work in a branch, rebased on success?
- **D. Your own edits pending:** uncommitted or staged changes in other files (e.g. `settings.yaml`) when you start a local run.
- **E. Unusual repo state:** another branch checked out, detached HEAD, or a rebase/merge left unfinished.
- **F. Dev run pushed:** a development run (case 7) with a bumped format version pushes its state → GitHub’s pinned tool is now “older than the state” and refuses to run until a release + Dependabot merge.
- **G. No remote / offline:** pull and push impossible.
- **H. GitHub run killed** (job timeout) before committing → that run’s work is lost and redone next time.
- **I. Push refused for access reasons:** local SSH key/credentials missing, or the workflow lacks `contents: write`.
- **J. File too big for GitHub** (> 100 MiB) → every push rejected. Already prevented by `files.max_size_mb`.
- **K. Manual edit in the tool’s files** (shouldn’t happen): overwritten the next time that page changes.

➡️ Next step, once you’ve read this: I propose the handling for each case (keeping it minimal), then rewrite the spec’s Git section.

🤠 Please do that in `git-<???>.md` – review, analysis, workflow, …?
🧞‍♂️ Done: `git-workflow.md` – also answers your questions above (branch for tests, lock, pull on wake).
