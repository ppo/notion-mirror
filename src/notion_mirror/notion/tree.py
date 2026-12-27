"""Walk the tree of pages and databases, from the top down."""

import logging
from collections import Counter
from collections.abc import Callable, Container, Iterable, Mapping
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import Lock
from typing import Any

from notion_mirror.notion.client import FatalNotionError, NotionClient, NotionError, Stopped
from notion_mirror.notion.fetch import (
    MAX_FILTER_PROPERTIES,
    complete_properties,
    find_children,
    read_markdown,
)
from notion_mirror.notion.icons import add_icon_links
from notion_mirror.notion.ids import notion_url, parse_id
from notion_mirror.repo.state import StateItem

WORKERS = 4

DEFAULT_SORTS = [{"timestamp": "created_time", "direction": "ascending"}]

# Type of a parent → API path to retrieve it.
PARENT_PATHS = {
    "page_id": "/pages",
    "database_id": "/databases",
    "data_source_id": "/data_sources",
    "block_id": "/blocks",
}

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Task:
    """An item to read."""

    kind: str  # "page", "template", "row" or "database"
    id: str  # For a database: the database ID, not the data source ID.
    found_in: str | None = None  # ID of the item that contains it, if known.
    page: dict | None = field(default=None, compare=False)  # Rows: already read by the query.


@dataclass
class Result:
    """What a task produced."""

    entries: list[dict] = field(default_factory=list)
    tasks: list[Task] = field(default_factory=list)
    in_scope: bool = True


