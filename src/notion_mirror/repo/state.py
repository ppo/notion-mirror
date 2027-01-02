"""State: what the mirror contains, for the next run."""

import json
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from importlib.metadata import version
from typing import Any

from notion_mirror.repo.cache import write_atomically
from notion_mirror.settings import TOOL_DIR

STATE_FILE = TOOL_DIR / "state.json"

# Bump it when the structure of the file changes, and add a migration (see `docs/specs.md`).
# ⚠️ VERSION: state
STATE_VERSION = 1


class StateError(Exception):
    """The state can't be used."""


# ⚠️ VERSION: state
@dataclass(frozen=True)
class StateItem:
    """An item that the mirror contains."""

    type: str  # "page", "row", "template" or "database"
    path: str  # The file that links to this item lead to.
    parent: str | None
    title: str
    last_edited_time: str
    database_id: str | None = None  # Databases only. Their key is the ID of the data source.

    @property
    def stem(self) -> str:
        """Return the path without extension: the items below are in this folder."""
        return self.path.rpartition(".")[0]


def load_state() -> dict[str, StateItem] | None:
    """Return the items of the last run by ID, or None if there's no state yet."""
    if (data := _read()) is None:
        return None
    if data["versions"]["state"] > STATE_VERSION:
        raise StateError(
            f"`{STATE_FILE}` was written by a newer version of the tool"
            f" ({data['versions']['tool']}): upgrade the tool"
        )
    return {item_id: StateItem(**item) for item_id, item in data["items"].items()}


def last_tool_version() -> str | None:
    """Return the release of the tool that wrote the state, or None if there's no state yet."""
    data = _read()
    return data["versions"]["tool"] if data else None


def _read() -> dict[str, Any] | None:
    """Return the content of the state file, or None if it doesn't exist."""
    return json.loads(STATE_FILE.read_text("utf-8")) if STATE_FILE.exists() else None


def save_state(items: Mapping[str, StateItem]) -> None:
    """Write the state. Without changes, the file stays the same."""
    data = {
        "versions": {"tool": tool_version(), "state": STATE_VERSION},
        "items": {
            item_id: {key: value for key, value in asdict(item).items() if key != "database_id"}
            | ({"database_id": item.database_id} if item.database_id else {})
            for item_id, item in items.items()
        },
    }
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)
    write_atomically(STATE_FILE, text + "\n")


def tool_version() -> str:
    """Return the release of the tool."""
    return version("notion-mirror")


def items_below(tops: Iterable[str], parents: Mapping[str, str | None]) -> set[str]:
    """Return the given items and everything below them, from the parent of each item."""
    result = set(tops) & set(parents)
    outside: set[str] = set()
    for item_id in parents:
        chain = []
        current: str | None = item_id
        while current in parents and current not in result and current not in outside:
            if current in chain:  # A loop.
                break
            chain.append(current)
            current = parents[current]
        (result if current in result else outside).update(chain)
    return result
