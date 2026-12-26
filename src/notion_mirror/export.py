"""A run, from start to end."""

import logging
import shutil
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from notion_mirror.notion.client import NotionClient, NotionError
from notion_mirror.notion.tree import Walk
from notion_mirror.render.databases import render_emojis, render_schema, render_tsv
from notion_mirror.render.links import PAGES_DIR, Links, Mirror
from notion_mirror.render.markdown import render_page
from notion_mirror.render.naming import Naming
from notion_mirror.repo.cache import RawCache
from notion_mirror.repo.files import FileError, FileStore, find_file_urls, local_files

EMOJIS_TSV = "emojis.tsv"

log = logging.getLogger(__name__)


class RenderError(Exception):
    """The output can't be written."""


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
    files = FileStore(settings["files"]["max_size_mb"], Naming(settings["naming"]))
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
    if files.too_large:
        cache.add_large_files(files.too_large)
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


def render(settings: dict[str, Any]) -> int:
    """Write everything in `.raw/` to `pages/` and `emojis.tsv`. Return the number of files."""
    cache = RawCache()
    entries = cache.load_all()
    if not entries:
        raise RenderError("`.raw/` contains nothing to render")
    if outdated := len(cache.ids()) - len(entries):
        log.warning("%d items not rendered: another version of the tool read them", outdated)

    naming = Naming(settings["naming"])
    mirror = Mirror(entries, naming, local_files(), cache.load_large_files())
    # Everything is rendered before anything is written: an error leaves the files as they are.
    output = _render_items(mirror)
    if (emojis := cache.load_emojis()) is not None:
        output[EMOJIS_TSV] = render_emojis(emojis, Links(mirror, EMOJIS_TSV))
    _empty_pages()
    for path, text in output.items():
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text, "utf-8", newline="\n")
    return len(output)


def _render_items(mirror: Mirror) -> dict[str, str]:
    """Return the text of all files in `pages/`, by path."""
    output = {}
    for item in mirror.items.values():
        links = Links(mirror, item.file, item.url)
        if item.entry["kind"] == "database":
            rows = [mirror.items[id_] for id_ in item.entry["rows"] if id_ in mirror.items]
            output[item.file] = render_tsv(item.entry, rows, links)
            output[f"{item.path}.yaml"] = render_schema(item, links)
        else:
            database = mirror.items.get(item.entry["parent_item"])
            is_page = item.entry["kind"] == "page"
            output[item.file] = render_page(item, None if is_page else database, links)
    return output


def _empty_pages() -> None:
    """Delete everything in `pages/`, unless it contains files that the tool didn't write."""
    pages = Path(PAGES_DIR)
    if not pages.exists():
        return
    for path in pages.rglob("*"):
        if path.is_file() and not path.name.startswith(".") and not _is_output(path):
            raise RenderError(f"“{path}” wasn't written by the tool: move it out of `{pages}/`")
    shutil.rmtree(pages)


def _is_output(path: Path) -> bool:
    """Say if the tool wrote a file."""
    if path.suffix == ".tsv":
        return True
    start = {".md": "---\n_notion:\n", ".yaml": "_notion:\n"}.get(path.suffix)
    return start is not None and path.read_text("utf-8").startswith(start)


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
