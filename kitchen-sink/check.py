"""Test repeated runs of the tool on the real Kitchen Sink (see docs/testing.md).

The script changes the content in Notion step by step. After each step, it runs the tool in
`.sandbox/` and checks the files.

uv run --env-file .env kitchen-sink/check.py
"""

import os
import posixpath
import re
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

from create import FOLDER, WritingClient, _rich_text, connect, log

from notion_mirror.cli import run
from notion_mirror.notion.client import FatalNotionError, NotionClient, NotionError
from notion_mirror.notion.fetch import title_of
from notion_mirror.notion.ids import parse_id
from notion_mirror.repo.state import load_state
from notion_mirror.settings import SettingsError, load_token

SANDBOX = FOLDER.parent / ".sandbox"
SHARED = "data/Shared"
DATABASES = f"{SHARED}/Databases"

LOCAL_LINK = re.compile(r"\]\(<(?!https?:)([^>]+)>\)")


class CheckError(Exception):
    """The mirror isn't as expected."""


class Changes:
    """The changes, one method per step.

    Each one changes the content in Notion, then yields once for the run of the tool, and checks
    the result. Before and after the run, `self.paths` contains the paths in `data/`.
    """

    def __init__(self, client: WritingClient, root_id: str) -> None:
        """Find the page “Shared”."""
        self.paths: set[str] = set()
        self._deleted: set[str] = set()
        self._client = client
        self._shared = self._child(root_id, "Shared")
        self._root_id = root_id

    def check_connection(self) -> None:
        """Check that `.sandbox/` reads the Kitchen Sink, and not the content of a real mirror."""
        sandbox = NotionClient(load_token(), requests_per_second=1)
        if not sandbox.get(f"pages/{self._shared}"):
            raise CheckError("the connection of `.sandbox/` can't read “Shared”: wrong token?")
        if sandbox.get(f"pages/{self._root_id}"):
            raise CheckError("the connection of `.sandbox/` can read more than “Shared”")

    def edit(self) -> Iterator[None]:
        """Edit the content of a page, and only a property of a row."""
        content = {"content": "New paragraph", "position": {"type": "end"}}
        body = {"type": "insert_content", "insert_content": content}
        self._client.send("PATCH", f"pages/{self._page('Text')}/markdown", body)
        row_id = self._row("Property Types", "No Values")
        self._client.send("PATCH", f"pages/{row_id}", {"properties": {"Number": {"number": 98765}}})
        before = self.paths
        yield
        self._expect_paths(before)
        self._expect_text(f"{SHARED}/Text.md", "New paragraph")
        self._expect_text(f"{DATABASES}/Property Types/No Values.md", "Number: 98765")
        self._expect_text(f"{DATABASES}/Property Types.tsv", "\t98765\t")

    def add(self) -> Iterator[None]:
        """Add a sub-page, a row, and a database with a row."""
        self._create("New Page", {"type": "page_id", "page_id": self._page("Nested Pages")})
        source_id = self._source("Relations")["id"]
        self._create("New Row", {"type": "data_source_id", "data_source_id": source_id})
        body = {
            "parent": {"type": "page_id", "page_id": self._page("Databases")},
            "title": _rich_text("New Database"),
            "initial_data_source": {"properties": {"Name": {"title": {}}}},
        }
        source_id = self._client.send("POST", "databases", body)["data_sources"][0]["id"]
        self._create("First Row", {"type": "data_source_id", "data_source_id": source_id})
        before = self.paths
        yield
        self._expect_paths(
            before
            | {
                f"{SHARED}/Nested Pages/New Page.md",
                f"{DATABASES}/Relations/New Row.md",
                f"{DATABASES}/New Database.tsv",
                f"{DATABASES}/New Database.yaml",
                f"{DATABASES}/New Database/First Row.md",
            }
        )
        self._expect_text(f"{DATABASES}/Relations.tsv", "New Row\t")

    def rename(self) -> Iterator[None]:
        """Swap two titles, change only the case of a title, rename the target of a relation."""
        text, blocks = self._page("Text"), self._page("Blocks")
        self._rename(text, "Blocks")
        self._rename(blocks, "Text")
        self._rename(self._page("Nested Pages"), "nested pages")
        self._rename(self._row("Property Types", "Reference Target 1"), "Renamed Target")
        before = self.paths
        yield
        expected = _moved(before, f"{SHARED}/Nested Pages", f"{SHARED}/nested pages")
        rows = f"{DATABASES}/Property Types"
        self._expect_paths(_moved(expected, f"{rows}/Reference Target 1", f"{rows}/Renamed Target"))
        self._expect_text(f"{SHARED}/Blocks.md", "New paragraph")  # From step 1.
        self._expect_text(f"{DATABASES}/Relations.tsv", "Property Types/Renamed Target.md")

    def move(self) -> Iterator[None]:
        """Move a page with its sub-pages."""
        parent = {"type": "page_id", "page_id": self._page("Titles")}
        self._client.send("POST", f"pages/{self._page('nested pages')}/move", {"parent": parent})
        before = self.paths
        yield
        new = f"{SHARED}/Titles/nested pages"
        self._expect_paths(_moved(before, f"{SHARED}/nested pages", new))

    def delete(self) -> Iterator[None]:
        """Delete a page whose siblings have the same title, and a row with a sub-page."""
        page_id = self._child(self._page("Titles"), "Same Title")
        row_id = self._row("Property Types", "All Values")
        state = load_state()
        page, row = state[parse_id(page_id)], state[parse_id(row_id)]
        for item_id in (page_id, row_id):
            self._client.send("PATCH", f"pages/{item_id}", {"in_trash": True})
        before = self.paths
        self._deleted = {path for path in before if _is_at(path, row.stem)}
        yield
        self._expect_paths(before - self._deleted - {page.path})
        self._expect_text(f"{SHARED}/Lists.md", parse_id(row_id))  # The links lead to Notion.

    def restore(self) -> Iterator[None]:
        """Restore the row."""
        # Nothing lists what's in the trash. But the content of another row mentions this one.
        row_id = self._row("Property Types", "Other Values")
        for block in self._client.get_all(f"blocks/{row_id}/children"):
            for part in block[block["type"]].get("rich_text", []):
                if part["type"] == "mention":
                    target = part["mention"]["page"]["id"]
                    self._client.send("PATCH", f"pages/{target}", {"in_trash": False})
        before = self.paths
        yield
        self._expect_paths(before | self._deleted)

    def database(self) -> Iterator[None]:
        """Change the title of a database, a property name, and the sort of the first view."""
        source = self._source("Property Types")
        database_id = source["parent"]["database_id"]
        view = self._client.get_all("views", database_id=database_id)[0]
        sorts = [{"property": "Name", "direction": "ascending"}]
        self._client.send("PATCH", f"views/{view['id']}", {"sorts": sorts})
        properties = {"Text": {"name": "Renamed Text"}}
        self._client.send("PATCH", f"data_sources/{source['id']}", {"properties": properties})
        title = {"title": _rich_text("Renamed Database")}
        self._client.send("PATCH", f"databases/{database_id}", title)
        before = self.paths
        yield
        new = f"{DATABASES}/Renamed Database"
        self._expect_paths(_moved(before, f"{DATABASES}/Property Types", new))
        header, first_row, *_ = Path(f"{new}.tsv").read_text("utf-8").splitlines()
        if "Renamed Text" not in header or "All Values" not in first_row:
            raise CheckError(f"wrong columns or order in {new}.tsv")

    def nothing(self) -> Iterator[None]:
        """Change nothing: there must be no new commit."""
        before = _git("rev-parse", "HEAD")
        yield
        if _git("rev-parse", "HEAD") != before:
            raise CheckError("there's a new commit: see `git show`")

    # Checks

    def _expect_paths(self, expected: set[str]) -> None:
        """Check the paths of all files in `data/`."""
        lines = [f"missing: {path}" for path in sorted(expected - self.paths)]
        lines += [f"not expected: {path}" for path in sorted(self.paths - expected)]
        if lines:
            raise CheckError("\n".join(lines))

    def _expect_text(self, path: str, text: str) -> None:
        """Check that a file contains a text."""
        if text not in Path(path).read_text("utf-8"):
            raise CheckError(f"“{text}” isn't in {path}")

    # Finding and changing items

    def _page(self, title: str) -> str:
        """Return the ID of a page in “Shared”."""
        return self._child(self._shared, title)

    def _child(self, page_id: str, title: str) -> str:
        """Return the ID of the first page or database with this title in a page."""
        for block in self._client.get_all(f"blocks/{page_id}/children"):
            is_item = block["type"] in ("child_page", "child_database")
            if is_item and block[block["type"]]["title"] == title:
                return block["id"]
        raise NotionError(f"“{title}” not found. Run `kitchen-sink/create.py` first.")

    def _source(self, title: str) -> dict:
        """Return the data source of a database in “Databases”."""
        database_id = self._child(self._page("Databases"), title)
        source_id = self._client.send("GET", f"databases/{database_id}")["data_sources"][0]["id"]
        return self._client.send("GET", f"data_sources/{source_id}")

    def _row(self, database: str, title: str) -> str:
        """Return the ID of a row."""
        for row in self._client.post_all(f"data_sources/{self._source(database)['id']}/query", {}):
            if title_of(row) == title:
                return row["id"]
        raise NotionError(f"“{title}” not found. Run `kitchen-sink/create.py` first.")

    def _create(self, title: str, parent: dict) -> None:
        """Create a page or a row."""
        properties = {"title": {"title": _rich_text(title)}}
        body = {"parent": parent, "properties": properties, "markdown": "Text"}
        self._client.send("POST", "pages", body)

    def _rename(self, page_id: str, title: str) -> None:
        """Change the title of a page or a row."""
        properties = {"title": {"title": _rich_text(title)}}
        self._client.send("PATCH", f"pages/{page_id}", {"properties": properties})


