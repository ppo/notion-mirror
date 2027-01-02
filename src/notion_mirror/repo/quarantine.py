"""Quarantine: files that someone else than the tool put in its folders."""

from collections.abc import Iterable
from pathlib import Path

from notion_mirror.settings import TOOL_DIR

QUARANTINE_DIR = TOOL_DIR / "quarantine"


def move_to_quarantine(paths: Iterable[str]) -> list[str]:
    """Move files to `quarantine/`, which keeps their path. Return the new paths."""
    result = []
    for path in sorted(paths):
        target = QUARANTINE_DIR / path
        number = 0
        while target.exists():
            number += 1
            target = (QUARANTINE_DIR / path).with_stem(f"{Path(path).stem}.{{{number}}}")
        target.parent.mkdir(parents=True, exist_ok=True)
        Path(path).rename(target)
        result.append(target.as_posix())
    return result
