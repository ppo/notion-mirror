"""A run, from start to end."""

import logging
import os
import sys
import time
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from notion_mirror.notion.client import NotionClient, NotionError
from notion_mirror.notion.ids import notion_url, parse_id
from notion_mirror.notion.tree import Walk
from notion_mirror.render.databases import render_emojis, render_schema, render_tsv
from notion_mirror.render.links import DATA_DIR, EMOJIS_TSV, Item, Links, Mirror
from notion_mirror.render.markdown import render_page
from notion_mirror.render.naming import Naming
from notion_mirror.render.properties import utc
from notion_mirror.repo import git
from notion_mirror.repo.cache import (
    RAW_DIR,
    UNFINISHED_FILE,
    RawCache,
    load_last_full_update,
    lock,
    save_last_full_update,
)
from notion_mirror.repo.files import (
    FILES_DIR,
    FileError,
    FileStore,
    find_file_urls,
    local_files,
)
from notion_mirror.repo.quarantine import QUARANTINE_DIR, move_to_quarantine
from notion_mirror.repo.state import (
    STATE_FILE,
    StateItem,
    items_below,
    load_state,
    save_state,
    tool_version,
)
from notion_mirror.settings import TOOL_DIR, SettingsError, load_settings, load_token

# How old the last full update must be for `--auto`. That's a day minus a margin, because two starts
# are never exactly 24 h apart.
AUTO_INTERVAL = timedelta(hours=23)
# Outside a terminal, the seconds between two lines of progress.
PROGRESS_INTERVAL = 15
# Files that macOS creates. They don't make a folder worth keeping.
IGNORED_FILES = {".DS_Store"}

log = logging.getLogger(__name__)


class RenderError(Exception):
    """The output can't be written."""


@dataclass(frozen=True)
class Options:
    """What the user asked for."""

    pages: list[str] = field(default_factory=list)  # Empty: everything.
    auto: bool = False
    dry_run: bool = False
    render_only: bool = False
    force_delete: bool = False

    @property
    def is_full_update(self) -> bool:
        """Say if this brings the whole mirror to the state of Notion."""
        return not (self.pages or self.dry_run or self.render_only)


@dataclass
class Reading:
    """What a run knows about Notion, from the API or from `raw/`."""

    entries: list[dict[str, Any]]
    deleted: set[str] = field(default_factory=set)
    ancestors: list[dict[str, Any]] = field(default_factory=list)  # See `Mirror`.
    folders: dict[str, str] = field(default_factory=dict)  # See `Mirror`.
    unused_files: list[str] = field(default_factory=list)  # In `files/`.
    emojis: list[dict[str, Any]] | None = None  # None: not read.
    rows: list[tuple[str, Any]] = field(default_factory=list)  # For the summary.
    errors: list[str] = field(default_factory=list)


@dataclass
class Changes:
    """What a run changes in the mirror: paths of items."""

    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    moved: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)  # Not from Notion: moved to `quarantine/`.

    def by_name(self) -> dict[str, list[str]]:
        """Return the lists by name. The unknown files are only there if there are some."""
        return {name: paths for name, paths in vars(self).items() if paths or name != "unknown"}

    def __str__(self) -> str:
        """Return the numbers, for the commit message."""
        return ", ".join(f"{len(paths)} {name}" for name, paths in self.by_name().items())


@dataclass
class Summary:
    """What happened during a run."""

    reading: Reading
    changes: Changes
    seconds: float

    @property
    def rows(self) -> list[tuple[str, object]]:
        """Return the numbers with their labels."""
        return [
            *self.reading.rows,
            *((name.capitalize(), len(paths)) for name, paths in self.changes.by_name().items()),
            ("Duration", _duration(self.seconds)),
            ("Errors", len(self.reading.errors)),
        ]

    def __str__(self) -> str:
        """Return the text printed at the end of a run."""
        lines = [f"{label + ':':15}{value}" for label, value in self.rows]
        lines += [f"- {error}" for error in self.reading.errors]
        if self.changes.unknown:
            lines.append(f"\n⚠️ Not from Notion, so moved to `{QUARANTINE_DIR}/`:")
            lines += [f"- {path}" for path in self.changes.unknown]
        return "\n".join(lines)