STEPS: list[Callable[[Changes], Iterator[None]]] = [
    Changes.edit,
    Changes.add,
    Changes.rename,
    Changes.move,
    Changes.delete,
    Changes.restore,
    Changes.database,
    Changes.nothing,
]


def _is_at(path: str, stem: str) -> bool:
    """Say if a file belongs to the item with this path, or to an item below it."""
    return path.startswith((f"{stem}.", f"{stem}/"))


def _moved(paths: set[str], old: str, new: str) -> set[str]:
    """Return the paths after an item has moved, with everything below it."""
    return {new + path.removeprefix(old) if _is_at(path, old) else path for path in paths}


def _git(*arguments: str) -> str:
    """Return the output of a Git command."""
    return subprocess.run(
        ["git", *arguments], capture_output=True, text=True, check=True
    ).stdout.strip()


def _run_tool() -> set[str]:
    """Run the tool, and check what must always be true. Return the paths in `data/`."""
    if run([]) != 0:
        raise CheckError("the tool ended with an error")
    paths = {
        Path(folder, name).as_posix()
        for folder, _, names in os.walk("data")
        for name in names
        if not name.startswith(".")
    }
    # With the exact case, which macOS ignores.
    committed = _git("ls-tree", "-r", "-z", "--name-only", "HEAD", "data").split("\0")
    if difference := paths ^ {path for path in committed if path and ".gitkeep" not in path}:
        raise CheckError(f"not the same in Git and on the disk: {sorted(difference)}")
    files = {f"files/{name}" for name in os.listdir("files")}
    for path in paths:
        if path.endswith(".md"):
            for link in LOCAL_LINK.findall(Path(path).read_text("utf-8")):
                target = posixpath.normpath(posixpath.join(posixpath.dirname(path), link))
                target = target.removeprefix("/")  # `/files/…` starts from the root of the repo.
                if target not in paths | files:
                    raise CheckError(f"broken link in {path}: {link}")
    return paths


def main() -> int:
    """Do all steps. Stop at the first problem. Return the exit code."""
    client, root_id = connect()
    os.chdir(SANDBOX)
    name = "Connection"
    try:
        changes = Changes(client, root_id)
        changes.check_connection()
        name = "First run"
        changes.paths = _run_tool()
        for number, step in enumerate(STEPS, start=1):
            name = f"Step {number}: {step.__doc__}"
            log.info("\n%s\n", name)
            check = step(changes)
            next(check)
            changes.paths = _run_tool()
            next(check, None)
    except (NotionError, FatalNotionError, SettingsError, CheckError) as error:
        log.error("\n❌ %s\n%s", name, error)
        return 1
    log.info(
        "\n✅ All steps are right. Run `kitchen-sink/create.py` to get the original content back."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
