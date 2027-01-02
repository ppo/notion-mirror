# Mirror of Notion

`data/` and `files/` are a mirror of Notion, made by [Notion Mirror](https://github.com/ppo/notion-mirror).

- Never change or add anything in `data/` and `files/`, because the next run undoes it. The content must be changed in Notion.
- A path that starts with `/files/` starts from the root of this repo, not of the disk.
- To refer to a note, use its ID, not its path. The path changes when the page moves. The ID is `_notion.id` at the top of the file.
