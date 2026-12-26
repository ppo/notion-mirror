"""Values of properties and metadata, for the front matter, the TSV and the YAML files."""

import json
import logging
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any

import yaml

from notion_mirror.notion.fetch import plain_text
from notion_mirror.notion.ids import notion_url, parse_id
from notion_mirror.render.links import Links

# Notion doesn't give their value.
SKIPPED_TYPES = ("button",)

log = logging.getLogger(__name__)

_unknown_types: set[str] = set()  # Already reported.


def to_yaml(data: dict[str, Any]) -> str:
    """Return data as YAML, one line per value."""
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=float("inf"))


def utc(timestamp: str) -> str:
    """Return a timestamp of Notion in UTC, without milliseconds."""
    return datetime.fromisoformat(timestamp).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def metadata(item: dict[str, Any], links: Links, **extra: Any) -> dict[str, Any]:
    """Return the `_notion` part of a page or database."""
    data = {
        "id": parse_id(item["id"]),
        **extra,
        "url": item["url"],
        "created": utc(item["created_time"]),
        "updated": utc(item["last_edited_time"]),
        "icon": icon(item.get("icon"), links),
        "cover": icon(item.get("cover"), links),
    }
    return {key: value for key, value in data.items() if value is not None}


def icon(value: dict[str, Any] | None, links: Links) -> str | None:
    """Return an icon or a cover: an emoji, the path of a file, or a URL."""
    if value is None:
        return None
    content = value[value["type"]]
    if value["type"] == "emoji":
        return content
    if "url" in content:
        return links.file(content["url"])
    return f"{content['name']} ({content.get('color', 'gray')})"  # From Notion's own set.


def property_values(page: dict[str, Any], names: Iterable[str], links: Links) -> dict[str, Any]:
    """Return the values of a row, by property. Without those that Notion doesn't give."""
    properties = page["properties"]
    return {
        name: property_value(properties[name], links)
        for name in names
        if name in properties and properties[name]["type"] not in SKIPPED_TYPES
    }


def property_value(prop: dict[str, Any], links: Links) -> Any:
    """Return the value of a property: None or an empty list if there's none."""
    kind = prop["type"]
    value = prop.get(kind)
    if convert := _CONVERTERS.get(kind):
        return convert(value, links)
    if kind not in _unknown_types:
        _unknown_types.add(kind)
        log.warning("Unknown type of property, written as in the API: %s", kind)
    return json.dumps(value, ensure_ascii=False) if value else None


def _date(value: dict[str, Any] | None, links: Links) -> str | dict[str, str] | None:
    """Return a date, or the start and the end of a range."""
    if not value:
        return None
    start, end = (_short_time(value.get(key)) for key in ("start", "end"))
    return {"start": start, "end": end} if end else start


def _short_time(timestamp: str | None) -> str | None:
    """Return a date typed by the user, in its own time zone, but without milliseconds."""
    return timestamp.replace(".000", "") if timestamp else None


def _user(value: dict[str, Any]) -> str:
    """Return the name of a user, or the ID if the name isn't available."""
    return value.get("name") or value["id"]


def _file(value: dict[str, Any], links: Links) -> str:
    """Return the path of a file, or its URL if it's hosted somewhere else."""
    return links.file(value[value.get("type", "file")]["url"])


def _computed(value: dict[str, Any], links: Links) -> Any:
    """Return the value of a formula or a rollup."""
    kind = value["type"]
    if kind == "date":
        return _date(value["date"], links)
    if kind != "array":
        return value.get(kind)
    result = []
    for item in value["array"]:
        content = property_value(item, links)
        result += content if isinstance(content, list) else [content]
    return [content for content in result if content is not None]


def _unique_id(value: dict[str, Any]) -> str | None:
    """Return a ID made by Notion, with its prefix if it has one."""
    parts = [value.get("prefix"), value.get("number")]
    return "-".join(str(part) for part in parts if part is not None) or None


def _place(value: dict[str, Any] | None) -> dict[str, Any] | None:
    """Return a place as Notion provides it, without the IDs of the map services."""
    return {key: value.get(key) for key in ("name", "address", "lat", "lon")} if value else None


def _verification(value: dict[str, Any] | None) -> str | None:
    """Return the state of a verification, and who did it."""
    if not value:
        return None
    user = value.get("verified_by")
    return value["state"] + (f" by {_user(user)}" if user else "")


_CONVERTERS: dict[str, Callable[[Any, Links], Any]] = {
    **dict.fromkeys(("title", "rich_text"), lambda value, links: plain_text(value) or None),
    **dict.fromkeys(
        ("number", "checkbox", "url", "email", "phone_number"), lambda value, links: value
    ),
    **dict.fromkeys(("select", "status"), lambda value, links: value["name"] if value else None),
    "multi_select": lambda value, links: [option["name"] for option in value],
    "date": _date,
    "people": lambda value, links: [_user(user) for user in value],
    **dict.fromkeys(
        ("created_by", "last_edited_by"), lambda value, links: [_user(value)] if value else []
    ),
    "relation": lambda value, links: [
        links.destination(page["id"]) or notion_url(parse_id(page["id"])) for page in value
    ],
    "files": lambda value, links: [_file(file, links) for file in value],
    **dict.fromkeys(("formula", "rollup"), _computed),
    "unique_id": lambda value, links: _unique_id(value) if value else None,
    **dict.fromkeys(
        ("created_time", "last_edited_time"), lambda value, links: utc(value) if value else None
    ),
    "place": lambda value, links: _place(value),
    "verification": lambda value, links: _verification(value),
}
