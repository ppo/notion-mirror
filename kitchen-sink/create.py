"""Create the Kitchen Sink in Notion, from the files next to this script (see docs/kitchen-sink.md).

uv run --env-file .env kitchen-sink/create.py
"""

import logging
import mimetypes
import os
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from itertools import batched
from pathlib import Path
from typing import Any

import yaml

from notion_mirror.notion.client import FatalNotionError, NotionClient, NotionError
from notion_mirror.notion.ids import parse_id
from notion_mirror.settings import load_settings

FOLDER = Path(__file__).parent
TOKEN_NAME = "DEV_NOTION_TOKEN"
ROOT_NAME = "DEV_KITCHEN_SINK_ROOT"

# {{Title}} or {{Title#block}}: see pages.yaml.
REFERENCE = re.compile(r"\{\{([^{}#]+)(?:#([^{}]+))?\}\}")

# A line with only [[image.png]] or [[database.yaml]]: see pages.yaml.
INSERTION = re.compile(r"^\[\[(.+)\]\]$", re.MULTILINE)

log = logging.getLogger("kitchen-sink")


class DescriptionError(Exception):
    """The description contains a mistake, or refers to something that wasn't created."""


class WritingClient(NotionClient):
    """Client of the tool, plus what's needed to write."""

    def send(self, method: str, path: str, body: dict | None = None) -> dict:
        """Send a request that changes something, and return the response."""
        return self._require(path, self._request(method, path, json=body))

    def upload(self, path: Path) -> str:
        """Upload a file, and return the ID of the upload."""
        content_type = mimetypes.guess_type(path.name)[0]
        body = {"filename": path.name, "content_type": content_type}
        upload_id = self.send("POST", "file_uploads", body)["id"]
        url = f"file_uploads/{upload_id}/send"
        file = (path.name, path.read_bytes(), content_type)
        self._require(url, self._request("POST", url, files={"file": file}))
        return upload_id


@dataclass
class Item:
    """A page, a database or a row that exists in Notion."""

    id: str  # For a database: the ID of its data source.
    url: str
    types: dict[str, str] = field(default_factory=dict)  # Property → type, for a database.


