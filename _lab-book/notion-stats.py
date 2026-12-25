# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx"]
# ///
"""Count what a Notion integration can see, and check whether Search finds everything.

Read-only on Notion. Prints the report and saves it as `.GI/notion-stats.txt`
(git-ignored). The report contains titles only for items that Search or the walk misses.

    uv run _lab-book/notion-stats.py

The token comes from `NOTION_TOKEN`, otherwise the script asks for it.
"""

import os
import re
import time
from collections import Counter
from datetime import datetime
from getpass import getpass
from pathlib import Path

import httpx

REPORTS_DIR = Path(__file__).parents[1] / ".GI"
REPORT_FILE = REPORTS_DIR / "notion-stats.txt"

API = "https://api.notion.com/v1"
MIN_INTERVAL = 60 / 170  # Notion allows 180 requests/min.
MAX_ATTEMPTS = 6
RETRY_STATUSES = {429, 500, 502, 503, 504, 529}

ID_AT_END = re.compile(r"[0-9a-f]{8}-?(?:[0-9a-f]{4}-?){3}[0-9a-f]{12}$")
TAG = re.compile(r"<(page|database)\b([^>]*)>([^<]*)")
URL_ATTRIBUTE = re.compile(r'\burl="([^"]+)"')
UNKNOWN = re.compile(r'<unknown\b[^>]*?(?:alt="([^"]*)")?\s*/?>')
FILE_URL = re.compile(
    r"https://(?:prod-files-secure\.|file\.notion\.so|[^/\s\"'<>()]*notion-static\.com"
    r"|s3[^/\s\"'<>()]*amazonaws\.com/[^/\s\"'<>()]*notion)[^\s\"'<>()]*"
)


class Notion:
    """Minimal API client: throttling, retries, call counter."""

    def __init__(
        self, token: str, transport: httpx.BaseTransport | None = None
    ) -> None:
        self.http = httpx.Client(
            headers={
                "Authorization": f"Bearer {token}",
                "Notion-Version": "2026-12-01",
            },
            timeout=60,
            transport=transport,
        )
        self.calls = 0
        self.last_call = 0.0

    def request(self, method: str, path: str, **kwargs) -> dict | None:
        """Return the JSON response, or None when the object isn't accessible."""
        for attempt in range(MAX_ATTEMPTS):
            time.sleep(max(0, self.last_call + MIN_INTERVAL - time.monotonic()))
            self.last_call = time.monotonic()
            self.calls += 1
            try:
                response = self.http.request(method, API + path, **kwargs)
            except httpx.TransportError:
                if attempt == MAX_ATTEMPTS - 1:
                    raise
                time.sleep(2**attempt)
                continue
            if response.status_code in RETRY_STATUSES and attempt < MAX_ATTEMPTS - 1:
                time.sleep(float(response.headers.get("Retry-After", 2**attempt)))
                continue
            if response.status_code in (400, 404):
                return None
            if response.status_code == 401:
                raise SystemExit("Notion refused the token.")
            response.raise_for_status()
            return response.json()
        return None

    def paginate(self, path: str, body: dict, params: list | None = None):
        """Yield all results of a paginated POST endpoint. Return whether the list is complete."""
        cursor = None
        while True:
            page_body = (
                body | {"page_size": 100} | ({"start_cursor": cursor} if cursor else {})
            )
            data = self.request("POST", path, json=page_body, params=params)
            if data is None:
                return False
            yield from data["results"]
            if (data.get("request_status") or {}).get("type") == "incomplete":
                return False
            if not data.get("has_more"):
                return True
            cursor = data["next_cursor"]


def normalize_id(value: str) -> str | None:
    """Extract the ID from an ID or a Notion URL, without dashes."""
    match = ID_AT_END.search(re.split(r"[?#]", value)[0].lower())
    return match.group().replace("-", "") if match else None


def title_of(item: dict) -> str:
    title = item.get("title")
    if title is None:
        properties = item.get("properties", {}).values()
        title = next((p["title"] for p in properties if p.get("type") == "title"), [])
    return "".join(part.get("plain_text", "") for part in title) or "Untitled"


