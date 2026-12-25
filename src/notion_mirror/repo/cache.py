"""Raw content: what the tool read from Notion."""

import json
import os
from collections.abc import Iterable
from pathlib import Path
from typing import Any

RAW_DIR = Path(".raw")
EMOJIS_FILE = RAW_DIR / "emojis.json"

# Bump it when the entries change.
# ⚠️ VERSION: fetch
FETCH_VERSION = 1


def write_atomically(path: Path, text: str) -> None:
    """Write a file so that an interruption never leaves a half-written one."""
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(text, "utf-8")
    os.replace(temp, path)


class RawCache:
    """One JSON file per item: `.raw/<id>.json`."""

    def __init__(self) -> None:
        """Create `.raw/` if it doesn't exist."""
        RAW_DIR.mkdir(exist_ok=True)

    def save(self, entry: dict[str, Any]) -> None:
        """Write an entry, with the format version."""
        entry = {"fetch": FETCH_VERSION, **entry}
        write_atomically(_entry_path(entry["id"]), _to_json(entry))

    def load(self, item_id: str) -> dict[str, Any] | None:
        """Return an entry, or None if it's missing or written by another version of the tool."""
        try:
            entry = json.loads(_entry_path(item_id).read_text("utf-8"))
        except FileNotFoundError:
            return None
        return entry if entry["fetch"] == FETCH_VERSION else None

    def ids(self) -> set[str]:
        """Return the IDs of all entries."""
        return {path.stem for path in RAW_DIR.glob("*.json") if path != EMOJIS_FILE}

    def prune(self, keep: Iterable[str]) -> None:
        """Delete all entries, except the ones to keep."""
        for item_id in self.ids() - set(keep):
            _entry_path(item_id).unlink()

    def save_emojis(self, emojis: list[dict]) -> None:
        """Write the list of custom emojis."""
        write_atomically(EMOJIS_FILE, _to_json(emojis))


def _entry_path(item_id: str) -> Path:
    """Return the path of the file of an entry."""
    return RAW_DIR / f"{item_id}.json"


def _to_json(data: Any) -> str:
    """Return data as indented JSON."""
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"
