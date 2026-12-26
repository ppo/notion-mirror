"""TSV and YAML files of databases, and the list of custom emojis."""

import json
from collections.abc import Iterable
from typing import Any
from urllib.parse import unquote

from notion_mirror.notion.fetch import plain_text
from notion_mirror.notion.ids import notion_url, parse_id
from notion_mirror.render.links import Item, Links
from notion_mirror.render.properties import (
    SKIPPED_TYPES,
    icon,
    metadata,
    property_values,
    to_yaml,
    utc,
)


def column_names(entry: dict[str, Any]) -> list[str]:
    """Return the properties of a database in the order of its first view, hidden ones last.

    The properties that the view doesn't mention follow: the title, then the order of the API.
    """
    schema = entry["data_source"]["properties"]
    names = {unquote(prop["id"]): name for name, prop in schema.items()}
    view = (entry["view"] or {}).get("configuration") or {}
    columns = sorted(view.get("properties") or [], key=lambda column: not column.get("visible"))
    in_view = [names.get(unquote(column["property_id"])) for column in columns]
    others = sorted(schema, key=lambda name: schema[name]["type"] != "title")
    return list(dict.fromkeys(name for name in [*in_view, *others] if name))


def render_tsv(entry: dict[str, Any], rows: list[Item], links: Links) -> str:
    """Return the table of a database: one line per row."""
    schema = entry["data_source"]["properties"]
    names = [name for name in column_names(entry) if schema[name]["type"] not in SKIPPED_TYPES]
    has_icons = any(row.entry["page"].get("icon") for row in rows)
    lines = [[*(["_icon"] if has_icons else []), *names, "_file", "_id", "_created", "_updated"]]
    for row in rows:
        page = row.entry["page"]
        row_links = links.of_row(row)
        values = property_values(page, names, row_links)
        lines.append(
            [
                *([icon(page.get("icon"), row_links)] if has_icons else []),
                *(values.get(name) for name in names),
                links.path(row.file),
                row.entry["id"],
                utc(page["created_time"]),
                utc(page["last_edited_time"]),
            ]
        )
    return _to_tsv(lines)


def render_schema(item: Item, links: Links) -> str:
    """Return what the TSV can't contain: metadata, description and schema."""
    entry = item.entry
    database = entry["database"]
    schema = entry["data_source"]["properties"]
    return to_yaml(
        {
            "_notion": metadata(database, links, data_source_id=entry["id"]),
            "title": item.title or None,
            "description": plain_text(database.get("description") or []) or None,
            "schema": [
                {"name": name, "type": schema[name]["type"], **_details(schema[name], links)}
                for name in column_names(entry)
            ],
        }
    )


def _details(prop: dict[str, Any], links: Links) -> dict[str, Any]:
    """Return how a property is configured, for the types where it matters."""
    kind = prop["type"]
    value = prop[kind]
    if kind in ("select", "multi_select", "status"):
        return {"options": [option["name"] for option in value["options"]]}
    if kind == "formula":
        return {"formula": value["expression"]}
    if kind == "relation":
        target = links.destination(value["data_source_id"])
        return {"relation": target or notion_url(parse_id(value["database_id"]))}
    if kind == "rollup":
        return {
            "rollup": {
                "relation": value["relation_property_name"],
                "property": value["rollup_property_name"],
                "function": value["function"],
            }
        }
    return {}


def render_emojis(emojis: Iterable[dict[str, Any]], links: Links) -> str:
    """Return the table of custom emojis: the image of each name."""
    rows = sorted(
        [emoji["name"], links.file(emoji["url"]), parse_id(emoji["id"])] for emoji in emojis
    )
    return _to_tsv([["name", "file", "id"], *rows])


def _to_tsv(lines: list[list[Any]]) -> str:
    """Return lines of values as TSV."""
    return "".join("\t".join(_cell(value) for value in line) + "\n" for line in lines)


def _cell(value: Any) -> str:
    """Return a value as the text of a cell."""
    if value is None or value == []:
        return ""
    if isinstance(value, list):
        # JSON escapes tabs and newlines itself.
        return json.dumps(
            [_one_line(item) if isinstance(item, dict) else item for item in value],
            ensure_ascii=False,
        )
    if isinstance(value, dict):
        value = _one_line(value)
    if not isinstance(value, str):
        return json.dumps(value)
    text = value.replace("\\", "\\\\").replace("\t", "\\t").replace("\r", "")
    return text.replace("\n", "\\n")


def _one_line(value: dict[str, Any]) -> str:
    """Return a date range or a place as text."""
    if "start" in value:
        return f"{value['start']}, {value['end']}"
    texts = [text for text in (value["name"], value["address"]) if text]
    return f"{', '.join(texts)} ({value['lat']}, {value['lon']})".lstrip()