class KitchenSink:
    """Creates what the files describe, and remembers it for the references."""

    def __init__(self, client: WritingClient) -> None:
        """Start without any item."""
        self.errors = 0
        self._client = client
        self._items: dict[str, Item] = {}
        self._uploads: dict[str, str] = {}

    def create_page(self, entry: dict, parent: dict) -> str:
        """Create a page or a row, then everything below it. Return its URL."""
        body = {"parent": parent, "properties": self._properties(entry, parent)}
        for key in ("icon", "cover"):
            if key in entry:
                body[key] = self._image(entry[key])
        text, *rest = self._content(entry)
        if text:
            body["markdown"] = text
        page = self._client.send("POST", "pages", body)
        self._fill_page(entry, page, rest)
        return page["url"]

    def replace_page(self, entry: dict, page_id: str) -> str:
        """Replace everything in an existing page, but not its sharing. Return its URL."""
        text, *rest = self._content(entry)
        body = {
            "type": "replace_content",
            "replace_content": {"new_str": text, "allow_deleting_content": True},
        }
        self._client.send("PATCH", f"pages/{page_id}/markdown", body)
        page = self._client.send("GET", f"pages/{page_id}")
        self._fill_page(entry, page, rest)
        return page["url"]

    def _fill_page(self, entry: dict, page: dict, rest: list[str]) -> None:
        """Remember a page, and add the rest of its content, its blocks and its children."""
        log.info("Page: %s", entry["title"] or "(empty title)")
        self._items[entry["title"]] = Item(page["id"], page["url"])
        for name, text in batched(rest, 2):
            self._attempt(name, lambda n=name: self._insert(n, page["id"]))
            if text:
                self._attempt(
                    f"Content after {name}", lambda t=text: self._append_text(t, page["id"])
                )
        if blocks := entry.get("blocks"):
            self._attempt(
                f"Blocks of {entry['title']}", lambda: self._append_blocks(blocks, page["id"])
            )
        for child in entry.get("children", []):
            self._create_child(child, page["id"])

    def _insert(self, name: str, page_id: str) -> None:
        """Add a file or a database at the end of a page."""
        if name.endswith(".yaml"):
            self._create_database({"database": name}, {"type": "page_id", "page_id": page_id})
        else:
            self._append_blocks([self._file_block(name)], page_id)

    def _append_text(self, text: str, page_id: str) -> None:
        """Add Markdown at the end of a page."""
        content = {"content": text, "position": {"type": "end"}}
        body = {"type": "insert_content", "insert_content": content}
        self._client.send("PATCH", f"pages/{page_id}/markdown", body)

    def _append_blocks(self, blocks: list[dict], page_id: str) -> None:
        """Add blocks at the end of a page."""
        self._client.send("PATCH", f"blocks/{page_id}/children", {"children": blocks})

    def _create_child(self, entry: dict, page_id: str) -> None:
        """Create a page, a database or a linked view in a page."""
        parent = {"type": "page_id", "page_id": page_id}
        if "database" in entry:
            name, create = entry["database"], self._create_database
        elif "view_of" in entry:
            name, create = f"view of {entry['view_of']}", self._create_linked_view
        else:
            name, create = entry["title"], self.create_page
        self._attempt(name, lambda: create(entry, parent))

    def _create_database(self, entry: dict, parent: dict) -> None:
        """Create a database with its views and rows."""
        path = FOLDER / "databases" / entry["database"]
        description = yaml.safe_load(path.read_text("utf-8"))
        properties = {
            name: {config: {}} if isinstance(config, str) else config
            for name, config in description["properties"].items()
        }
        for config in properties.values():
            if relation := config.get("relation"):
                relation["data_source_id"] = self._item(relation["data_source_id"]).id
        title = description["title"]
        body = {
            "parent": parent,
            "title": _rich_text(title),
            "description": _rich_text(description.get("description", "")),
            "is_inline": description.get("inline", False),
            "initial_data_source": {"properties": properties},
        }
        if "icon" in description:
            body["icon"] = self._image(description["icon"])
        database = self._client.send("POST", "databases", body)
        log.info("Database: %s", title)
        source_id = database["data_sources"][0]["id"]
        types = {name: next(iter(config)) for name, config in properties.items()}
        self._items[title] = Item(source_id, database["url"], types)

        created = self._client.send("GET", f"data_sources/{source_id}")["properties"]
        if ignored := [name for name in properties if name not in created]:
            self._report(title, f"Notion ignored these properties: {', '.join(ignored)}")
        if "views" in description:
            ids = {name: config["id"] for name, config in created.items()}
            self._attempt(
                f"Views of {title}",
                lambda: self._create_views(description["views"], database["id"], source_id, ids),
            )
        row_parent = {"type": "data_source_id", "data_source_id": source_id}
        for row in _repeat_rows(description["rows"]):
            details = row.pop("_page", {})
            row_entry = {**details, "title": row["Name"], "row": row, "types": types}
            self._attempt(row["Name"], lambda e=row_entry: self.create_page(e, row_parent))

    def _create_views(
        self, views: list[dict], database_id: str, source_id: str, property_ids: dict[str, str]
    ) -> None:
        """Create the views of a database, and delete the one that Notion created."""
        default_views = self._client.get_all("views", database_id=database_id)
        # The first tab is created last. So the order of creation isn't the order of the tabs.
        for view in reversed(views):
            if group_by := view.get("configuration", {}).get("group_by"):
                # Unlike filters and sorts, a group doesn't accept the name of a property.
                group_by["property_id"] = property_ids[group_by["property_id"]]
            target = {"database_id": database_id, "data_source_id": source_id}
            self._client.send("POST", "views", {**target, "position": {"type": "start"}, **view})
        for view in default_views:
            self._client.send("DELETE", f"views/{view['id']}")

    def _create_linked_view(self, entry: dict, parent: dict) -> None:
        """Create a view of a database that is in another page."""
        view = {key: value for key, value in entry.items() if key != "view_of"}
        source_id = self._item(entry["view_of"]).id
        body = {**view, "data_source_id": source_id, "create_database": {"parent": parent}}
        self._client.send("POST", "views", body)
        log.info("Linked view: %s", entry["name"])

    def _properties(self, entry: dict, parent: dict) -> dict:
        """Return the properties of a page or a row, in the format of the API."""
        if parent["type"] == "page_id":
            return {"title": {"title": _rich_text(entry["title"])}}
        return {
            name: self._property(entry["types"][name], value)
            for name, value in entry["row"].items()
        }

    def _property(self, kind: str, value: Any) -> dict:
        """Return the value of a property, in the format of the API."""
        match kind:
            case "title" | "rich_text":
                value = _rich_text(value)
            case "select" | "status":
                value = {"name": value}
            case "multi_select":
                value = [{"name": name} for name in value]
            case "date":
                dates = value if isinstance(value, dict) else {"start": value}
                value = {
                    key: day.isoformat() if isinstance(day, date) else day
                    for key, day in dates.items()
                }
            case "relation":
                value = [{"id": item.id} for title in value for item in self._matches(title)]
            case "files":
                value = [{"name": Path(name).name, **self._image(name)} for name in value]
        return {kind: value}

    def _image(self, value: str) -> dict:
        """Return a file, a URL or an emoji, in the format of the API."""
        if value.startswith("https://"):
            return {"type": "external", "external": {"url": value}}
        if "." in value:
            return {"type": "file_upload", "file_upload": {"id": self._upload(value)}}
        return {"type": "emoji", "emoji": value}

    def _file_block(self, name: str) -> dict:
        """Return a block that shows a file from `files/`."""
        kind = "pdf" if name.endswith(".pdf") else "image"
        return {"type": kind, kind: self._image(name)}

    def _upload(self, name: str) -> str:
        """Upload a file from `files/`, only once, and return the ID of the upload."""
        if name not in self._uploads:
            self._uploads[name] = self._client.upload(FOLDER / "files" / name)
        return self._uploads[name]

    def _content(self, entry: dict) -> list[str]:
        """Return the content of a page: a text, then the name of each insertion and its next text.

        The API creates a database at the end of a page. So the script adds one part at a time.
        """
        if "content" not in entry:
            return [""]
        text = (FOLDER / "content" / entry["content"]).read_text("utf-8")
        return [part.strip("\n") for part in INSERTION.split(self._resolve(text))]

    def _resolve(self, text: str) -> str:
        """Replace the references by the URLs of the items or their blocks."""
        return REFERENCE.sub(self._reference, text)

    def _reference(self, match: re.Match) -> str:
        """Return the URL that a reference stands for."""
        title, target = match.groups()
        item = self._item(title)
        if not target:
            return item.url
        blocks = self._client.get_all(f"blocks/{item.id}/children")
        for number, block in enumerate(blocks, start=1):
            if target in (str(number), _block_text(block)):
                return f"{item.url}#{block['id'].replace('-', '')}"
        raise DescriptionError(f"“{title}” has no block “{target}”")

    def _item(self, title: str) -> Item:
        """Return an item that was created earlier."""
        if title not in self._items:
            raise DescriptionError(f"“{title}” doesn't exist, or not yet")
        return self._items[title]

    def _matches(self, title: str) -> list[Item]:
        """Return the item with this title. With a final `*`: all items that start like this."""
        if not title.endswith("*"):
            return [self._item(title)]
        return [item for name, item in self._items.items() if name.startswith(title[:-1])]

    def _attempt(self, name: str, create: Callable[[], Any]) -> None:
        """Create something. If it fails, show the error and continue with the rest."""
        try:
            create()
        except (NotionError, DescriptionError) as error:
            self._report(name, error)

    def _report(self, name: str, error: object) -> None:
        """Show an error, and count it."""
        self.errors += 1
        log.error("❌ %s: %s", name or "(empty title)", error)


