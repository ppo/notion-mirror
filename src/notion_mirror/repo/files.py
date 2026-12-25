"""Files hosted by Notion."""

import html
import logging
import re
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import httpx

from notion_mirror.notion.fetch import map_text

FILES_DIR = Path("files")
ATTEMPTS = 3

_URL = re.compile(r"""https://(?:[^\s"'<>()]|\([^\s"'<>()]*\))+""")
# Exact hosts: the content of a page must not lead the tool to any other server.
_FILES_HOST = re.compile(r"prod-files-secure\.s3\.[a-z0-9-]+\.amazonaws\.com")
_S3_HOST = re.compile(r"s3[.-][a-z0-9-]+\.amazonaws\.com")
_S3_BUCKETS = ("/secure.notion-static.com/", "/public.notion-static.com/")
# The ID in a filename: `<name>.{<id>}.<ext>`.
_ID_IN_NAME = re.compile(r"\.\{([\w-]+)\}(?:\.[^.]*)?$")
_UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")

log = logging.getLogger(__name__)


class FileError(Exception):
    """A file can't be downloaded."""


def is_hosted_by_notion(url: str) -> bool:
    """Say if a URL points to a file hosted by Notion."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and (
        host == "file.notion.so"
        or host.endswith(".notion-static.com")
        or _FILES_HOST.fullmatch(host) is not None
        or (_S3_HOST.fullmatch(host) is not None and parts.path.startswith(_S3_BUCKETS))
    )


def _check_host(request: httpx.Request) -> None:
    """Refuse a request to any other host, also after a redirect."""
    if not is_hosted_by_notion(str(request.url)):
        raise FileError(f"refused, not a host of Notion: {request.url.host}")


def file_identity(url: str) -> str:
    """Return the stable part of the URL of a file: the last UUID in its path, without dashes."""
    path = urlsplit(url).path
    uuids = _UUID.findall(path)
    return uuids[-1].replace("-", "") if uuids else re.sub(r"\W+", "-", path).strip("-")


def find_file_urls(entry: dict[str, Any]) -> list[str]:
    """Return the URLs of all files hosted by Notion that a raw entry uses."""
    urls = [*_urls_in_json({key: value for key, value in entry.items() if key != "markdown"})]

    def collect(text: str) -> str:
        """Add the URLs found in a text. The text doesn't change."""
        urls.extend(html.unescape(url) for url in _URL.findall(text))
        return text

    map_text(entry.get("markdown", ""), collect)
    return [url for url in dict.fromkeys(urls) if is_hosted_by_notion(url)]


def _urls_in_json(value: Any) -> Iterator[str]:
    """Yield the URLs of icons, covers and file properties."""
    if isinstance(value, dict):
        if isinstance(value.get("url"), str):
            yield value["url"]
        for child in value.values():
            yield from _urls_in_json(child)
    elif isinstance(value, list):
        for child in value:
            yield from _urls_in_json(child)


class FileStore:
    """Downloaded files: `files/<name>.{<identity>}.<ext>`. Each one is downloaded once."""

    def __init__(self, max_size_mb: float) -> None:
        """Find the files of earlier runs, and prepare the downloads of this one."""
        FILES_DIR.mkdir(exist_ok=True)
        for unfinished in FILES_DIR.glob(".*.tmp"):
            unfinished.unlink()
        names = [_ID_IN_NAME.search(path.name) for path in FILES_DIR.iterdir()]
        self._existing = {name[1] for name in names if name}
        self.used: set[str] = set()
        self.downloaded = 0
        self.too_large: list[str] = []
        self._max_bytes = max_size_mb * 1024 * 1024
        self._lock = threading.Lock()
        # Not the Notion client: the token must not be sent to the file hosts.
        self._http = httpx.Client(
            timeout=60, follow_redirects=True, event_hooks={"request": [_check_host]}
        )

    def download(self, url: str, identity: str | None = None) -> None:
        """Download a file, unless this run or an earlier one already did."""
        identity = identity or file_identity(url)
        with self._lock:
            if identity in self.used:
                return
            self.used.add(identity)
        if identity in self._existing:
            return
        name = Path(unquote(urlsplit(url).path)).name or identity
        for attempt in range(ATTEMPTS):
            try:
                self._save(url, identity, name)
                return
            except httpx.TransportError as error:
                if attempt == ATTEMPTS - 1:
                    raise FileError(f"“{name}”: {error!r}") from error

    def _save(self, url: str, identity: str, name: str) -> None:
        """Write a file under its final name, or skip it if it's too large."""
        with self._http.stream("GET", url) as response:
            if not response.is_success:
                raise FileError(f"“{name}”: {response.status_code} {response.reason_phrase}")
            if int(response.headers.get("Content-Length", 0)) > self._max_bytes:
                log.warning("File skipped, too large: %s", name)
                self.too_large.append(name)
                return
            temp = FILES_DIR / f".{identity}.tmp"
            with temp.open("wb") as file:
                for chunk in response.iter_bytes():
                    file.write(chunk)
        original = Path(name)
        temp.rename(FILES_DIR / f"{original.stem}.{{{identity}}}{original.suffix}")
        self.downloaded += 1