def update(options: Options) -> Summary | None:
    """Bring the mirror to the state of Notion. Return None if it's too early for `--auto`."""
    start_time = datetime.now(UTC)
    start = time.monotonic()
    progress = Progress(start)
    if not options.dry_run:
        git.check()
    with lock():
        if options.auto and not _is_due(start_time):
            return None
        if not options.dry_run:
            git.pull()
        settings = load_settings()
        state = load_state()
        check_data(state)
        state = state or {}
        if not options.dry_run:
            create_folders()
        if options.render_only:
            reading = _read_cache(options, state)
        else:
            progress.start_phase("Reading Notion")
            reading = _read_notion(options, settings, state, progress)
        if not options.dry_run:
            progress.start_phase("Writing the mirror")
        changes = _write(options, settings, state, reading)
        summary = Summary(reading, changes, time.monotonic() - start)
        if not options.dry_run:
            progress.start_phase("Committing and pushing")
            scope = " (selected pages)" if options.pages else ""
            duration = _duration(summary.seconds)
            git.commit(f"{git.COMMIT_PREFIX} {tool_version()}{scope}: {changes} – {duration}")
            git.push()
        # Last, so that the next start tries again after a fatal error.
        if options.is_full_update:
            save_last_full_update(start_time)
    return summary


# Before the run


def _is_due(now: datetime) -> bool:
    """Say if the last full update is old enough for a new one, or unknown."""
    last = load_last_full_update()
    # A time in the future is wrong: without this check, it would block all updates until then.
    return last is None or not timedelta() <= now - last < AUTO_INTERVAL


def check_data(state: dict[str, StateItem] | None) -> None:
    """Refuse to run if the state is missing: without it, the tool doesn't know its files."""
    if state is None and next(visible_files(DATA_DIR), None):
        raise RenderError(
            f"`{STATE_FILE}` is missing, but `{DATA_DIR}/` isn't empty. If the file was deleted,"
            " restore it, for example from Git. Otherwise, empty the folder."
        )


def create_folders() -> None:
    """Create the folders. A `.gitkeep` makes Git keep `data/` and `files/` when they're empty."""
    TOOL_DIR.mkdir(exist_ok=True)
    for folder in (Path(DATA_DIR), FILES_DIR):
        folder.mkdir(exist_ok=True)
        if not (folder / git.GITKEEP).exists():
            (folder / git.GITKEEP).touch()


# Reading


