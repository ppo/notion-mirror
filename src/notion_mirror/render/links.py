"""Places of all items in the mirror, and the links between them."""

import posixpath
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from notion_mirror.notion.fetch import title_of
from notion_mirror.notion.ids import parse_id
from notion_mirror.render.naming import Naming, unique_names
from notion_mirror.repo.files import FILES_DIR, file_identity, is_hosted_by_notion
from notion_mirror.repo.state import StateItem

DATA_DIR = "data"
# Custom emojis. The name is reserved, so that no item can have the same.
EMOJIS_TSV = f"{DATA_DIR}/_emojis.tsv"
UNTITLED = "Untitled"

_NOTION_HOST = re.compile(r"(.+\.)?notion\.(so|site|com)")
_SPECIAL = re.compile(r"[\\\[\]<*`]|(?<!\w)_|_(?!\w)")


@dataclass(frozen=True)
class Item:
    """An item of the mirror."""

    entry: dict[str, Any]  # From `raw/`.
    title: str  # Exactly as in Notion.
    path: str  # Without extension. The items below it are in the folder with this name.

    @property
    def file(self) -> str:
        """Return the path of the file that links to this item lead to."""
        return self.files[0]

    @property
    def files(self) -> tuple[str, ...]:
        """Return the paths of all files of this item."""
        extensions = (".tsv", ".yaml") if self.entry["kind"] == "database" else (".md",)
        return tuple(self.path + extension for extension in extensions)

    @property
    def url(self) -> str:
        """Return the URL of this item in Notion."""
        return (self.entry.get("database") or self.entry["page"])["url"]


class Mirror:
    """All items, by the IDs that a link can contain, and the files hosted by Notion."""

    def __init__(
        self,
        entries: Iterable[dict[str, Any]],
        naming: Naming,
        files: Mapping[str, str],
        large_files: Mapping[str, int] | None = None,
        state: Mapping[str, StateItem] | None = None,
        deleted: Iterable[str] = (),
        ancestors: Iterable[dict[str, Any]] = (),
        folders: Mapping[str, str] | None = None,
    ) -> None:
        """Compute the path of every item.

        - `entries`: items to render.
        - `files`: names in `files/`, by identity.
        - `large_files`: sizes of the files that are too large for `files/`, by identity.
        - `state`: items of the last run. Those that are neither in `entries` nor in `deleted` are
          kept: they stay where they are.
        - `ancestors`: items that aren't in the mirror, but give the folders of others.
        - `folders`: known folders of parents that aren't in the mirror, by ID.
        """
        state = state or {}
        entries, ancestors, deleted = list(entries), list(ancestors), set(deleted)
        removed = deleted.union(entry["id"] for entry in entries)
        self.kept = {
            item_id: Item({"id": item_id, "kind": item.type}, item.title, item.stem)
            for item_id, item in state.items()
            if item_id not in removed
        }
        outside = {entry["id"] for entry in ancestors}
        placed = _place([*entries, *ancestors], naming, state, self.kept, folders or {})
        self.items = {item.entry["id"]: item for item in placed if item.entry["id"] not in outside}
        self._files = files
        self._large_files = large_files or {}
        # Links can contain the ID of a database. But the key of an item is its data source.
        self._databases: dict[str, Item] = {
            state[item_id].database_id: item
            for item_id, item in self.kept.items()
            if state[item_id].database_id
        }
        for item in self.items.values():
            if item.entry["kind"] == "database":
                self._databases.setdefault(parse_id(item.entry["database"]["id"]), item)

    def find(self, url: str) -> Item | None:
        """Return the item that an ID or a URL leads to, or None if it isn't in the mirror."""
        if url.startswith("http") and not is_notion_page(url):
            return None
        item_id = parse_id(url)
        return self.items.get(item_id) or self.kept.get(item_id) or self._databases.get(item_id)

    def local_file(self, url: str) -> str | None:
        """Return the path of a file hosted by Notion, or None if it wasn't downloaded."""
        name = self._files.get(file_identity(url))
        return f"{FILES_DIR}/{name}" if name else None

    def large_file_size(self, url: str) -> int | None:
        """Return the size of a file that's too large to download, or None for any other."""
        return self._large_files.get(file_identity(url))


