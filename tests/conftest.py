"""A small fake Notion, served through mocked HTTP requests."""

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from notion_mirror.notion.client import API_URL, NotionClient

WORKSPACE = {"type": "workspace", "workspace": True}


def make_id(number: int) -> str:
    """Return an ID like the API does, with dashes."""
    return f"{number:08x}-0000-4000-8000-{number:012x}"


def short_id(number: int) -> str:
    """Return an ID like the tool does, without dashes."""
    return make_id(number).replace("-", "")


def url(number: int) -> str:
    """Return the URL of an item, with a title like in Notion."""
    return f"https://www.notion.so/Some-Title-{short_id(number)}"


def in_page(number: int) -> dict:
    """Return the `parent` of an item in a page."""
    return {"type": "page_id", "page_id": make_id(number)}


def in_block(number: int) -> dict:
    """Return the `parent` of an item in a block."""
    return {"type": "block_id", "block_id": make_id(number)}


def in_source(number: int) -> dict:
    """Return the `parent` of an item in a data source."""
    return {"type": "data_source_id", "data_source_id": make_id(number)}


def rich_text(text: str) -> list[dict]:
    """Return a text in the format of the API."""
    return [{"type": "text", "plain_text": text}]


class FakeNotion:
    """Notion content in memory, and the answers of the API to read it."""

    def __init__(self) -> None:
        """Start with an empty workspace."""
        self.objects: dict[str, dict] = {}  # Path → response.
        self.in_search: list[dict] = []
        self.rows: dict[str, list[dict]] = {}
        self.queries: list[dict] = []
        self.requests: list[str] = []

    def page(
        self, number: int, parent: dict, markdown: str = "", search: bool = False, **extra: Any
    ) -> dict:
        """Create a page, row or template. Search only returns it with `search`."""
        page = {
            "object": "page",
            "id": make_id(number),
            "parent": parent,
            "url": url(number),
            "created_time": "2026-12-24T09:00:00.000Z",
            "last_edited_time": "2026-12-24T10:00:00.000Z",
            "icon": None,
            "cover": None,
            "properties": {
                "Name": {"id": "title", "type": "title", "title": rich_text(f"Page {number}")}
            },
            **extra,
        }
        self.objects[f"/pages/{short_id(number)}"] = page
        self.markdown(number, markdown)
        if search:
            self.in_search.append(page)
        return page

    def markdown(self, number: int, markdown: str, **extra: Any) -> None:
        """Set the content of a page or block."""
        self.objects[f"/pages/{short_id(number)}/markdown"] = {"markdown": markdown, **extra}

    def block(self, number: int, kind: str, parent: dict, **value: Any) -> None:
        """Create a block."""
        self.objects[f"/blocks/{short_id(number)}"] = {"type": kind, kind: value, "parent": parent}

    def database(
        self, number: int, parent: dict, rows: list[dict] = (), search: bool = False, **extra: Any
    ) -> None:
        """Create database `number`, with data source `number + 1`."""
        source = {
            "object": "data_source",
            "id": make_id(number + 1),
            "parent": {"type": "database_id", "database_id": make_id(number)},
            "database_parent": parent,
            "last_edited_time": "2026-12-24T10:00:00.000Z",
            "title": rich_text("Source"),
            "properties": {
                "Name": {"id": "title", "type": "title", "title": {}},
                "Done": {"id": "a%3Ab", "type": "checkbox", "checkbox": {}},
            },
            **extra,
        }
        self.objects[f"/databases/{short_id(number)}"] = {
            "object": "database",
            "id": make_id(number),
            "parent": parent,
            "title": rich_text(f"Database {number}"),
            "url": url(number),
            "created_time": "2026-12-24T09:00:00.000+00:00",
            "last_edited_time": "2026-12-24T10:00:00.000+00:00",
            "data_sources": [{"id": source["id"], "name": "Source"}],
        }
        self.objects[f"/data_sources/{short_id(number + 1)}"] = source
        self.objects[f"/data_sources/{short_id(number + 1)}/templates"] = {"templates": []}
        self.rows[short_id(number + 1)] = list(rows)
        if search:
            self.in_search.append(source)

    def view(self, database: int, number: int, source: int, **extra: Any) -> None:
        """Add a view to a database. It shows the given data source."""
        views = self.objects.setdefault(f"/views?{short_id(database)}", {"results": []})
        views["results"].append({"id": make_id(number)})
        self.objects[f"/views/{make_id(number)}"] = {
            "id": make_id(number),
            "data_source_id": make_id(source),
            **extra,
        }

    def respond(self, request: httpx.Request) -> httpx.Response:
        """Answer a request like the API does, and record it."""
        path = request.url.path.removeprefix("/v1")
        self.requests.append(path)
        if path == "/search":
            return httpx.Response(200, json={"results": self.in_search, "has_more": False})
        if path == "/custom_emojis":
            return httpx.Response(200, json=self.objects.get(path, {"results": []}))
        if match := re.fullmatch(r"/data_sources/(\w+)/query", path):
            self.queries.append(
                json.loads(request.content)
                | {"properties": request.url.params.get_list("filter_properties")}
            )
            return httpx.Response(200, json={"results": self.rows[match[1]], "has_more": False})
        if path == "/views":
            path = f"/views?{request.url.params['database_id']}"
            return httpx.Response(200, json=self.objects.get(path, {"results": []}))
        response = self.objects.get(path)
        if isinstance(response, httpx.Response):
            return response
        return httpx.Response(200, json=response) if response else httpx.Response(404, json={})


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add the option that accepts a new output (see `testing.md`)."""
    parser.addoption("--update-golden", action="store_true", help="update the expected files")


@pytest.fixture(autouse=True)
def data_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Run each test in an empty data repo, without any real token or Git settings."""
    monkeypatch.chdir(tmp_path)
    Path(".notion-mirror").mkdir()
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    # Without this, Git still reads `~/.config/git/ignore`.
    monkeypatch.setenv("XDG_CONFIG_HOME", os.devnull)
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.com")
    subprocess.run(["git", "init", "--quiet", "--initial-branch=main"], check=True)
    # The tests can run on GitHub themselves.
    for name in ("ACTIONS", "EVENT_NAME", "OUTPUT", "STEP_SUMMARY"):
        monkeypatch.delenv(f"GITHUB_{name}", raising=False)
    monkeypatch.delenv("NOTION_TOKEN", raising=False)
    return tmp_path


@pytest.fixture
def http() -> respx.MockRouter:
    """Mocked HTTP. Any unexpected request fails."""
    with respx.mock(assert_all_called=False) as router:
        yield router


@pytest.fixture
def notion(http: respx.MockRouter) -> FakeNotion:
    """An empty fake Notion that answers all API requests."""
    fake = FakeNotion()
    http.route(url__startswith=API_URL).mock(side_effect=fake.respond)
    return fake


@pytest.fixture
def client() -> NotionClient:
    """A client without speed limit."""
    return NotionClient("secret", requests_per_second=100_000)
