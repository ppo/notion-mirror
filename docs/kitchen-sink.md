# Notion Kitchen Sink

A page tree in Notion with one example of everything the tool must handle. How to use it: `testing.md`.

- A script creates it from the files in `kitchen-sink/`. So each contributor can have their own.
- The script calls only the Notion API.
- The texts describe what they test, for example “Bullet in a toggle”. So test results are easy to read, and contain nothing private.


## Creation

1. Create an empty page in Notion, for example “Notion Mirror”. It’s the root page.
2. Create the “Dev tool repo” connection (see Connections).
3. Copy `.env.example` to `.env`, and fill in both variables.
4. Run `uv run --env-file .env kitchen-sink/create.py`. It creates three pages in the root page: “Manual”, “Not Shared” and “Shared”.
5. Create the “Dev data repo” connection.
6. Prepare `.sandbox/`:
    1. Run `git init .sandbox`.
    2. Copy `.env.data.example` to `.sandbox/.env`, and fill in the token of this connection.
    3. Create `.sandbox/.gitignore` with one line: `.env`.
7. Follow “Before You Run the Tool” in the page “Manual”. You can already do it while the script creates the others.

To start again, for example after a change in `kitchen-sink/`, repeat only steps 4 and 7. The script asks for a confirmation, then replaces the content of the three pages. They stay the same pages, so their access doesn’t change. Don’t delete them by hand: the script would create new ones, without this access.


### Connections

| Connection           | Variable           | Stored in                     | Used by    | Content capabilities | Content access          |
| -------------------- | ------------------ | ----------------------------- | ---------- | -------------------- | ----------------------- |
| Production data repo | `NOTION_TOKEN`     | see `specs.md` – Init Command | the tool   | read                 | all the pages to mirror |
| Dev data repo        | `NOTION_TOKEN`     | `.sandbox/.env`               | the tool   | read                 | “Shared” and “Manual”   |
| Dev tool repo        | `DEV_NOTION_TOKEN` | `.env` of the tool repo       | the script | read, update, insert | root page               |

- User capability: **Read user information without email**. The tool shows the names of users, never their email.
- The “Dev data repo” connection must not have access to the root page. Otherwise, “Not Shared” is shared too, and nothing tests what the tool can’t access.
- The script can’t change this access itself, because the API doesn’t allow it.
- Variables with the prefix `DEV_` are only for contributors.


### Exclude It From Your Real Data Repo

If the production connection has access to the root page, exclude this page: add its ID to `exclude` in `.notion-mirror/settings.yaml`. Reasons:

- The Kitchen Sink contains only test content. It has no place in your real mirror.
- Each run of the script deletes and creates again more than 50 pages and rows. That’s more than `settings.deletion.max_items`. So the next run of the tool would delete nothing and end with an error, until you use `--force-delete`.


## Content

- **Pages:** nested pages (3 levels), page inside a column, page inside a toggle, empty page, page with icon and cover (emoji, external, uploaded).
- **Titles:** two siblings with the same title, same title with different case, title ending with `.md`, reserved characters (`/ : ? # < >`), quotes and dashes, emoji, > 100 characters, empty title.
- **Text:** heading levels 1-4, colored text and blocks, inline code and code block containing Notion-like tags and links, equations, tables (plain, styled).
- **Lists:** bullets, numbered, to-dos, toggles, all mixed and nested; colored list items; toggle headings with content.
- **Blocks:** callout, columns, quote, divider, synced block (original + reference), bookmark, embed, link preview, breadcrumb, table of contents.
- **Links:** sub-page, mention of a page, of a row and of a database, pasted link to each of them, link to a block, link to a page not shared with the integration, external link.
- **Files:** uploaded image, PDF, the same file name twice, image used by a single page, external image.
- **Databases:** inline and full page, several views with sorts and filters, one property of each type, relation to another database (one with > 25 references), rollup, formula, row with content, row with a sub-page, row with an icon, template, linked view of another database.
- **Access:** a block or sub-page not shared with the integration.


### Manual Page

The page “Manual” contains all that must be done by hand, with the instructions:

- **Before a run of the tool:** add what the API can’t create, i.e. a link preview, an uploaded icon of a callout, a database template and a Button property.
- **After a run:** replace and delete images, to test what happens to the old files.

Notion only offers link previews for some apps, like GitHub or Jira. Any other URL gives a bookmark or an embed, which the script creates in “Blocks”.

The API ignores a Button property without an error. So the script checks that Notion created every property.


## Files

```
kitchen-sink/
├── create.py       # reads the files below and calls the API
├── check.py        # changes the pages and checks the mirror (see `testing.md` – Repeated Runs)
├── pages.yaml      # tree of pages, and the description of its format
├── content/        # content of the pages and rows, in Notion-flavored Markdown
├── databases/      # properties, views and rows
└── files/          # images and PDF to upload
```

- **Links:** Notion’s URLs are only known after the creation. So the files contain titles, like `{{Lists}}`, that the script replaces.
- **Tags:** what’s inside a tag isn’t indented, because Notion’s Markdown doesn’t accept it. Only list items are.
- **Relation with 26 references:** the API gives only the first 25 references of a property. So one database has 26 simple rows, created with `_repeat`.
- **Views:** the script creates the first tab last. So we see if the API returns the views in the order of the tabs.


## References

- Access of connections: https://developers.notion.com/guides/connections-and-tokens/internal-connections
- Notion-flavored Markdown: https://developers.notion.com/guides/data-apis/notion-flavored-markdown
- Indentation: https://developers.notion.com/guides/data-apis/migrate-to-notion-flavored-markdown
- Create a database: https://developers.notion.com/reference/create-database
- Create a view: https://developers.notion.com/reference/create-view
- Upload files: https://developers.notion.com/guides/data-apis/uploading-small-files
