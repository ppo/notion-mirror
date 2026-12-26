"""Markdown files of pages, rows and templates."""

from typing import Any

from notion_mirror.render.convert import convert
from notion_mirror.render.databases import column_names
from notion_mirror.render.links import UNTITLED, Item, Links, escape_text
from notion_mirror.render.properties import metadata, property_values, to_yaml


def render_page(item: Item, database: dict[str, Any] | None, links: Links) -> str:
    """Return the file of a page. The raw entry of its database gives the order of properties."""
    page = item.entry["page"]
    front_matter = {"_notion": metadata(page, links)}
    if item.entry["kind"] == "template":
        front_matter["_notion"]["template"] = True
    if item.entry["kind"] == "page":
        front_matter["title"] = item.title or None
    else:
        names = column_names(database) if database else page["properties"]
        front_matter |= property_values(page, names, links)
    title = escape_text(item.title) or UNTITLED
    content = convert(item.entry["markdown"], links)
    text = f"---\n{to_yaml(front_matter)}---\n\n# {title}\n\n---\n\n{content}"
    return text.rstrip("\n") + "\n"
