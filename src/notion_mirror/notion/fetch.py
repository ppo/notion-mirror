"""Read the content and the properties of a page."""

import html
import logging
import re
from collections.abc import Callable
from typing import Any, NamedTuple

from notion_mirror.notion.client import NotionClient, NotionError
from notion_mirror.notion.ids import notion_url, parse_block_id, parse_id

# A page only contains the first references of a property.
MAX_REFERENCES = 25
MAX_FILTER_PROPERTIES = 100

CODE = re.compile(
    r"^[ \t]*(?P<fence>`{3,})[^\n]*\n.*?^[ \t]*(?P=fence)`*[ \t]*$"
    r"|(?<!`)(?P<ticks>`+)(?!`)[^\n]*?(?<!`)(?P=ticks)(?!`)"
    r"|<code>.*?</code>",
    re.MULTILINE | re.DOTALL,
)
_CHILD = re.compile(r"(?<!\\)<(page|database)\b([^>]*)>")
_UNKNOWN = re.compile(r"(?P<indent>^[ \t]*)?(?<!\\)<unknown\b(?P<attributes>[^>]*)>", re.MULTILINE)
ATTRIBUTE = re.compile(r'([\w-]+)="([^"]*)"')

log = logging.getLogger(__name__)


class Child(NamedTuple):
    """A sub-page or database found in the content of a page."""

    kind: str  # "page" or "database"
    id: str


def map_text(markdown: str, transform: Callable[[str], str]) -> str:
    """Apply a function to everything except code blocks and inline code."""
    parts = []
    position = 0
    for code in CODE.finditer(markdown):
        parts += [transform(markdown[position : code.start()]), code[0]]
        position = code.end()
    return "".join([*parts, transform(markdown[position:])])


def find_children(markdown: str) -> list[Child]:
    """Return the sub-pages and databases of a page. Mentions and links aren't children."""
    children: list[Child] = []

    def collect(text: str) -> str:
        """Add the children found in a text. The text doesn't change."""
        for kind, attributes in _CHILD.findall(text):
            if item_id := parse_id(parse_attributes(attributes).get("url", "")):
                children.append(Child(kind, item_id))
        return text

    map_text(markdown, collect)
    return list(dict.fromkeys(children))


def parse_attributes(text: str) -> dict[str, str]:
    """Return the attributes of a tag, by name."""
    return {name: html.unescape(value) for name, value in ATTRIBUTE.findall(text)}


def read_markdown(client: NotionClient, page_id: str) -> str:
    """Return the Markdown of a page, with the missing blocks filled in where possible."""
    data = _get_markdown(client, page_id)
    if data is None:
        raise NotionError(f"{notion_url(page_id)}: no content")
    markdown = _fill_unknown_blocks(client, data["markdown"], {page_id})
    lost = [
        block_id
        for block_id in data.get("unknown_block_ids", [])
        if parse_id(block_id) not in unknown_ids(data["markdown"])
    ]
    if lost:
        log.warning("%s: %d blocks are missing in the content", notion_url(page_id), len(lost))
    return markdown


def unknown_ids(markdown: str) -> set[str | None]:
    """Return the IDs of all blocks without content."""
    return {_unknown_id(match["attributes"]) for match in _UNKNOWN.finditer(markdown)}


def _get_markdown(client: NotionClient, block_id: str) -> dict | None:
    """Return Notion's response with the Markdown of a page or block, or None."""
    return client.get(f"/pages/{block_id}/markdown", markdown_version="v2")


def _unknown_id(attributes: str) -> str | None:
    """Return the block ID in the attributes of an `<unknown>` tag, or None."""
    return parse_block_id(parse_attributes(attributes).get("url", ""))


def _fill_unknown_blocks(client: NotionClient, markdown: str, seen: set[str]) -> str:
    """Replace the `<unknown>` tags by the content of their blocks.

    Notion uses these tags for block types without Markdown, for the end of very long pages and
    for blocks that aren't shared. The tag stays if there's nothing better.
    """

    def fill(match: re.Match) -> str:
        """Return the content of a block, or its tag if there's no content."""
        block_id = _unknown_id(match["attributes"])
        if not block_id or block_id in seen:
            return match[0]
        seen.add(block_id)
        try:
            content = _read_block(client, block_id, seen)
        except NotionError as error:
            # Notion refuses some block types. The page itself is fine.
            log.info("Block without content: %s", error)
            content = None
        if content is None:
            return match[0]
        indent = match["indent"] or ""
        return "\n".join(indent + line if line else line for line in content.split("\n"))

    return map_text(markdown, lambda text: _UNKNOWN.sub(fill, text))