def _read_notion(
    options: Options, settings: dict[str, Any], state: dict[str, StateItem], progress: "Progress"
) -> Reading:
    """Read the given pages and what's below them, or everything, into `raw/` and `files/`."""
    client = NotionClient(load_token(), settings["api"]["requests_per_second"])
    cache = RawCache()
    files = FileStore(settings["files"]["max_size_mb"], Naming(settings["naming"]))
    if not options.pages:
        UNFINISHED_FILE.touch()
    file_errors: list[str] = []

    def keep(entry: dict[str, Any]) -> None:
        """Save an entry and download its files."""
        cache.save(entry)
        # Right away, because the URLs expire after an hour.
        for url in find_file_urls(entry):
            download(url)

    def download(url: str) -> None:
        """Download a file. A failure is reported, but doesn't stop the run."""
        if options.dry_run:
            return
        try:
            files.download(url)
        except FileError as error:
            file_errors.append(f"file {error}")

    walk = Walk(
        client,
        _excluded(settings),
        on_entry=keep,
        on_progress=lambda walk: progress.show(walk.counts),
    )
    emojis: list[dict] | None = None
    scope = set(state)
    if options.pages:
        databases = {item.database_id: id_ for id_, item in state.items() if item.database_id}
        tops = {databases.get(page, page) for page in options.pages}
        scope = items_below(tops, {item_id: item.parent for item_id, item in state.items()})
        walk.read_only(options.pages, known=scope | databases.keys())
    else:
        walk.read_everything()
        try:
            emojis = client.get_all("/custom_emojis")
        except NotionError as error:
            file_errors.append(f"custom emojis {error}")
        else:
            if not options.dry_run:
                cache.save_emojis(emojis)
            for emoji in emojis:
                download(emoji["url"])

    max_items = None if options.force_delete else settings["deletion"]["max_items"]
    deleted: set[str] = set()
    if not walk.errors:
        deleted = walk.find_deleted(scope - walk.seen, state, max_items)
    progress.end()
    errors = walk.errors + file_errors
    if walk.errors:
        deleted = set()  # An item could be missing only because of the errors.
    elif max_items is not None and len(deleted) > max_items:
        errors.append(
            f"nothing deleted, because more than {max_items} items are gone from Notion"
            " (`deletion.max_items`). Is a page not shared anymore?"
            " If they must be deleted, use `--force-delete`."
        )
        deleted = set()

    for item_id, parent in walk.moved.items():
        if entry := cache.load(item_id):
            cache.save({**entry, "parent_item": parent})
    if files.too_large:
        cache.add_large_files(files.too_large)
    entries = [entry for item_id in sorted(walk.seen) if (entry := cache.load(item_id))]
    ancestors = []
    if options.pages:
        ancestors = walk.ancestors([entry["parent_item"] for entry in entries], state)
    if not options.pages:
        UNFINISHED_FILE.unlink()
    # A failed download doesn't matter here: the file still counts as used.
    is_complete = emojis is not None and not walk.errors and scope <= walk.seen | deleted
    rows = [
        ("Pages", walk.counts["page"]),
        ("Databases", walk.counts["database"]),
        ("Rows", walk.counts["row"]),
        ("Templates", walk.counts["template"]),
        ("Files", f"{len(files.used)} ({files.downloaded} downloaded)"),
        ("Custom emojis", "not read" if emojis is None else len(emojis)),
        ("API calls", client.calls),
    ]
    return Reading(
        entries,
        deleted,
        ancestors,
        unused_files=files.unused() if is_complete else [],
        emojis=emojis,
        rows=rows,
        errors=errors,
    )


def _read_cache(options: Options, state: dict[str, StateItem]) -> Reading:
    """Return what's in `raw/`, without calling Notion."""
    if UNFINISHED_FILE.exists():
        log.warning(
            f"The last run was interrupted: `{RAW_DIR}/` contains old and new content,"
            " and so will the mirror until the next run"
        )
    cache = RawCache()
    entries = {entry["id"]: entry for entry in cache.load_all() if not _is_outdated(entry, state)}
    if not entries:
        raise RenderError(f"`{RAW_DIR}/` contains nothing to render")
    missing = (cache.ids() | set(state)) - set(entries)
    emojis = cache.load_emojis()
    if options.pages:
        parents = {item_id: item.parent for item_id, item in state.items()}
        parents |= {item_id: entry["parent_item"] for item_id, entry in entries.items()}
        databases = {
            parse_id(entry["database"]["id"]): item_id
            for item_id, entry in entries.items()
            if entry["kind"] == "database"
        }
        tops = [databases.get(page, page) for page in options.pages]
        if unknown := [page for page in tops if page not in parents]:
            raise RenderError(f"{notion_url(unknown[0])} isn't in `{RAW_DIR}/`")
        scope = items_below(tops, parents)
        entries = {item_id: entry for item_id, entry in entries.items() if item_id in scope}
        missing &= scope
        emojis = None
    if missing:
        log.warning(
            "%d items not rendered: `%s/` doesn't contain their content", len(missing), RAW_DIR
        )
    # Items that a run with `PAGE` wrote, although their parent isn't in the mirror.
    folders = {
        item.parent: os.path.dirname(item.path)
        for item in state.values()
        if item.parent and item.parent not in state
    }
    return Reading(list(entries.values()), folders=folders, emojis=emojis)


