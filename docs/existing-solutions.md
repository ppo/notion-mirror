# Existing Notion Export Solutions – Build, Fork or Adopt

Research from 19 Dec 2026, comparing `docs/specs.md` with existing tools. Star counts and dates come from GitHub on that day.


## Recommendation

**Build** – but treat [autentisitet/notion-github-sync](https://github.com/autentisitet/notion-github-sync) as a reference implementation, not a fork base.

- **The gap is real.** No existing tool meets more than 4 of the spec’s 7 key requirements (see Comparison). Most official-API exporters still convert block JSON to Markdown themselves, which is lossy: colors dropped, toggles turned into `<details>`. Only 2 tools use Notion’s Markdown endpoint, and neither writes the layout the spec wants.
- **The hard part is now Notion’s job.** With `GET /v1/pages/:id/markdown` (v2 by default on `2026-12-01`), what’s left to build is glue: enumeration, naming, links, state, TSV, Action. That glue is exactly the opinionated, Pascal-specific part no tool shares.
- **Fork: no.** The closest tool (notion-github-sync, created 15 Dec 2026, 0 stars, 1 author) differs on nearly every spec decision: ID-based paths with one folder + `index.md` per page, databases as `records.json`, a single root page, change detection by `last_edited_time` equality (the same-minute bug the spec fixes), no commit step. Forking means rewriting most of it and inheriting someone else’s architecture.
- **Borrow from it:** its raw cache with `--render-only`, its “incomplete run = no pruning, no push” rule and its `<unknown>` tag expansion confirm the spec’s design. Read its code when checking the spec’s “To verify” items.
- **Adopt now, zero code:** only with cookies ([upleveled/notion-backup](https://github.com/upleveled/notion-backup)) or a third party ([NotionGitBackup](https://www.notiongitbackup.com/)). Neither gives Claude-optimized output → not recommended.


## Requirements Used for Scoring

1. Official API (no cookie/`token_v2`).
2. Markdown endpoint v2 (`Notion-Version: 2026-12-01`).
3. Incremental fetching (unchanged pages skipped on the API side, not only on write).
4. Scheduled GitHub Actions run that commits.
5. Markdown + a tabular file (TSV/CSV) per database.
6. Stable, readable paths without Notion IDs.
7. LLM-friendly output: colors kept, toggles flattened, relative links, front matter.


## Comparison

The best existing tools meet 4 of 7; none combines the Markdown endpoint with readable paths and TSV.

| Tool                                                                                                                                                                                                                                         | Kind                          | Content source                          | Incremental                                                    | Actions                                              | Databases                           | Paths                                                    | Status                                               | Meets |
| -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------- | --------------------------------------- | -------------------------------------------------------------- | ---------------------------------------------------- | ----------------------------------- | -------------------------------------------------------- | ---------------------------------------------------- | ----- |
| Planned tool (`docs/specs.md`)                                                                                                                                                                                                               | Python CLI + composite action | Markdown endpoint v2                    | Yes, minute-safe rule                                          | Yes, commits + continuation                          | `.md` rows + `.tsv` + `.views.yaml` | `Title.md` + `Title/`                                    | Spec only                                            | 7     |
| [notion-github-sync](https://github.com/autentisitet/notion-github-sync)                                                                                                                                                                     | Python/uv CLI                 | Markdown endpoint v2 (`2026-03-11`)     | Yes, `last_edited_time` equality                               | No – scripts never commit                            | `records.json`                      | ID folders by default, title option; `index.md` per page | Created 15 Dec 2026, 0 ★                             | 3-4   |
| [vaultweave](https://github.com/joksure/vaultweave)                                                                                                                                                                                          | TypeScript CLI                | Block API                               | No – re-reads the whole workspace, only writes are incremental | Yes, template                                        | `.csv` + `.json`                    | Readable                                                 | Early development, not on npm, 1 ★                   | 4     |
| [notion-mirror](https://github.com/Aayush-Gangwar/notion-mirror)                                                                                                                                                                             | Python CLI                    | Block API                               | Yes                                                            | Yes, manual by default                               | Rows not exported                   | Title folders + `index.md`                               | No tests, 0 ★; colors dropped, toggles → `<details>` | 4     |
| [notoma](https://github.com/natikgadzhi/notoma)                                                                                                                                                                                              | Go CLI                        | Block API                               | Yes                                                            | No                                                   | Obsidian Bases (`.base`)            | Obsidian vault                                           | 63 ★                                                 | 3     |
| [Obsidian Importer](https://github.com/obsidianmd/obsidian-importer) ([Notion API mode](https://obsidian.md/help/import/notion))                                                                                                             | Obsidian plugin               | Official API                            | No – one-shot import                                           | No – GUI only                                        | Obsidian Bases                      | `Title.md` or `Title/Title.md`                           | 1,965 ★; new, “edge cases may appear”                | 2     |
| [notion-to-md](https://github.com/souvikinator/notion-to-md)                                                                                                                                                                                 | JS library                    | Block API                               | No                                                             | No                                                   | No                                  | –                                                        | 1,740 ★; v4 still `4.0.0-alpha.7`                    | 1     |
| [notion2md](https://github.com/echo724/notion2md)                                                                                                                                                                                            | Python library/CLI            | Block API                               | No                                                             | No                                                   | No                                  | Single page                                              | 760 ★, v2.9.1; child pages still on its to-do list   | 1     |
| [notion4ever](https://github.com/MerkulovDaniil/notion4ever)                                                                                                                                                                                 | Python static site generator  | Block API                               | No                                                             | Yes                                                  | Rendered as lists                   | Site URLs                                                | 180 ★                                                | 2     |
| [LocalNotion](https://github.com/HermanSchoenfeld/LocalNotion)                                                                                                                                                                               | C# CLI                        | Official API objects                    | Yes, polling                                                   | Docker/cron                                          | Downloaded, HTML-rendered           | HTML site                                                | 12 ★, GPL-3.0, HTML-first                            | 2     |
| [notion-cli-agent](https://github.com/Balneario-de-Cofrentes/notion-cli-agent)                                                                                                                                                               | TypeScript CLI                | Markdown endpoint (single pages)        | No                                                             | No                                                   | Per-database export                 | Obsidian                                                 | 92 ★; Swiss-army CLI, not a mirror                   | 2     |
| [upleveled/notion-backup](https://github.com/upleveled/notion-backup)                                                                                                                                                                        | Actions template              | `token_v2` cookie + Notion’s web export | No                                                             | Yes                                                  | Notion’s CSV                        | Notion ZIP names                                         | 82 ★, active                                         | 2     |
| [darobin](https://github.com/darobin/notion-backup), [jckleiner](https://github.com/jckleiner/notion-backup), [yannbolliger](https://github.com/yannbolliger/notion-exporter), [LoneKingCode](https://github.com/LoneKingCode/notion-backup) | CLIs                          | Cookie or password + web export         | No                                                             | Varies                                               | Notion’s CSV                        | Notion ZIP names                                         | darobin idle since Oct 2024, jckleiner archived      | 1-2   |
| [Notion’s built-in export](https://www.notion.com/help/back-up-your-data)                                                                                                                                                                    | Manual ZIP                    | Notion web app                          | No                                                             | No – no scheduling (“Not at the moment”)             | CSV                                 | ZIP names                                                | Unchanged                                            | 1     |
| [NotionGitBackup](https://www.notiongitbackup.com/)                                                                                                                                                                                          | SaaS                          | OAuth                                   | Unknown                                                        | Pushes to your GitHub repo                           | `.json`                             | Unknown                                                  | Launched early 2026, pricing not public              | 2     |
| [Notion Backups](https://notionbackups.com/)                                                                                                                                                                                                 | SaaS                          | Official API                            | Unknown                                                        | No GitHub destination (Drive, Dropbox, S3, B2, SFTP) | JSON + Markdown                     | Unknown                                                  | $6-89/month, asks read + write by default            | 1     |

Not an export but relevant: [Notion’s hosted MCP server](https://developers.notion.com/guides/mcp/get-started-with-mcp) lets Claude read Notion live (see Caveats).


## Earlier Rejections, Rechecked

Two of the three rejections from `kickoff-handoff.md` still hold as written; the SaaS one holds, but for different reasons.

| Earlier rejection                                                                 | Current facts                                                                                                                                                                                                                                                                                  | Verdict                                      |
| --------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------- |
| Cookie/`token_v2` tools: unofficial, cookie expires, lossy Markdown, IDs in names | All 5 tools still automate Notion’s web export with a cookie (LoneKingCode also takes a password). Only upleveled is actively maintained. Output is Notion’s ZIP → names still need a separate “enhancer” to strip IDs.                                                                        | Holds                                        |
| SaaS (NotionGitBackup): third-party access, unclear pricing/scoping               | NotionGitBackup now uses OAuth (no cookies) and pushes Markdown + JSON to your own private repo. Pricing still not public. A third party still holds read access to everything, with no control over naming, TSV or LLM-oriented conversions. Notion Backups has no GitHub destination at all. | Holds, for access and output-control reasons |
| HTML export: noisy diffs                                                          | Unchanged. Notion’s full-workspace PDF export is being removed (by 31 Aug 2026) – built-in options are shrinking, not growing.                                                                                                                                                                 | Holds                                        |

Facts behind the spec’s key enabler, checked against Notion’s docs:

- Markdown read endpoint launched 26 Feb 2026, opened to internal integrations on 2 Mar 2026; Notion-flavored Markdown (v2) arrived as a preview on 30 Sep 2026.
- On `Notion-Version: 2026-12-01`, v2 is the default and `markdown_version=v1` returns 400. Search and data source queries return only the title unless `filter_properties` is passed. Both match the spec.
- Notion still offers no scheduled backups (help page: “Not at the moment”).


## Caveats

Scope is a bigger risk than feasibility.

- **Live access via MCP is not a substitute.** Notion’s MCP server lets Claude search and fetch pages on demand, but it consumes a lot of credits, and every question pays again for the same pages. A local corpus is fetched once per change, then read for free: grep and full context across everything in Claude Code, offline reading, Git history as a backup. This strengthens the case for building.
- **The spec is heavy for one user.** At 2.5 requests/second, a run makes about 9,000 calls an hour, and a full run costs roughly 1-2 calls per page. A workspace well under 5,000 pages fits in one Actions run. Count your pages first: if that holds, continuation dispatch and full-run resume can wait for a later version, and so can `.views.yaml`.
- **Don’t build it for adoption.** 3 new exporters appeared between Sep and Dec 2026, each with 0-1 stars. Build it for yourself; open sourcing is a bonus.
- **Markdown v2 is young.** It went from preview (30 Sep 2026) to default (`2026-12-01`) in 2 months. Expect quirks – that’s what the spec’s “To verify” list and block API fallback are for.
- **Size of the job:** notion-github-sync’s main engine file alone is 1,883 lines. Expect a few thousand lines including tests.


## Sources

Tool repos are linked in the Comparison table.

- [Notion API: Retrieve a page as markdown](https://developers.notion.com/reference/retrieve-page-markdown)
- [Notion API: Upgrade guide 2026-12-01](https://developers.notion.com/guides/get-started/upgrade-guide-2026-12-01)
- [Notion API changelog](https://developers.notion.com/page/changelog)
- [Notion Help: Back up your data](https://www.notion.com/help/back-up-your-data)
- [Notion MCP: Get started](https://developers.notion.com/guides/mcp/get-started-with-mcp)
- [Obsidian Help: Import from Notion](https://obsidian.md/help/import/notion)
- [NotionGitBackup on Product Hunt](https://www.producthunt.com/products/notiongitbackup)
- [Notion Backups pricing page](https://notionbackups-static.pages.dev/)
- [Narrowcast: Notion backup to Markdown, 5 ways](https://narrowcast.dev/blog/notion-backup-to-markdown/) (16 May 2026)
- [notion-to-md v4 docs](https://notion-to-md.pages.dev/docs/v4)