class Links:
    """The links in one file: relative to it, except those to `files/`."""

    def __init__(self, mirror: Mirror, source: str, page_url: str | None = None) -> None:
        """Prepare the links in the file with this path, for the content of a page in Notion."""
        self._mirror = mirror
        self._source = source
        self._folder = posixpath.dirname(source)
        self._page_url = page_url

    def of_row(self, row: Item) -> "Links":
        """Return the links in the same file, for the content of a row."""
        return Links(self._mirror, self._source, row.url)

    def destination(self, url: str) -> str | None:
        """Return the relative path of the item that a URL leads to, or None if there's none."""
        item = self._mirror.find(url)
        return self.path(item.file) if item else None

    def item(self, url: str) -> str | None:
        """Return a link to the item that a URL leads to, with its current title, or None."""
        item = self._mirror.find(url)
        return link(escape_text(item.title) or UNTITLED, self.path(item.file)) if item else None

    def file(self, url: str) -> str:
        """Return the path of a file hosted by Notion, from the root of the data repo.

        Any other URL doesn't change.

        If the file isn't there, e.g. because it's too large, return the URL of the page that
        contains it: the URL of the file itself expires after an hour.
        """
        if not is_hosted_by_notion(url):
            return url
        if path := self._mirror.local_file(url):
            return f"/{path}"
        return self._page_url or url.partition("?")[0]

    def is_missing(self, url: str) -> bool:
        """Say if a URL leads to a file hosted by Notion that wasn't downloaded."""
        return is_hosted_by_notion(url) and self._mirror.local_file(url) is None

    def missing_size(self, url: str) -> str | None:
        """Return the size of a file that wasn't downloaded, if it's known."""
        size = self._mirror.large_file_size(url) if self.is_missing(url) else None
        return f"{size / 1_000_000:.0f} MB" if size else None

    def path(self, target: str) -> str:
        """Return a path relative to the folder of the file."""
        return posixpath.relpath(target, self._folder or ".")


def _place(
    entries: Iterable[dict[str, Any]],
    naming: Naming,
    state: Mapping[str, StateItem],
    kept: Mapping[str, Item],
    known_folders: Mapping[str, str],
) -> Iterator[Item]:
    """Yield all items with their path, from the top down. The paths of `kept` aren't free."""
    known_folders = {**known_folders, **{item_id: item.path for item_id, item in kept.items()}}
    entries = {entry["id"]: entry for entry in entries}
    taken: dict[str, set[str]] = defaultdict(set)  # Folder → names in it.
    taken[DATA_DIR].add(posixpath.basename(EMOJIS_TSV).partition(".")[0])
    for item in kept.values():
        folder, _, name = item.path.rpartition("/")
        taken[folder.casefold()].add(name.casefold())
    children: dict[str | None, list[dict[str, Any]]] = defaultdict(list)
    for entry in entries.values():
        parent = entry["parent_item"]
        children[parent if parent in entries or parent in known_folders else None].append(entry)

    folders = [
        (None, DATA_DIR),
        *((id_, path) for id_, path in known_folders.items() if id_ not in entries),
    ]
    while folders or children:
        if not folders:  # A loop: items moved during the reading. The next run gets it right.
            folders.append((next(iter(children)), DATA_DIR))
        parent, folder = folders.pop()
        siblings = sorted(children.pop(parent, []), key=_creation)
        titles = [title_of(entry.get("database") or entry["page"]) for entry in siblings]
        names = unique_names(
            (naming.safe_filename(title) for title in titles),
            [_current_name(entry, state) for entry in siblings],
            taken[folder.casefold()],
        )
        for entry, title, name in zip(siblings, titles, names, strict=True):
            yield Item(entry, title, f"{folder}/{name}")
            folders.append((entry["id"], f"{folder}/{name}"))


def _current_name(entry: dict[str, Any], state: Mapping[str, StateItem]) -> str | None:
    """Return the name of an item in the last run, or None if it was elsewhere."""
    item = state.get(entry["id"])
    if item is None or item.parent != entry["parent_item"]:
        return None
    return posixpath.basename(item.stem)


def _creation(entry: dict[str, Any]) -> tuple[str, str]:
    """Return the sort key of siblings: the oldest one gets the name without suffix."""
    created = (entry.get("database") or entry["page"])["created_time"]
    return created[:19], entry["id"]


def is_notion_page(url: str) -> bool:
    """Say if a URL leads to a page or a database in Notion."""
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return False
    return _NOTION_HOST.fullmatch(host) is not None and parse_id(url) is not None


def escape_text(text: str) -> str:
    """Return a plain text as Markdown on one line."""
    return _SPECIAL.sub(r"\\\g<0>", " ".join(text.split()))


def link(label: str, destination: str) -> str:
    """Return a Markdown link. The label must be Markdown."""
    return f"[{label}](<{destination}>)"
