"""A run, from start to end."""

import logging
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from notion_mirror.notion.client import NotionClient, NotionError
from notion_mirror.notion.tree import Walk
from notion_mirror.repo.cache import RawCache
from notion_mirror.repo.files import FileError, FileStore, find_file_urls

log = logging.getLogger(__name__)


@dataclass
class Summary:
    """What happened during a run."""

    counts: Counter[str]
    files: int
    downloaded: int
    emojis: int | None  # None: not read in this run.
    calls: int
    seconds: float
    errors: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        """Return the text printed at the end of a run."""
        minutes, seconds = divmod(round(self.seconds), 60)
        rows = [
            ("Pages", self.counts["page"]),
            ("Databases", self.counts["database"]),
            ("Rows", self.counts["row"]),
            ("Templates", self.counts["template"]),
            ("Files", f"{self.files} ({self.downloaded} downloaded)"),
            ("Custom emojis", "not read" if self.emojis is None else self.emojis),
            ("API calls", self.calls),
            ("Duration", f"{minutes}:{seconds:02} min"),
            ("Errors", len(self.errors)),
        ]
        lines = [f"{label + ':':15}{value}" for label, value in rows]
        return "\n".join(lines + [f"- {error}" for error in self.errors])


def read_notion(
    settings: dict[str, Any], token: str, excluded: set[str], pages: list[str]
) -> Summary:
    """Read the given pages and what's below them, or everything, into `.raw/` and `files/`."""
    start = time.monotonic()
    client = NotionClient(token, settings["api"]["requests_per_second"])
    cache = RawCache()
    files = FileStore(settings["files"]["max_size_mb"])
    file_errors: list[str] = []

    def keep(entry: dict[str, Any]) -> None:
        """Save an entry and download its files."""
        cache.save(entry)
        # Right away, because the URLs expire after an hour.
        for url in find_file_urls(entry):
            download(url)

    def download(url: str) -> None:
        """Download a file. A failure is reported, but doesn't stop the run."""
        try:
            files.download(url)
        except FileError as error:
            file_errors.append(f"file {error}")

    walk = Walk(client, excluded, on_entry=keep, on_progress=_show_progress)
    emojis: list[dict] | None = None
    if pages:
        walk.read_only(pages)
    else:
        walk.read_everything()
        try:
            emojis = client.get_all("/custom_emojis")
        except NotionError as error:
            walk.errors.append(f"custom emojis {error}")
        else:
            cache.save_emojis(emojis)
            for emoji in emojis:
                download(emoji["url"])
    _end_progress()

    for item_id, parent in walk.moved.items():
        if entry := cache.load(item_id):
            cache.save({**entry, "parent_item": parent})
    errors = walk.errors + file_errors
    if not pages and not errors:
        cache.prune(walk.seen)

    return Summary(
        counts=walk.counts,
        files=len(files.used),
        downloaded=files.downloaded,
        emojis=None if emojis is None else len(emojis),
        calls=client.calls,
        seconds=time.monotonic() - start,
        errors=errors,
    )


def _show_progress(walk: Walk) -> None:
    """Show the number of items read so far, only in a terminal."""
    if sys.stderr.isatty():
        counts = walk.counts
        print(
            f"\r{counts['page']} pages, {counts['database']} databases, {counts['row']} rows",
            end="",
            file=sys.stderr,
            flush=True,
        )


def _end_progress() -> None:
    """End the progress line, so that the next text starts on a new one."""
    if sys.stderr.isatty():
        print(file=sys.stderr)