def _repeat_rows(rows: list[dict]) -> list[dict]:
    """Replace each row that has a `_repeat` by numbered copies."""
    result = []
    for row in rows:
        count = row.pop("_repeat", None)
        if count is None:
            result.append(row)
        else:
            result += [{**row, "Name": f"{row['Name']} {n}"} for n in range(1, count + 1)]
    return result


def _rich_text(text: str) -> list[dict]:
    """Return a plain text in the format of the API."""
    return [{"type": "text", "text": {"content": text}}] if text else []


def _block_text(block: dict) -> str:
    """Return the plain text of a block, without its children."""
    return "".join(part["plain_text"] for part in block[block["type"]].get("rich_text", []))


def _confirm(titles: list[str]) -> bool:
    """Ask if the content of existing pages can be replaced."""
    names = ", ".join(f"“{title}”" for title in titles)
    print(f"Already in Notion: {names}. All their content will be deleted and created again.")
    return input("Are you sure? [y/N] ").strip().lower() == "y"


def connect() -> tuple[WritingClient, str]:
    """Return a client and the ID of the root page, from the variables in `.env`."""
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    log.setLevel(logging.INFO)
    token = os.environ.get(TOKEN_NAME)
    root_id = parse_id(os.environ.get(ROOT_NAME, ""))
    if not token:
        log.error("❌ %s is missing in `.env`", TOKEN_NAME)
        sys.exit(2)
    if not root_id:
        log.error("❌ %s must be the ID of a page, in `.env`", ROOT_NAME)
        sys.exit(2)
    return WritingClient(token, load_settings()["api"]["requests_per_second"]), root_id


def main() -> int:
    """Create the Kitchen Sink, or fill it again. Return the exit code."""
    client, root_id = connect()
    kitchen_sink = KitchenSink(client)
    entries = yaml.safe_load((FOLDER / "pages.yaml").read_text("utf-8"))
    try:
        existing = {
            block["child_page"]["title"]: block["id"]
            for block in client.get_all(f"blocks/{root_id}/children")
            if block["type"] == "child_page"
        }
        found = [entry["title"] for entry in entries if entry["title"] in existing]
        if found and not _confirm(found):
            return 1
        urls = {}
        for entry in entries:
            title = entry["title"]
            if title in existing:
                urls[title] = kitchen_sink.replace_page(entry, existing[title])
            else:
                parent = {"type": "page_id", "page_id": root_id}
                urls[title] = kitchen_sink.create_page(entry, parent)
    except (NotionError, FatalNotionError, DescriptionError) as error:
        log.error("❌ %s", error)
        return 1
    for title, url in urls.items():
        log.info("%s: %s", title, url)
    if kitchen_sink.errors:
        log.error("%s errors: see ❌ above.", kitchen_sink.errors)
    return 1 if kitchen_sink.errors else 0


if __name__ == "__main__":
    sys.exit(main())
