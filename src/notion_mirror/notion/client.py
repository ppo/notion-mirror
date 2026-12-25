"""Notion API client: speed limit, retries, pagination."""

import logging
import random
import threading
import time
from typing import Any

import httpx

API_URL = "https://api.notion.com/v1"
# ⚠️ VERSION: fetch
API_VERSION = "2026-12-01"

MAX_ATTEMPTS = 6
MAX_BACKOFF = 60
MAX_OFFLINE_SECONDS = 5 * 60
RETRY_STATUSES = {409, 429, 500, 502, 503, 504, 529}

log = logging.getLogger(__name__)


class NotionError(Exception):
    """One item can't be read. The run continues with the others."""


class FatalNotionError(Exception):
    """The run can't continue."""


class Stopped(Exception):
    """The run was interrupted while a request was waiting."""


class NotionClient:
    """Read-only client. Several threads can share it: they share the speed limit."""

    def __init__(self, token: str, requests_per_second: float) -> None:
        """Prepare the connection. No request is sent yet."""
        self.calls = 0
        self._interval = 1 / requests_per_second
        self._next_slot = 0.0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._http = httpx.Client(
            base_url=API_URL,
            headers={"Authorization": f"Bearer {token}", "Notion-Version": API_VERSION},
            timeout=httpx.Timeout(60, connect=10),
        )

    def stop(self) -> None:
        """Make all waiting requests raise `Stopped`."""
        self._stop.set()

    def get(self, path: str, **params: Any) -> dict | None:
        """Return the response, or None if the object doesn't exist or isn't shared."""
        return self._request("GET", path, params=params)

    def get_all(self, path: str, key: str = "results", **params: Any) -> list[dict]:
        """Return the items of all result pages of a GET endpoint."""
        items: list[dict] = []
        cursor: dict[str, str] = {}
        while True:
            data = self._require(path, self.get(path, page_size=100, **cursor, **params))
            items += data[key]
            if not data.get("has_more"):
                return items
            cursor = {"start_cursor": data["next_cursor"]}

    def post_all(self, path: str, body: dict, **params: Any) -> list[dict]:
        """Return the items of all result pages of a POST endpoint (search, query)."""
        items: list[dict] = []
        cursor: dict[str, str] = {}
        while True:
            page_body = {**body, "page_size": 100, **cursor}
            data = self._require(path, self._request("POST", path, json=page_body, params=params))
            items += data["results"]
            if (data.get("request_status") or {}).get("type") == "incomplete":
                raise NotionError(f"{path}: Notion only returned the first {len(items)} results")
            if not data.get("has_more"):
                return items
            cursor = {"start_cursor": data["next_cursor"]}

    @staticmethod
    def _require(path: str, data: dict | None) -> dict:
        """Return the data, or raise `NotionError` if the object wasn't found."""
        if data is None:
            raise NotionError(f"{path}: not found")
        return data

    def _request(self, method: str, path: str, **kwargs: Any) -> dict | None:
        """Send a request, with retries. Return None if the object isn't found."""
        attempt = 0
        offline_since: float | None = None
        while True:
            self._wait_for_slot()
            try:
                response = self._http.request(method, path, **kwargs)
            except (httpx.ReadTimeout, httpx.WriteTimeout) as error:
                attempt += 1
                if attempt == MAX_ATTEMPTS:
                    raise NotionError(f"{method} {path}: no answer") from error
                log.info("%s %s: %r, trying again", method, path, error)
                continue
            except httpx.TransportError as error:
                now = time.monotonic()
                offline_since = offline_since or now
                if now - offline_since > MAX_OFFLINE_SECONDS:
                    raise FatalNotionError(f"No connection to Notion: {error!r}") from error
                log.info("%s %s: %r, trying again", method, path, error)
                self._sleep(10)
                continue
            offline_since = None
            if response.is_success:
                return response.json()
            if response.status_code == 404:
                return None

            code, message, reason = _error_details(response)
            if response.status_code == 401:
                raise FatalNotionError("Notion refused the token")
            if reason == "public_api_request_blocked":
                raise FatalNotionError(f"Notion blocked the integration: {message}")
            attempt += 1
            if response.status_code not in RETRY_STATUSES or attempt == MAX_ATTEMPTS:
                raise NotionError(f"{method} {path}: {response.status_code} {code} – {message}")

            wait = _retry_after(response)
            if wait is None:
                wait = min(2**attempt, MAX_BACKOFF) * random.uniform(0.5, 1)
            elif response.status_code == 429:
                self._pause(wait)  # The limit applies to all threads.
            log.info("%s %s: %s, waiting %.0f s", method, path, response.status_code, wait)
            self._sleep(wait)

    def _wait_for_slot(self) -> None:
        """Wait until the speed limit allows the next request, and count it."""
        with self._lock:
            now = time.monotonic()
            slot = max(now, self._next_slot)
            self._next_slot = slot + self._interval
            self.calls += 1
        self._sleep(slot - now)

    def _pause(self, seconds: float) -> None:
        """Delay the next requests of all threads."""
        with self._lock:
            self._next_slot = max(self._next_slot, time.monotonic() + seconds)

    def _sleep(self, seconds: float) -> None:
        """Wait, or raise `Stopped` if the run is interrupted meanwhile."""
        if self._stop.wait(seconds):
            raise Stopped


def _error_details(response: httpx.Response) -> tuple[str, str, str]:
    """Return the code, the message and the rate limit reason of an error."""
    try:
        error = response.json()
    except ValueError:
        error = {}
    reason = (error.get("additional_data") or {}).get("rate_limit_reason", "")
    return error.get("code", ""), error.get("message", response.reason_phrase), reason


def _retry_after(response: httpx.Response) -> float | None:
    """Return the waiting time that Notion asks for, in seconds, or None."""
    try:
        return float(response.headers["Retry-After"])
    except (KeyError, ValueError):
        return None
