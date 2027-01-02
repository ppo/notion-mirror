"""Raw content: what the tool read from Notion."""

import fcntl
import json
import os
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from notion_mirror.settings import TOOL_DIR

RAW_DIR = TOOL_DIR / "raw"
IGNORE_FILE = RAW_DIR / ".gitignore"
EMOJIS_FILE = RAW_DIR / "emojis.json"
LARGE_FILES_FILE = RAW_DIR / "large-files.json"
LOCK_FILE = RAW_DIR / ".lock"
# Exists while everything is read. After an interruption, `raw/` contains old and new content.
UNFINISHED_FILE = RAW_DIR / ".unfinished"
LAST_FULL_UPDATE_FILE = RAW_DIR / "last-full-update"

_NOT_ITEMS = (EMOJIS_FILE, LARGE_FILES_FILE)

# Bump it when the entries change.
# ⚠️ VERSION: fetch
FETCH_VERSION = 1


class LockError(Exception):
    """Another run is in progress."""


@contextmanager
def lock() -> Iterator[None]:
    """Allow one run at a time in this folder. The system releases the lock if the run crashes."""
    _create_folder()
    with LOCK_FILE.open("w") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise LockError("already running in this folder") from error
        yield


def write_atomically(path: Path, text: str) -> None:
    """Write a file so that an interruption never leaves a half-written one."""
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(text, "utf-8")
    os.replace(temp, path)


def load_last_full_update() -> datetime | None:
    """Return when the last full update started, or None if that's unknown."""
    try:
        return datetime.fromisoformat(LAST_FULL_UPDATE_FILE.read_text("utf-8").strip())
    except (FileNotFoundError, ValueError):
        return None


def save_last_full_update(start: datetime) -> None:
    """Remember when the last full update started."""
    write_atomically(LAST_FULL_UPDATE_FILE, start.isoformat(timespec="seconds") + "\n")


class RawCache:
    """One JSON file per item: `raw/<id>.json`."""

    def __init__(self) -> None:
        """Create `raw/` if it doesn't exist."""
        _create_folder()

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

    def load_all(self) -> list[dict[str, Any]]:
        """Return all entries, except those written by another version of the tool."""
        return [entry for item_id in sorted(self.ids()) if (entry := self.load(item_id))]

    def ids(self) -> set[str]:
        """Return the IDs of all entries."""
        return {path.stem for path in RAW_DIR.glob("*.json") if path not in _NOT_ITEMS}

    def delete(self, item_ids: Iterable[str]) -> None:
        """Delete entries, if they exist."""
        for item_id in item_ids:
            _entry_path(item_id).unlink(missing_ok=True)

    def save_emojis(self, emojis: list[dict]) -> None:
        """Write the list of custom emojis."""
        write_atomically(EMOJIS_FILE, _to_json(emojis))

    def load_emojis(self) -> list[dict] | None:
        """Return the list of custom emojis, or None if it was never read."""
        return json.loads(EMOJIS_FILE.read_text("utf-8")) if EMOJIS_FILE.exists() else None

    def add_large_files(self, sizes: dict[str, int]) -> None:
        """Add files that are too large to download: their size in bytes, by identity."""
        write_atomically(LARGE_FILES_FILE, _to_json(self.load_large_files() | sizes))

    def load_large_files(self) -> dict[str, int]:
        """Return the sizes of the files that were too large to download, by identity."""
        if not LARGE_FILES_FILE.exists():
            return {}
        return json.loads(LARGE_FILES_FILE.read_text("utf-8"))


def _create_folder() -> None:
    """Create `raw/` if it doesn't exist. Git ignores it, whatever the data repo says."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    if not IGNORE_FILE.exists():
        IGNORE_FILE.write_text("*\n", "utf-8")


def _entry_path(item_id: str) -> Path:
    """Return the path of the file of an entry."""
    return RAW_DIR / f"{item_id}.json"


def _to_json(data: Any) -> str:
    """Return data as indented JSON."""
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"
