# Notion – Concepts and API

What the tool needs to know about Notion: terminology, and API facts from Notion's docs (as of Dec 2026). What the tool does with it: `specs.md`.


## Concepts

- **Page:** a title, an icon, a cover, and content. Pages can contain other pages.
- **Block:** any piece of content in a page (paragraph, heading, image, toggle…). Sub-pages and databases appear as blocks in their parent page.
- **Database:** a container, shown inline in a page or as a full page. It has a title, description, icon, cover, one or more data sources, and views. No rows or properties of its own.
- **Data source:** a table inside a database: the **schema** (its properties = columns) and the **rows**. Almost every database has exactly one.
- **Row:** a row **is** a page, whose parent is a data source. On top of normal page content, it has a value for each property of the schema.
- **Property:** a column. Its value is typed in, or computed by Notion (formula, rollup) – the API returns the computed value; the formula itself is in the schema.
- **View:** a saved way to display a data source (table, board…): visible columns, filters, sorts.
- **Linked database:** a view of a data source that belongs to another database. The API returns it like a database, with its own ID. But the `parent` of its data source is the original database.
- **Integration** (or connection): the API access of the tool. It only sees the pages shared with it, and their sub-pages.

```
Page “Projects”
└── Database “Tasks”                 title, description, icon, views
    └── Data source                  schema: Name, Status, Due…
        ├── Row “Fix the roof”       = a page: property values + content
        └── Row “Buy Sikaflex”
```


### Database ID vs Data Source ID

Two different IDs. The URL of a database contains the **database** ID, also in links and mentions; rows and queries use the **data source** ID. Each can be found from the other: a database lists its `data_sources`, a data source has its `database_id` as parent.


### Trash and Archive

- **Trash:** deleted pages, `in_trash: true`. Search can list them (`filter.in_trash`), but as unreliably as the rest (see Search) – Retrieve a page is the sure way. A page no longer shared with the integration isn't in the trash: it returns 404, like a page that never existed.
- **Archive:** separate from the trash, `is_archived: true`. Only on Business and Enterprise plans, in beta (Dec 2026).
    - Archiving a page also archives its sub-pages. Links to them still work.
    - Query a data source skips archived pages by default (`archive_status: active`).
    - Not tested, only read in Notion's docs.


## API

### Versions

Three distinct versions – all required:

- `https://api.notion.com/v1` – the API's major version (URL path, never changed).
- Header `Notion-Version: 2026-12-01` – dated API revision.
- `markdown_version=v2` – Markdown syntax (Notion-flavored Markdown). **Always send it explicitly.** v1 is deprecated and rejected on `2026-12-01`.

Official API only – no cookie/`token_v2` tools, no built-in export ZIP.


### Limits and Errors

- **Rate limits:** 180 req/min (≈ 3/s) per connection on non-Business plans; data source queries have a separate ≈ 3 req/s limit; there's also a shared per-workspace limit. No documented daily/monthly quota.
- **Retries:** 429 `rate_limited` and 529 `service_overload` → wait `Retry-After` seconds (also in `additional_data.retry_after`), exponential backoff + jitter, capped retries. Retry 500/502/503/504 only on GET. Don't retry `public_api_request_blocked`.
- **Result limit:** a data source query stops at 10,000 results: `has_more` becomes `false`, and `request_status` is `incomplete` (`query_result_limit_reached`). Search has the same `request_status` field.


### Common Facts

- **Timestamps:** `last_edited_time` / `created_time` are rounded **down to the minute**. Each page has its own timestamp (editing a sub-page does not touch the parent).
- **Properties:** since 2026-12-01, Search and Query a data source return **only the title** unless `filter_properties` is passed. `id`, `url`, `last_edited_time`, `parent` are unaffected.
- **Files:** URLs of files hosted by Notion are signed and expire after ≈ 1 h. Custom emojis are an exception: their URLs aren't signed.
- **Uploaded icons of callouts:** the Markdown has no usable link to them.
    - Recent files: `icon="attachment:<file ID>:<filename>"`.
    - Old files: a URL in `secure.notion-static.com` without signature, which returns 403.
    - The callout's block has a signed URL (Retrieve block children). Checked with a recent file.
    - The API can't create such an icon.
- **Markdown is stable:** 120 pages read twice returned exactly the same text, except for the signatures of file URLs.


### Endpoints

- **Search:** lists pages and data sources with their timestamps, 100 per call; data sources come with their full schema. **Not guaranteed to be complete**: Notion says that it isn't made for listing everything, and that indexing isn't immediate. Only pages shared directly with the integration are guaranteed. Measured on a real workspace (Dec 2026): it returned a third of the items, without any warning.
- **Query a data source:** all rows, 100 per call, with the requested properties.
- **List data source templates:** ID, name and `is_default` of a database's templates, 100 per call. Templates are special pages under the data source. Verified: a query doesn't return them, but Search does.
- **Retrieve a page:** properties + metadata, no content. Property values are limited to 25 references (relation, people, rollup) → for more, Retrieve a page property returns the full list in pages (`start_cursor`/`has_more`).
- **Retrieve a database:** title, description, icon, cover, URL, parent, `data_sources`.
- **Button property:** always an empty object, without its actions. Only its name is available, in the schema.
- **IDs of properties:** URL-encoded in the schema and in the rows (`%3DSII`), but not in a view (`=SII`).
- **Views:** list views by `database_id` (returns only IDs), in the order of the tabs, then retrieve each view for `name`, `type`, `filter`, `sorts` (same format as in a query), `configuration` (incl. `properties[]` with `property_id`, `visible`, `width`…). Capability: read content.
    - `configuration.properties` is absent as long as nobody changed the columns in Notion, e.g. in a view created by the API.
