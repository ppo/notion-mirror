# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx"]
# ///
"""Quick tests before writing the tool. Run `notion-stats.py` first.

1. Speed: how many pages per minute, with 1, 2, 4 and 8 requests in parallel?
2. Stability: does Notion return the same Markdown twice for the same page?
3. Items missed by the walk (from `.GI/notion-stats.txt`): what are they?
4. Custom emojis: how many, and are they used in the texts?

Read-only on Notion. Prints the report and saves it as `.GI/notion-tests.txt`
(git-ignored). The report contains no title and no content.

    uv run _lab-book/notion-tests.py

The token comes from `NOTION_TOKEN`, otherwise the script asks for it.
"""

import os
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from getpass import getpass
from pathlib import Path

import httpx

REPORTS_DIR = Path(__file__).parents[1] / ".GI"
REPORT_FILE = REPORTS_DIR / "notion-tests.txt"
STATS_FILE = REPORTS_DIR / "notion-stats.txt"

API = "https://api.notion.com/v1"
MIN_INTERVAL = 60 / 175  # Notion allows 180 requests/min.
MAX_ATTEMPTS = 6
WORKERS = (1, 2, 4, 8)
PAGES_PER_TEST = 120

LETTER = re.compile(r"[^\W_]")
SIGNATURE = re.compile(r"(https://[^\s\"'<>()?]+)\?[^\s\"'<>()]*")


class Notion:
    """API client that several threads can share."""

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
        self.lock = threading.Lock()
        self.next_slot = 0.0
        self.rejected = 0
        self.latencies: list[float] = []

    def wait_for_slot(self) -> None:
        with self.lock:
            now = time.monotonic()
            slot = max(now, self.next_slot)
            self.next_slot = slot + MIN_INTERVAL
        time.sleep(slot - now)

    def get(self, path: str, **params) -> dict | None:
        return self.request("GET", path, params=params)

    def request(self, method: str, path: str, **kwargs) -> dict | None:
        """Return the JSON response, or None when the object isn't accessible."""
        for attempt in range(MAX_ATTEMPTS):
            self.wait_for_slot()
            start = time.monotonic()
            try:
                response = self.http.request(method, API + path, **kwargs)
            except httpx.TransportError:
                time.sleep(2**attempt)
                continue
            self.latencies.append(time.monotonic() - start)
            if response.status_code == 401:
                raise SystemExit("Notion refused the token.")
            if response.status_code in (400, 403, 404):
                return None
            if response.is_success:
                return response.json()
            self.rejected += response.status_code == 429
            time.sleep(float(response.headers.get("Retry-After", 2**attempt)))
        raise SystemExit(f"No answer from Notion after {MAX_ATTEMPTS} attempts: {path}")


def search_page_ids(notion: Notion, count: int) -> list[str]:
    ids: list[str] = []
    cursor = None
    while len(ids) < count:
        body = {
            "page_size": 100,
            "filter": {"property": "object", "value": "page"},
        } | ({"start_cursor": cursor} if cursor else {})
        data = notion.request("POST", "/search", json=body)
        ids += [item["id"] for item in data["results"]]
        cursor = data.get("next_cursor")
        if not data.get("has_more"):
            break
    return ids[:count]


def read_markdown(notion: Notion, page_id: str) -> str | None:
    """Return the Markdown without the signatures of file URLs, which always change."""
    data = notion.get(f"/pages/{page_id}/markdown", markdown_version="v2")
    return SIGNATURE.sub(r"\1", data["markdown"]) if data else None


