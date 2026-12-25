"""Notion IDs. The tool uses them without dashes."""

import re

_ID_AT_END = re.compile(r"(?:^|[^0-9a-f])([0-9a-f]{32})$")
_DASHED_ID = re.compile(r"([0-9a-f]{8})-([0-9a-f]{4})-([0-9a-f]{4})-([0-9a-f]{4})-([0-9a-f]{12})")


def parse_id(value: str) -> str | None:
    """Return the ID contained in an ID or a Notion URL, or None."""
    path = re.split(r"[?#]", value.strip().lower())[0].rstrip("/")
    match = _ID_AT_END.search(_DASHED_ID.sub(r"\1\2\3\4\5", path))
    return match[1] if match else None


def parse_block_id(url: str) -> str | None:
    """Return the block ID that follows the `#` of a Notion URL, or None."""
    return parse_id(url.partition("#")[2])


def notion_url(item_id: str) -> str:
    """Return the Notion URL of an item."""
    return f"https://www.notion.so/{item_id}"