class Walk:
    """Read the whole tree, from the top-level pages down."""

    def __init__(self, notion: Notion) -> None:
        self.notion = notion
        self.pages: dict[str, str] = {}
        self.rows: dict[str, str] = {}
        self.databases: dict[str, str] = {}  # data source ID → title
        self.seen_databases: set[str] = set()
        self.files: set[str] = set()
        self.unknown: Counter[str] = Counter()
        self.truncated = 0
        self.inaccessible = 0
        self.incomplete: list[str] = []
        self.queue: list[tuple[str, str, str]] = []  # kind, ID, title

    def run(self) -> None:
        while self.queue:
            kind, item_id, title = self.queue.pop()
            if kind == "page":
                self.read_page(item_id, title)
            elif kind == "database":
                self.read_database(item_id, title)
            else:
                self.read_data_source(item_id, title)

    def has(self, item_id: str) -> bool:
        return (
            item_id in self.pages or item_id in self.rows or item_id in self.databases
        )

    def read_page(self, page_id: str, title: str) -> None:
        if page_id in self.pages:
            return
        if page_id not in self.rows:
            self.pages[page_id] = title
        self.progress()
        data = self.notion.request(
            "GET", f"/pages/{page_id}/markdown", params={"markdown_version": "v2"}
        )
        if data is None:
            self.pages.pop(page_id, None)
            self.inaccessible += 1
            return
        markdown = data["markdown"]
        self.truncated += data["truncated"]
        self.unknown.update(alt or "?" for alt in UNKNOWN.findall(markdown))
        self.add_files(markdown)
        for kind, attributes, label in TAG.findall(markdown):
            url = URL_ATTRIBUTE.search(attributes)
            child_id = normalize_id(url.group(1)) if url else None
            if child_id and not self.has(child_id):
                self.queue.append((kind, child_id, label.strip() or "Untitled"))

    def read_database(self, database_id: str, title: str) -> None:
        if database_id in self.seen_databases:
            return
        self.seen_databases.add(database_id)
        data = self.notion.request("GET", f"/databases/{database_id}")
        if data is None:  # Linked view, or not shared.
            self.inaccessible += 1
            return
        self.add_files(str([data.get("icon"), data.get("cover")]))
        for source in data["data_sources"]:
            self.queue.append(
                ("data_source", normalize_id(source["id"]), title_of(data))
            )

    def read_data_source(self, source_id: str, title: str) -> None:
        if source_id in self.databases:
            return
        source = self.notion.request("GET", f"/data_sources/{source_id}")
        if source is None:
            self.inaccessible += 1
            return
        self.databases[source_id] = title
        file_properties = [
            ("filter_properties", prop["id"])
            for prop in source["properties"].values()
            if prop["type"] == "files"
        ]
        results = self.notion.paginate(
            f"/data_sources/{source_id}/query", {}, params=file_properties or None
        )
        while True:
            try:
                row = next(results)
            except StopIteration as end:
                if not end.value:
                    self.incomplete.append(title)
                break
            row_id = normalize_id(row["id"])
            if row["object"] == "data_source":  # Wiki.
                self.queue.append(("data_source", row_id, title_of(row)))
            elif row_id not in self.rows:
                self.pages.pop(row_id, None)
                self.rows[row_id] = title_of(row)
                self.add_files(str(row))
                self.queue.append(("page", row_id, title_of(row)))

    def add_files(self, text: str) -> None:
        self.files.update(url.split("?")[0] for url in FILE_URL.findall(text))

    def progress(self) -> None:
        counts = f"{len(self.pages)} pages, {len(self.rows)} rows, {len(self.databases)} databases"
        print(f"\r{counts} – {self.notion.calls} API calls", end="   ", flush=True)