def test_speed(
    notion: Notion, page_ids: list[str], report: list[str]
) -> dict[str, str | None]:
    report.append("SPEED (reading the Markdown of pages)")
    size = min(PAGES_PER_TEST, len(page_ids) // len(WORKERS))
    texts: dict[str, str | None] = {}
    for index, workers in enumerate(WORKERS):
        print(f"1. Speed: {workers} in parallel…")
        batch = page_ids[index * size : (index + 1) * size]
        notion.latencies, notion.rejected = [], 0
        start = time.monotonic()
        with ThreadPoolExecutor(workers) as pool:
            markdowns = pool.map(lambda page_id: read_markdown(notion, page_id), batch)
            texts |= dict(zip(batch, markdowns, strict=True))
        seconds = time.monotonic() - start
        latencies = sorted(notion.latencies)
        report.append(
            f"  {workers} in parallel: {len(batch) / seconds * 60:4.0f} pages/min"
            f" – response time: median {latencies[len(latencies) // 2]:.2f} s,"
            f" max {latencies[-1]:.2f} s – refused (429): {notion.rejected}"
        )
    return texts


def test_stability(
    notion: Notion, texts: dict[str, str | None], report: list[str]
) -> None:
    print("2. Stability…")
    page_ids = list(texts)[:PAGES_PER_TEST]
    with ThreadPoolExecutor(4) as pool:
        again = list(pool.map(lambda page_id: read_markdown(notion, page_id), page_ids))
    different = [
        (texts[page_id], text)
        for page_id, text in zip(page_ids, again, strict=True)
        if texts[page_id] != text
    ]
    report.append("\nSTABILITY (same pages read twice)")
    report.append(f"  Different: {len(different)} of {len(page_ids)} pages")
    for before, after in different[:5]:
        old, new = (before or "").splitlines(), (after or "").splitlines()
        pair = next(((a, b) for a, b in zip(old, new, strict=False) if a != b), None)
        if pair is None:
            report.append(f"    {len(old)} lines, then {len(new)}")
        else:  # Letters and digits hidden, to show only the structure.
            report += [f"    {LETTER.sub('x', line)[:120]}" for line in pair]


def describe_parent(notion: Notion, item_id: str) -> str:
    """Say where an item is, without its title."""
    item = notion.get(f"/pages/{item_id}")
    if item is None:
        source = notion.get(f"/data_sources/{item_id}")
        return "database" if source else "not accessible"
    parent = item["parent"]
    trash = " (in the trash)" if item.get("in_trash") else ""
    if parent["type"] == "data_source_id":
        source_id = parent["data_source_id"]
        templates = notion.get(f"/data_sources/{source_id}/templates", page_size=100)
        ids = {t["id"].replace("-", "") for t in (templates or {}).get("templates", [])}
        kind = (
            "database template" if item_id in ids else "in a database, NOT a template"
        )
        return kind + trash
    chain = [parent["type"]]
    while parent["type"] == "block_id":
        block = notion.get(f"/blocks/{parent['block_id']}")
        if block is None:
            chain.append("block not accessible")
            break
        parent = block["parent"]
        chain += [f"block “{block['type']}”", parent["type"]]
    return "page in: " + " < ".join(chain) + trash


def test_missed_items(notion: Notion, report: list[str]) -> None:
    print("3. Items missed by the walk…")
    report.append("\nITEMS MISSED BY THE WALK")
    if not STATS_FILE.exists():
        report.append("  No notion-stats.txt")
        return
    section = STATS_FILE.read_text(encoding="utf-8").partition("Missed by the walk")[2]
    ids = re.findall(r"^    ([0-9a-f]{32}) ", section, re.MULTILINE)
    kinds = Counter(describe_parent(notion, item_id) for item_id in ids)
    report += [f"  {count:3} {kind}" for kind, count in kinds.most_common()]


def test_emojis(
    notion: Notion, texts: dict[str, str | None], report: list[str]
) -> None:
    print("4. Custom emojis…")
    report.append("\nCUSTOM EMOJIS")
    emojis: list[dict] = []
    params: dict = {"page_size": 100}
    while True:
        data = notion.get("/custom_emojis", **params)
        if data is None:
            report.append("  Not accessible")
            return
        emojis += data["results"]
        if not data.get("has_more"):
            break
        params["start_cursor"] = data["next_cursor"]
    hosts = Counter(httpx.URL(emoji["url"]).host for emoji in emojis)
    signed = sum("?" in emoji["url"] for emoji in emojis)
    used = sum(
        any(f":{emoji['name']}:" in (text or "") for emoji in emojis)
        for text in texts.values()
    )
    report.append(f"  Total: {len(emojis)} – hosts: {dict(hosts)}")
    report.append(f"  Images with an expiring URL: {signed}")
    report.append(f"  Pages with `:name:` in the text: {used} of {len(texts)}")


def main(notion: Notion) -> None:
    page_ids = search_page_ids(notion, PAGES_PER_TEST * len(WORKERS))
    report: list[str] = []
    texts = test_speed(notion, page_ids, report)
    test_stability(notion, texts, report)
    test_missed_items(notion, report)
    test_emojis(notion, texts, report)
    text = "\n".join(report)
    print(f"\n{text}")
    REPORTS_DIR.mkdir(exist_ok=True)
    REPORT_FILE.write_text(text + "\n", encoding="utf-8")
    print(f"\nSaved in {REPORT_FILE}")


if __name__ == "__main__":
    main(Notion(os.environ.get("NOTION_TOKEN") or getpass("Notion token (hidden): ")))