def _is_outdated(entry: dict[str, Any], state: dict[str, StateItem]) -> bool:
    """Say if an entry is older than what the mirror contains, e.g. after a run elsewhere."""
    item = state.get(entry["id"])
    return item is not None and utc(entry["last_edited_time"]) < item.last_edited_time


def _excluded(settings: dict[str, Any]) -> set[str]:
    """Return the IDs in the setting `exclude`."""
    excluded = set()
    for value in settings["exclude"]:
        if (item_id := parse_id(str(value))) is None:
            raise SettingsError(f"`exclude`: no Notion ID in “{value}”")
        excluded.add(item_id)
    return excluded


# Writing


def _write(
    options: Options, settings: dict[str, Any], state: dict[str, StateItem], reading: Reading
) -> Changes:
    """Write what changed, and delete what's gone. With `--dry-run`, only find it out."""
    cache = RawCache()
    mirror = Mirror(
        reading.entries,
        Naming(settings["naming"]),
        local_files(),
        cache.load_large_files(),
        state,
        reading.deleted,
        reading.ancestors,
        reading.folders,
    )
    # Everything is rendered before anything is written: an error leaves the files as they are.
    output = _render_items(mirror, cache)
    if reading.emojis is not None:
        output[EMOJIS_TSV] = render_emojis(reading.emojis, Links(mirror, EMOJIS_TSV))
    # Compared with the files, not with the last run: so this also repairs them. The names are
    # compared too, because macOS also finds a file if the case of its name is different.
    on_disk = set(visible_files(DATA_DIR))
    unknown = unknown_files(state)
    changed = {
        path
        for path, text in output.items()
        if path not in on_disk - unknown or _read(Path(path)) != text
    }
    changes = _changes(mirror, state, reading.deleted, changed)
    changes.unknown = sorted(unknown)
    if options.dry_run:
        return changes

    # Everything that goes away goes first, so that swapped names or a new case can't overwrite
    # each other. The state comes before the new files: so after an interruption at any point, it
    # contains all files that the tool wrote.
    move_to_quarantine(unknown)
    expected = {path for item in mirror.kept.values() for path in item.files} | output.keys()
    _delete_files(on_disk - unknown - {EMOJIS_TSV} - expected)
    save_state(_new_state(mirror, state))
    for path in changed:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(output[path], "utf-8", newline="\n")
    for name in reading.unused_files:
        (FILES_DIR / name).unlink()
    cache.delete(reading.deleted)
    if not options.pages and not options.render_only:
        cache.delete(cache.ids() - mirror.items.keys() - mirror.kept.keys())
    return changes


def _render_items(mirror: Mirror, cache: RawCache) -> dict[str, str]:
    """Return the text of all files in `data/`, by path."""
    output = {}
    for item in mirror.items.values():
        links = Links(mirror, item.file, item.url)
        if item.entry["kind"] == "database":
            rows = [row for id_ in item.entry["rows"] if (row := _row(id_, mirror, cache))]
            output[item.file] = render_tsv(item.entry, rows, links)
            output[f"{item.path}.yaml"] = render_schema(item, links)
        else:
            database = None
            if item.entry["kind"] != "page" and (parent := item.entry["parent_item"]):
                database_item = mirror.items.get(parent)
                database = database_item.entry if database_item else cache.load(parent)
            output[item.file] = render_page(item, database, links)
    return output


def _row(item_id: str, mirror: Mirror, cache: RawCache) -> Item | None:
    """Return a row for the TSV. If this run couldn't read it, use what an earlier one read."""
    if item := mirror.items.get(item_id):
        return item
    if (item := mirror.kept.get(item_id)) and (entry := cache.load(item_id)):
        return Item(entry, item.title, item.path)
    return None


