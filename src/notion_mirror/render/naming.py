"""Names of files and folders. All names come from here."""

import re
import unicodedata
from collections.abc import Iterable
from pathlib import Path
from typing import Any

# A filename can't be longer than 255 bytes. This leaves room for a suffix and an extension.
MAX_BYTES = 240
# In `files/`, the suffix contains an ID.
MAX_BYTES_IN_FILES = 200

_FULLWIDTH = re.compile(r"[\uff01-\uff5e]")
_OUR_EXTENSION = re.compile(r"\.(md|tsv|yaml)$", re.IGNORECASE)
_SUFFIX = re.compile(r"\.\{\d+\}$")
_JOINER = "\u200d"  # In emoji sequences like 👨‍👩‍👧.


class Naming:
    """Turn titles into names, according to the settings."""

    def __init__(self, settings: dict[str, Any]) -> None:
        """Prepare the rules of the `naming` settings."""
        self._replacements = [(re.compile(rule), text) for rule, text in settings["replacements"]]
        self._reserved = str.maketrans(settings["reserved"])
        self._max_length = settings["max_length"]
        self._empty = settings["empty"]

    def safe_filename(self, title: str) -> str:
        """Return the name of an item, without extension."""
        name = _OUR_EXTENSION.sub(r"_\1", self._clean(title, MAX_BYTES))
        return name or self._empty

    def safe_file(self, original: str, identity: str) -> str:
        """Return the name of a file in `files/`. The identity makes it unique."""
        path = Path(original)
        name = self._clean(path.stem, MAX_BYTES_IN_FILES) or self._empty
        extension = self._clean(path.suffix, MAX_BYTES - MAX_BYTES_IN_FILES)
        return f"{name}.{{{identity}}}" + (f".{extension}" if extension else "")

    def _clean(self, text: str, max_bytes: int) -> str:
        """Apply all rules that are common to items and files."""
        text = unicodedata.normalize("NFC", text)
        text = _FULLWIDTH.sub(lambda match: chr(ord(match[0]) - 0xFEE0), text)
        text = " ".join(text.split())
        text = "".join(char for char in text if _is_visible(char))
        for rule, replacement in self._replacements:
            text = rule.sub(replacement, text)
        text = text.translate(self._reserved)
        text = " ".join(text.split()).lstrip("-. ").rstrip(". ")
        text = text[: self._max_length].encode()[:max_bytes].decode(errors="ignore")
        return text.rstrip(". " + _JOINER)


def _is_visible(char: str) -> bool:
    """Say if a character isn't a control or an invisible format character."""
    return char == _JOINER or unicodedata.category(char) not in ("Cc", "Cf")


def unique_names(
    names: Iterable[str], current: Iterable[str | None] = (), taken: set[str] | None = None
) -> list[str]:
    """Add a suffix to the names that siblings already have, whatever the case.

    `current` contains the names from the last run. They have priority, so that a suffix never goes
    to another item. `taken` contains the names that aren't free. The new ones are added to it.
    """
    taken = set() if taken is None else taken
    names = list(names)
    result: list[str | None] = [None] * len(names)
    for index, (name, old) in enumerate(zip(names, current, strict=False)):
        suffix = _suffix(name, old)
        if suffix is not None and (name + suffix).casefold() not in taken:
            result[index] = name + suffix
            taken.add(result[index].casefold())
    for index, name in enumerate(names):
        if result[index] is None:
            unique, number = name, 0
            while unique.casefold() in taken:
                number += 1
                unique = f"{name}.{{{number}}}"
            result[index] = unique
            taken.add(unique.casefold())
    return result


def _suffix(name: str, old: str | None) -> str | None:
    """Return the suffix that a name had, or None if it was another name."""
    if old is None:
        return None
    if old.casefold() == name.casefold():
        return ""
    match = _SUFFIX.search(old)
    return match[0] if match and old[: match.start()].casefold() == name.casefold() else None