def main(notion: Notion) -> None:
    print("1. Search…")
    results = notion.paginate("/search", {})
    found: dict[str, dict] = {}
    complete = None
    while complete is None:
        try:
            item = next(results)
            found[normalize_id(item["id"])] = item
        except StopIteration as end:
            complete = bool(end.value)
    search_calls = notion.calls

    walk = Walk(notion)
    for item_id, item in found.items():
        parent = item["parent"]
        parent_id = normalize_id(str(parent.get(parent["type"])))
        walk.add_files(str([item.get("icon"), item.get("cover")]))
        # Start from the top-level items. The content of the pages leads to all others.
        if item["object"] == "data_source":
            if item.get("database_parent", {}).get("type") == "workspace":
                walk.queue.append(("data_source", item_id, title_of(item)))
        elif parent["type"] == "workspace" or (
            parent["type"] == "page_id" and parent_id not in found
        ):
            walk.queue.append(("page", item_id, title_of(item)))

    print("2. Walk… (Ctrl-C to stop and see partial results)")
    start, calls_before = time.monotonic(), notion.calls
    stopped_by: BaseException | None = None
    not_walked: list[tuple[str, str]] = []
    try:
        walk.run()
        # Items that Search knows, but that no page or database leads to.
        for item_id, item in found.items():
            if not walk.has(item_id):
                not_walked.append((item_id, title_of(item)))
                kind = "page" if item["object"] == "page" else "data_source"
                walk.queue.append((kind, item_id, title_of(item)))
                walk.run()
    except (KeyboardInterrupt, Exception) as error:  # noqa: BLE001
        stopped_by = (
            error  # Save the partial report first. Errors are raised at the end.
        )
    minutes = (time.monotonic() - start) / 60
    speed = (notion.calls - calls_before) / minutes if minutes else 0

    walk.progress()
    pages, rows, databases = len(walk.pages), len(walk.rows), len(walk.databases)
    everything = walk.pages | walk.rows | walk.databases
    missed = [(i, title) for i, title in everything.items() if i not in found]

    report: list[str] = []
    report.append(
        f"RESULTS (partial: stopped by {type(stopped_by).__name__})"
        if stopped_by
        else "RESULTS"
    )
    report.append(f"  Date:       {datetime.now().astimezone():%d/%m/%Y %H:%M:%S}")
    report.append(f"  Pages:      {pages}")
    report.append(f"  Rows:       {rows}")
    report.append(f"  Databases:  {databases}")
    report.append(f"  Files:      {len(walk.files)} hosted by Notion")
    hosts = Counter(httpx.URL(url).host for url in walk.files)
    for host, count in hosts.most_common():
        report.append(f"    {count:5} {host}")
    report.append(
        f"  Search:     {len(found)} items in {search_calls} API calls"
        f"{'' if complete else ' (INCOMPLETE)'}"
    )
    report.append(
        f"  Walk:       {notion.calls - calls_before} API calls, {minutes:.1f} min"
    )

    report.append("\nPROBLEMS")
    report.append(f"  Truncated pages (very long):          {walk.truncated}")
    report.append(f"  Linked or not shared items:           {walk.inaccessible}")
    report.append(f"  Databases above the result limit:     {len(walk.incomplete)}")
    report.append(
        f"  Blocks without Markdown, per type:    {dict(walk.unknown) or 'none'}"
    )

    report.append("\nSEARCH VS WALK")
    comparisons = [("Missed by Search", missed)]
    if not stopped_by:
        comparisons.append(("Missed by the walk", not_walked))
    for label, items in comparisons:
        report.append(f"  {label}: {len(items)}")
        for item_id, title in items[:20]:
            report.append(f"    {item_id} {title}")

    if speed and not stopped_by:
        # Database: itself, data source, list of views, first view, and ≥ 1 query.
        listing = pages + databases * 5 + rows // 100
        full = listing + pages + rows
        report.append("\nESTIMATED RUNS (at the measured speed)")
        for label, calls in (("Changes only:", listing), ("Everything:", full)):
            report.append(f"  {label:14}{calls} calls, {calls / speed:.0f} min")

    text = "\n".join(report)
    print(f"\n\n{text}")
    REPORT_FILE.parent.mkdir(exist_ok=True)
    REPORT_FILE.write_text(text + "\n", encoding="utf-8")
    print(f"\nSaved in {REPORT_FILE}")

    if isinstance(stopped_by, Exception):
        raise stopped_by


if __name__ == "__main__":
    main(Notion(os.environ.get("NOTION_TOKEN") or getpass("Notion token (hidden): ")))