def _changes(
    mirror: Mirror, state: dict[str, StateItem], deleted: Iterable[str], changed: set[str]
) -> Changes:
    """Compare the mirror with the last run."""
    changes = Changes(deleted=sorted(state[item_id].path for item_id in deleted))
    for item_id, item in mirror.items.items():
        if item_id not in state:
            changes.added.append(item.file)
        elif state[item_id].path != item.file:
            changes.moved.append(f"{state[item_id].path} → {item.file}")
        elif changed.intersection(item.files):
            changes.updated.append(item.file)
    return changes


def _new_state(mirror: Mirror, state: dict[str, StateItem]) -> dict[str, StateItem]:
    """Return the state after the run."""
    items = {item_id: state[item_id] for item_id in mirror.kept}
    for item_id, item in mirror.items.items():
        entry = item.entry
        items[item_id] = StateItem(
            type=entry["kind"],
            path=item.file,
            parent=entry["parent_item"],
            title=item.title,
            last_edited_time=utc(entry["last_edited_time"]),
            database_id=parse_id(entry["database"]["id"]) if "database" in entry else None,
        )
    return items


def _files_of(item: StateItem) -> tuple[str, ...]:
    """Return the paths of all files of an item of the last run."""
    return Item({"kind": item.type}, item.title, item.stem).files


def unknown_files(state: dict[str, StateItem]) -> set[str]:
    """Return the files in `data/` and `files/` that the tool didn't write."""
    known = {path for item in state.values() for path in _files_of(item)}
    known.add(EMOJIS_TSV)
    known |= {(FILES_DIR / name).as_posix() for name in local_files().values()}
    return {*visible_files(DATA_DIR), *visible_files(FILES_DIR)} - known


def visible_files(top: str | Path) -> Iterator[str]:
    """Yield the paths of all files in a folder, except hidden ones like `.DS_Store`."""
    for folder, _, names in os.walk(top):
        yield from (Path(folder, name).as_posix() for name in names if not name.startswith("."))


def _delete_files(paths: Iterable[str]) -> None:
    """Delete files, then the folders that are empty."""
    for path in paths:
        Path(path).unlink()
    for folder, _, _ in os.walk(DATA_DIR, topdown=False):
        path = Path(folder)
        content = {child.name for child in path.iterdir()}
        if path != Path(DATA_DIR) and content <= IGNORED_FILES:
            for name in content:
                (path / name).unlink()
            path.rmdir()


def _read(path: Path) -> str | None:
    """Return the text of a file exactly as it is, or None if it doesn't exist."""
    try:
        return path.read_bytes().decode()
    except (FileNotFoundError, UnicodeDecodeError):
        return None


# Display


def _duration(seconds: float) -> str:
    """Return a duration as `HH:MM:SS`."""
    minutes, seconds = divmod(round(seconds), 60)
    return f"{minutes // 60:02}:{minutes % 60:02}:{seconds:02}"


class Progress:
    """Shows what the run is doing: a live line in a terminal, elsewhere a line now and then."""

    def __init__(self, start: float) -> None:
        """Count the time from the start of the run."""
        self._start = start
        self._last = start
        self._live = sys.stderr.isatty()

    def start_phase(self, name: str) -> None:
        """Say what starts now. A terminal doesn't need it."""
        if not self._live:
            self._write_line(name)

    def show(self, counts: Counter[str]) -> None:
        """Show the number of items read so far."""
        text = f"{counts['page']} pages, {counts['database']} databases, {counts['row']} rows"
        if self._live:
            print(f"\r{text}", end="", file=sys.stderr, flush=True)
        elif time.monotonic() - self._last >= PROGRESS_INTERVAL:
            self._write_line(text)

    def end(self) -> None:
        """End the live line, so that the next text starts on a new one."""
        if self._live:
            print(file=sys.stderr)

    def _write_line(self, text: str) -> None:
        """Write a line with the time since the start of the run."""
        self._last = time.monotonic()
        print(f"{_duration(self._last - self._start)}  {text}", file=sys.stderr, flush=True)