class Walk:
    """Read everything that's shared with the integration, or only some pages and their content.

    The API calls run in worker threads. The attributes are only changed by the main thread.
    """

    def __init__(
        self,
        client: NotionClient,
        exclude: Iterable[str],
        on_entry: Callable[[dict[str, Any]], None],
        on_progress: Callable[["Walk"], None] = lambda walk: None,
    ) -> None:
        """Prepare a walk. `read_everything` or `read_only` starts it."""
        self.counts: Counter[str] = Counter()  # Items read, per kind.
        self.seen: set[str] = set()  # IDs of the items read, in `.raw/`.
        self.errors: list[str] = []
        self.moved: dict[str, str | None] = {}  # Item → its real parent (see `_fix_places`).
        self._client = client
        self._excluded = set(exclude)
        self._on_entry = on_entry  # Runs in a worker thread, right after an item was read.
        self._on_progress = on_progress
        self._started: set[str] = set()
        self._scoped = False
        self._containers: dict[str, set[str]] = {}  # Item → the items that lead to it.
        self._in_block: dict[str, dict] = {}  # Item inside a block → its parent.
        self._blocks: dict[str, dict | None] = {}
        self._sources: dict[str, tuple[dict | None, list[str]]] = {}
        self._sources_lock = Lock()  # So that two workers don't read the same data source.

    # Entry points

    def read_everything(self) -> None:
        """Read everything that's shared with the integration."""
        found = self._client.post_all("/search", {})
        tops = [item for item in found if _is_top_level(item)]
        self._run([_task_from_search(item) for item in tops])
        # Items that nothing leads to, e.g. because their parent isn't shared.
        self._run([_task_from_search(item) for item in found if self._is_missing(item)])
        self._fix_places()

    def read_only(self, item_ids: Iterable[str], known: Container[str] = ()) -> None:
        """Read only the given items and what's below them.

        An item that isn't found is an error, unless it's `known`: then it was deleted.
        """
        self._scoped = True
        tasks = []
        for item_id in item_ids:
            if task := self._task_from_id(item_id):
                tasks.append(task)
            elif item_id not in known:
                raise FatalNotionError(f"{notion_url(item_id)} doesn't exist, or isn't shared")
        self._run(tasks)
        self._fix_places()

    def find_deleted(
        self, item_ids: Iterable[str], known: Mapping[str, StateItem], limit: int | None = None
    ) -> set[str]:
        """Return which ones of the items that weren't found are really gone.

        A page can move during the walk. So the others are read now, with what's below them.
        Above the limit, the search stops: nothing will be deleted anyway.
        """
        deleted: set[str] = set()
        # Parents first: reading one also finds what's below it.
        for item_id in sorted(item_ids, key=lambda id_: (known[id_].path.count("/"), id_)):
            if limit is not None and len(deleted) > limit:
                break
            if item_id in self.seen:
                continue
            item = known[item_id]
            task_id = item.database_id or item_id
            try:
                is_gone = self._was_excluded(item_id, known) or not self._exists(item_id, item)
            except NotionError as error:
                self.errors.append(f"{item.type} {notion_url(task_id)}: {error}")
                continue
            if is_gone:
                deleted.add(item_id)
            else:
                self._started.discard(task_id)
                kind = "database" if item.database_id else "page"  # Finds out if it's a row.
                self._run([Task(kind, task_id)])
        self._fix_places()
        return deleted

    def ancestors(self, parents: Iterable[str | None], known: Container[str]) -> list[dict]:
        """Return the items above the given parents, up to a known one or to the top.

        Only what's needed to know their name. Items that aren't shared are left out.
        """
        result: dict[str, dict] = {}
        pending = list(parents)
        while pending:
            item_id = pending.pop()
            if item_id is None or item_id in known or item_id in self.seen or item_id in result:
                continue
            kind, item = "page", self._look_up("pages", item_id)
            if item is None and (source := self._look_up("data_sources", item_id)):
                kind = "database"
                item = self._look_up("databases", parse_id(source["parent"]["database_id"]))
            if item:
                parent = self._parent_item(item["parent"])
                result[item_id] = {"id": item_id, "kind": kind, "parent_item": parent, kind: item}
                pending.append(parent)
        return list(result.values())

    def _fix_places(self) -> None:
        """Find the real parent of the pages that several items lead to.

        Normally, a page inside a block belongs to the page that led to it. But a page inside a
        synced block appears in all copies of the block.
        """
        for item_id, parent in self._in_block.items():
            if len(self._containers.get(item_id, ())) > 1:
                self.moved[item_id] = self._parent_item(parent)

    def _is_missing(self, item: dict) -> bool:
        """Say if the walk didn't reach an item from Search, although it should be read."""
        item_id = parse_id(item["id"])
        if item_id in self.seen or item_id in self._started or item.get("in_trash"):
            return False
        return not self._is_excluded(item_id) and not self._is_below_excluded(item["parent"])

    def _task_from_id(self, item_id: str) -> Task | None:
        """Return the task for the ID of a page, database or data source. None if not found."""
        if self._look_up("pages", item_id):
            return Task("page", item_id)
        if self._look_up("databases", item_id):
            return Task("database", item_id)
        if source := self._look_up("data_sources", item_id):
            return _task_from_search(source)
        return None

    def _look_up(self, endpoint: str, item_id: str) -> dict | None:
        """Return an object, or None if it doesn't exist or is of another type."""
        try:
            return self._client.get(f"/{endpoint}/{item_id}")
        except NotionError:
            return None

    # Main loop

    def _run(self, tasks: list[Task]) -> None:
        """Do the tasks in parallel, then those that they lead to, until none is left."""
        with ThreadPoolExecutor(WORKERS) as pool:
            running: dict[Future[Result], Task] = {}
            try:
                self._submit(pool, running, tasks)
                while running:
                    done, _ = wait(running, return_when=FIRST_COMPLETED)
                    for future in done:
                        self._handle(running.pop(future), future, pool, running)
                    self._on_progress(self)
            except BaseException:
                self._client.stop()
                pool.shutdown(cancel_futures=True)
                raise

    def _submit(
        self, pool: ThreadPoolExecutor, running: dict[Future[Result], Task], tasks: list[Task]
    ) -> None:
        """Start the tasks, except for items that are excluded or already started."""
        for task in tasks:
            if task.found_in:
                self._containers.setdefault(task.id, set()).add(task.found_in)
            if task.id not in self._started and not self._is_excluded(task.id):
                self._started.add(task.id)
                running[pool.submit(self._read, task)] = task

    def _handle(
        self,
        task: Task,
        future: Future[Result],
        pool: ThreadPoolExecutor,
        running: dict[Future[Result], Task],
    ) -> None:
        """Record the result of a task, and start the tasks that it leads to."""
        try:
            result = future.result()
        except (FatalNotionError, Stopped):
            raise
        except Exception as error:  # One item must not stop the whole run.
            log.debug("Error in %s", task, exc_info=error)
            self.errors.append(f"{task.kind} {notion_url(task.id)}: {error}")
            return
        if not result.in_scope:
            self._started.discard(task.id)  # Its real parent may still lead to it.
            return
        for entry in result.entries:
            self.seen.add(entry["id"])
            self.counts[entry["kind"]] += 1
            parent = entry["page"]["parent"] if "page" in entry else {}
            if parent.get("type") == "block_id":
                self._in_block[entry["id"]] = parent
        self._submit(pool, running, result.tasks)

    # Reading (worker threads)

    def _read(self, task: Task) -> Result:
        """Read the item of a task, and pass its entries to `on_entry`."""
        log.info("Reading %s %s", task.kind, notion_url(task.id))
        result = self._read_database(task) if task.kind == "database" else self._read_page(task)
        for entry in result.entries:
            self._on_entry(entry)
        return result

    def _read_page(self, task: Task) -> Result:
        """Read a page, row or template."""
        page = task.page or self._client.get(f"/pages/{task.id}")
        if page is None or page.get("in_trash"):
            return Result()
        parent = self._parent_item(page["parent"], task.found_in)
        if not self._belongs_here(parent, task):
            return Result(in_scope=False)
        fetched_at = _now()
        kind = task.kind
        if kind == "page" and page["parent"]["type"] == "data_source_id":
            # A row or template that its database didn't lead to, e.g. a `PAGE` argument.
            kind = "row"
            source, template_ids = self._source(parent)
            if source:
                complete_properties(self._client, page, source["properties"])
            if task.id in template_ids:
                kind = "template"
        markdown = add_icon_links(self._client, task.id, read_markdown(self._client, task.id))
        entry = {
            "id": task.id,
            "kind": kind,
            "parent_item": parent,
            "last_edited_time": page["last_edited_time"],
            "fetched_at": fetched_at,
            "page": page,
            "markdown": markdown,
        }
        children = [Task(child.kind, child.id, task.id) for child in find_children(markdown)]
        return Result([entry], children)

    def _read_database(self, task: Task) -> Result:
        """Read a database, with one entry per data source."""
        database = self._client.get(f"/databases/{task.id}")
        if database is None:
            log.info("Not shared: %s", notion_url(task.id))
            return Result()
        if database.get("in_trash"):
            return Result()
        parent = self._parent_item(database["parent"])
        if not self._belongs_here(parent, task):
            return Result(in_scope=False)
        if len(database["data_sources"]) > 1:
            log.warning("Database with several data sources: %s", notion_url(task.id))
        result = Result()
        for reference in database["data_sources"]:
            source_id = parse_id(reference["id"])
            if self._is_excluded(source_id):
                continue
            source, template_ids = self._source(source_id)
            if source is None or parse_id(source["parent"]["database_id"]) != task.id:
                # Its rows belong to the original database, which has its own place in the tree.
                log.info("Linked database: %s", notion_url(task.id))
                continue
            entry, tasks = self._read_data_source(source, task.id)
            result.entries.append({**entry, "parent_item": parent, "database": database})
            result.tasks += tasks
            result.tasks += [Task("template", id_, source_id) for id_ in template_ids]
        return result

    def _read_data_source(self, source: dict, database_id: str) -> tuple[dict, list[Task]]:
        """Return the entry of a data source, and the tasks for the items in it."""
        fetched_at = _now()
        source_id = parse_id(source["id"])
        view = self._first_view(source_id, self._client.get_all("/views", database_id=database_id))
        items = self._query(source_id, source["properties"], view)

        rows: list[Task] = []
        nested: list[Task] = []
        for item in items:
            if item["object"] == "data_source":  # In a wiki.
                item = item if "parent" in item else self._client.get(f"/data_sources/{item['id']}")
                nested += [_task_from_search(item)] if item else []
                continue
            complete_properties(self._client, item, source["properties"])
            rows.append(Task("row", parse_id(item["id"]), source_id, item))
        entry = {
            "id": source_id,
            "kind": "database",
            "last_edited_time": source["last_edited_time"],
            "fetched_at": fetched_at,
            "data_source": source,
            "view": view,
            "rows": [row.id for row in rows if not self._is_excluded(row.id)],
        }
        return entry, [*rows, *nested]

    def _source(self, source_id: str) -> tuple[dict | None, list[str]]:
        """Return a data source, or None, and the IDs of its templates. Read them only once."""
        with self._sources_lock:
            if source_id not in self._sources:
                path = f"/data_sources/{source_id}"
                source = self._client.get(path)
                templates = self._client.get_all(f"{path}/templates", "templates") if source else []
                self._sources[source_id] = source, [parse_id(item["id"]) for item in templates]
            return self._sources[source_id]

    def _first_view(self, source_id: str, views: list[dict]) -> dict | None:
        """Return the first view of this data source. A database can also show others."""
        for reference in views:
            view = self._client.get(f"/views/{reference['id']}")
            if view and parse_id(view.get("data_source_id") or "") == source_id:
                return view
        return None

    def _query(self, source_id: str, schema: dict[str, dict], view: dict | None) -> list[dict]:
        """Return all rows with all their properties, in the order of the view."""
        if len(schema) > MAX_FILTER_PROPERTIES:
            raise NotionError(f"more than {MAX_FILTER_PROPERTIES} properties")
        path = f"/data_sources/{source_id}/query"
        # Without this list, Notion only returns the titles.
        properties = [prop["id"] for prop in schema.values()]
        title = next(name for name, prop in schema.items() if prop["type"] == "title")
        default_sorts = [{"property": title, "direction": "ascending"}, *DEFAULT_SORTS]
        if sorts := (view or {}).get("sorts"):
            try:
                return self._client.post_all(path, {"sorts": sorts}, filter_properties=properties)
            except NotionError as error:
                log.warning("%s: sort of the first view not used: %s", notion_url(source_id), error)
        return self._client.post_all(path, {"sorts": default_sorts}, filter_properties=properties)

    # Place in the tree

    def _parent_item(self, parent: dict, found_in: str | None = None) -> str | None:
        """Return the ID of the parent page or data source. None at the top of the workspace."""
        if parent["type"] == "block_id" and found_in:
            return found_in
        while parent["type"] == "block_id":
            block = self._block(parse_id(parent["block_id"]))
            if block is None:
                return None
            parent = block["parent"]
        if parent["type"] == "database_id" and parent.get("data_source_id"):
            return parse_id(parent["data_source_id"])
        value = parent.get(parent["type"])
        return parse_id(value) if isinstance(value, str) else None

    def _block(self, block_id: str) -> dict | None:
        """Return a block, or None if it isn't found. The result is kept for the next time."""
        if block_id not in self._blocks:
            self._blocks[block_id] = self._client.get(f"/blocks/{block_id}")
        return self._blocks[block_id]

    def _belongs_here(self, parent: str | None, task: Task) -> bool:
        """Say if an item is in scope, although another page than its parent can lead to it.

        Examples: a view of a database that's in another page, a copy of a synced block.
        """
        if task.found_in is None or parent == task.found_in:
            return True
        return not self._scoped and not self._is_below_excluded(
            {"type": "page_id", "page_id": parent}
        )

    def _exists(self, item_id: str, item: StateItem) -> bool:
        """Say if an item is still in Notion: shared, and not in the trash or the archive."""
        paths = [f"/pages/{item_id}"]
        if item.database_id:
            paths = [f"/databases/{item.database_id}", f"/data_sources/{item_id}"]
        data: dict = {}
        for path in paths:
            data = self._client.get(path) or {}
            if not data or data.get("in_trash") or data.get("is_archived"):
                return False
        return not self._is_in_trash(data.get("database_parent") or data["parent"])

    def _is_in_trash(self, parent: dict) -> bool:
        """Say if a parent, or anything above it, is in the trash."""
        while path := PARENT_PATHS.get(parent["type"]):
            item_id = parse_id(parent[parent["type"]])
            if item_id in self.seen:
                return False
            item = self._client.get(f"{path}/{item_id}")
            if item is None:  # A page can be shared without its parent, but a block can't.
                return parent["type"] == "block_id"
            if item.get("in_trash"):
                return True
            parent = item.get("database_parent") or item["parent"]
        return False

    def _was_excluded(self, item_id: str, known: Mapping[str, StateItem]) -> bool:
        """Say if an item of the last run, or anything above it, is excluded now."""
        while item := known.get(item_id):
            if self._is_excluded(item_id) or self._is_excluded(item.database_id):
                return True
            item_id = item.parent
        return False

    def _is_excluded(self, item_id: str | None) -> bool:
        """Say if an item itself is excluded."""
        return item_id in self._excluded

    def _is_below_excluded(self, parent: dict) -> bool:
        """Say if a parent, or anything above it, is excluded."""
        if not self._excluded:
            return False
        item_id = self._parent_item(parent)
        while item_id and item_id not in self.seen:
            if self._is_excluded(item_id):
                return True
            item = self._look_up("pages", item_id)
            if item is None:
                source = self._look_up("data_sources", item_id)
                if source is None:
                    return False
                if self._is_excluded(parse_id(source["parent"].get("database_id") or "")):
                    return True
                item = {"parent": source["database_parent"]}
            item_id = self._parent_item(item["parent"])
        return False