- **List custom emojis:** name and image URL of each custom emoji of the workspace.


### Custom Emojis

- **In a text:** only the name, as `:name:`. The mirror keeps it as is.
- **As the icon of a page or database:** an object with the name and the image URL. The mirror downloads the image to `files/`, like any uploaded icon.


### Webhooks

Notion can call a URL when something changes.

- The URL must be public and use HTTPS. So it needs a server that's always on.
- An event says which page or database changed, but usually not what. The content must still be read through the API.
- Events usually arrive within 1 min, at most 5 min.
- Failed deliveries are retried up to 8 times, for about 24 h.
- Notion doesn't guarantee that every event arrives, nor the order.


### Markdown Endpoint

The source of page content: `GET /v1/pages/:page_id/markdown`. Content only – no title, properties or other metadata.

- Returns `{ object, id, markdown, truncated, unknown_block_ids, warnings? }`.
- `truncated` is true above ≈ 20,000 blocks per call; the missing parts are listed in `unknown_block_ids` (**max 100 IDs**), each fetchable by passing its ID as `page_id` to the same endpoint (returns the block's subtree).
- Placeholder in the Markdown: `<unknown url="https://app.notion.com/p/<page-id>#<block-id>" alt="<block type>" />` – both IDs without dashes, the block ID is the URL fragment, `alt` the original block type. Unrecognized types render as a bare `<unknown>`.
- `<unknown>` is also used for: blocks not shared with the integration (their ID returns 404 `object_not_found`; indistinguishable from truncation in `unknown_block_ids`) and **types the endpoint doesn't support: link preview, breadcrumb, template** → the block API is needed for those.
    - A link preview has the `alt` value `external_object_instance`. The block API calls it `link_preview`.
    - Notion's docs also list bookmark and embed. But the endpoint returns them as tags (verified Dec 2026).
- Content that isn't shared with the integration:
    - Mention: without label, `<mention url="..." />`.
    - Synced block: an empty `<synced-block-reference>` with a `notice` attribute that explains why.
- `warnings`: optional list of `{code, message}`, documented mostly for writes (`PATCH`); on reads, just log them.
- `include_transcript` (default `false`): meeting note transcripts are replaced by a placeholder.


### Markdown Syntax (v2)

- Block color: `color="blue"` / `color="blue_bg"`; inline: `<span color="orange">…</span>`
- `<callout icon="💡" color="yellow_bg">…</callout>`, `<toggle heading="h2">…`, `<columns><column ratio="50">…</column></columns>`
- Headings: `#`…`####`; colored ones as tags `<h1>`–`<h4>`
- Toggles: `<toggle>` tags, also in a list; the first line is the summary
- Children of list items: indented by the width of the marker, i.e. 2 spaces for `- ` and 3 for `1. `. A paragraph in a list item is in a `<p>` tag.
- Formats: `<b>`, `<i>`, `<s>`, `<u>`, never `**` or `_`. Line break: `<br />`.
- Colored list items: `<ul>` or `<ol>` with `<li color="blue">`, and `<todo checked="true" color="blue">`. Uncolored ones are plain Markdown.
- Quotes: `>`, or `<quote>` with a color or several blocks.
- Paragraphs: `<p color="blue">` with a color, `<p />` if empty.
- Linked database: `<database>` without title. Its `data-source-url` contains the ID of the original data source.
- Inline code: `<code>…</code>`, not backticks. The code in it isn't escaped: it can contain what looks like a tag.
- Child page: `<page url="https://...">Title</page>`
- Database: `<database url="..." data-source-url="..." inline="false" …>Title</database>`
- Mention: `<mention url="https://...">Label</mention>` or `<mention url="..." />`
- Media: `![caption](url)` or `<image source="...">caption</image>`; also `<pdf>`, `<file>`, `<audio>`, `<video>`, `<bookmark>`, `<embed>` with `source`
- Custom emoji in a text: `:name:`, without its image
- Equations `$…$` / `$$…$$`, styled tables `<table header-row="true">`, `<synced-block>` / `<synced-block-reference>`


## References

- Archive: https://www.notion.com/help/archive-pages
- Search: https://developers.notion.com/reference/post-search – limitations: https://developers.notion.com/reference/search-optimizations-and-limitations
- Query a data source: https://developers.notion.com/reference/query-a-data-source
- Database object: https://developers.notion.com/reference/database – data source object: https://developers.notion.com/reference/data-source
- Retrieve a page / page object: https://developers.notion.com/reference/retrieve-a-page
- Retrieve a page property (for > 25 references): https://developers.notion.com/reference/retrieve-a-page-property
- Retrieve page as markdown: https://developers.notion.com/reference/retrieve-page-markdown
- Working with markdown content: https://developers.notion.com/guides/data-apis/working-with-markdown-content
- Notion-flavored Markdown (v2) syntax: https://developers.notion.com/guides/data-apis/notion-flavored-markdown
- Custom emojis: https://developers.notion.com/reference/emoji-and-icon – list: https://developers.notion.com/reference/list-custom-emojis
- Views: https://developers.notion.com/guides/data-apis/working-with-views – https://developers.notion.com/reference/view
- Webhooks: https://developers.notion.com/reference/webhooks – events and delivery: https://developers.notion.com/reference/webhooks-events-delivery
- Database templates: https://developers.notion.com/reference/list-data-source-templates
- Request limits: https://developers.notion.com/reference/request-limits
- Upgrade guide 2026-12-01: https://developers.notion.com/guides/get-started/upgrade-guide-2026-12-01
- Changelog: https://developers.notion.com/page/changelog