def _read_block(client: NotionClient, block_id: str, seen: set[str]) -> str | None:
    """Return the Markdown of a block, or None if there's nothing better than its tag."""
    block = client.get(f"/blocks/{block_id}")
    if block is None:
        return None
    kind = block["type"]
    value = block.get(kind) or {}
    if kind in ("bookmark", "link_preview") and value.get("url"):
        caption = plain_text(value.get("caption") or []) or value["url"]
        return f"[{_escape_label(caption)}](<{value['url']}>)"
    if kind == "embed" and value.get("url"):
        caption = plain_text(value.get("caption") or [])
        return f'<embed source="{html.escape(value["url"])}">{html.escape(caption)}</embed>'
    if kind == "link_to_page":
        target = value.get(value.get("type", ""))
        return f'<mention url="{notion_url(parse_id(target) or target)}" />' if target else None
    if kind == "breadcrumb":
        return ""

    # A part of a very long page.
    data = _get_markdown(client, block_id)
    if data is None or not data["markdown"].strip() or block_id in unknown_ids(data["markdown"]):
        return None
    return _fill_unknown_blocks(client, data["markdown"].rstrip("\n"), seen)


def _escape_label(text: str) -> str:
    """Make a text usable as the label of a Markdown link."""
    return re.sub(r"([\\\[\]])", r"\\\1", " ".join(text.split()))


def plain_text(rich_text: list[dict]) -> str:
    """Return a rich text without its formatting."""
    return "".join(part.get("plain_text", "") for part in rich_text)


def title_of(item: dict) -> str:
    """Return the title of a page, a database or a data source."""
    if "title" in item:
        return plain_text(item["title"])
    properties = item.get("properties", {}).values()
    return next((plain_text(p["title"]) for p in properties if p.get("type") == "title"), "")


def complete_properties(client: NotionClient, page: dict, schema: dict[str, dict]) -> None:
    """Read the properties that have more references than a page contains."""
    incomplete_relations = set()
    for name, prop in page["properties"].items():
        value = prop.get(prop["type"])
        if prop["type"] == "relation":
            if prop.get("has_more") or len(value) >= MAX_REFERENCES:
                prop["relation"] = _read_list(client, page["id"], prop)
                prop["has_more"] = False
                incomplete_relations.add(name)
        elif prop["type"] == "people":
            if len(value) >= MAX_REFERENCES:
                prop["people"] = _read_list(client, page["id"], prop)
        elif prop["type"] in ("title", "rich_text"):
            mentions = sum(part.get("type") == "mention" for part in value)
            if mentions >= MAX_REFERENCES:
                prop[prop["type"]] = _read_list(client, page["id"], prop)

    # A rollup computed from an incomplete relation is incomplete too.
    for name, prop in page["properties"].items():
        if prop["type"] == "rollup":
            relation = schema.get(name, {}).get("rollup", {}).get("relation_property_name")
            is_long = len(prop["rollup"].get("array") or []) >= MAX_REFERENCES
            if relation in incomplete_relations or is_long:
                prop["rollup"] = _read_rollup(client, page["id"], prop)


def _read_list(client: NotionClient, page_id: str, prop: dict) -> list[dict]:
    """Return all values of a property that contains a list."""
    items = client.get_all(_property_path(page_id, prop))
    return [item[item["type"]] for item in items]


def _read_rollup(client: NotionClient, page_id: str, prop: dict) -> dict:
    """The computed value comes with the last page of the list."""
    items: list[dict] = []
    params: dict[str, Any] = {"page_size": 100}
    while True:
        data = client.get(_property_path(page_id, prop), **params)
        if data is None:
            raise NotionError(f"{notion_url(page_id)}: property not found")
        if data["object"] != "list":
            return data["rollup"]
        items += data["results"]
        if not data.get("has_more"):
            break
        params["start_cursor"] = data["next_cursor"]
    rollup = data["property_item"]["rollup"]
    if rollup["type"] == "array":
        rollup["array"] = [_as_page_value(item) for item in items]
    return rollup


def _as_page_value(item: dict) -> dict:
    """Give a property item the same shape as in a page: texts and references are lists."""
    kind = item["type"]
    value = item[kind]
    if kind in ("title", "rich_text", "relation", "people") and not isinstance(value, list):
        value = [value]
    return {"type": kind, kind: value}


def _property_path(page_id: str, prop: dict) -> str:
    """Return the API path of a property."""
    return f"/pages/{page_id}/properties/{prop['id']}"