def shared_tops(client: NotionClient) -> list[dict]:
    """Return the items at the top of the workspace.

    Without any, return those whose parent isn't found, because only a sub-page can be shared.
    """
    found = client.post_all("/search", {})
    ids = {parse_id(item["id"]) for item in found}
    ids |= {parse_id(item["parent"].get("database_id") or "") for item in found}
    return [item for item in found if _is_top_level(item)] or [
        item
        for item in found
        if not ids & _parent_ids(item) and not _is_in_shared_block(client, item)
    ]


def _parent_ids(item: dict) -> set[str | None]:
    """Return the IDs in the `parent` of an item from Search."""
    parent = item.get("database_parent") or item["parent"]
    return {parse_id(value) for key, value in parent.items() if key.endswith("_id")}


def _is_in_shared_block(client: NotionClient, item: dict) -> bool:
    """Say if an item is in a block that the token can read, e.g. a column of a shared page."""
    parent = item.get("database_parent") or item["parent"]
    if parent["type"] != "block_id":
        return False
    return client.get(f"/blocks/{parse_id(parent['block_id'])}") is not None


def _is_top_level(item: dict) -> bool:
    """Say if an item from Search is at the top of the workspace."""
    parent = item.get("database_parent") or item["parent"]
    return parent["type"] == "workspace"


def _task_from_search(item: dict) -> Task:
    """Search and wikis return data sources. The walk starts from their database."""
    if item["object"] == "data_source":
        return Task("database", parse_id(item["parent"]["database_id"]))
    return Task("page", parse_id(item["id"]))


def _now() -> str:
    """Return the current time in UTC, as text."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
