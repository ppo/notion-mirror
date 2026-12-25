import httpx
import pytest

from notion_mirror.notion import client as client_module
from notion_mirror.notion.client import API_URL, FatalNotionError, NotionError, Stopped

PAGE = f"{API_URL}/pages/1"
OK = httpx.Response(200, json={"ok": True})


@pytest.fixture(autouse=True)
def waits(monkeypatch):
    """Record the waiting times instead of waiting."""
    recorded = []
    monkeypatch.setattr(
        client_module.NotionClient, "_sleep", lambda self, seconds: recorded.append(seconds)
    )
    return recorded


def error(status: int, code: str = "", reason: str = "", **headers: str) -> httpx.Response:
    """Return an error response in the format of the API."""
    body = {"code": code, "message": "Oops", "additional_data": {"rate_limit_reason": reason}}
    return httpx.Response(status, json=body, headers=headers)


def test_headers(http, client):
    """Each request contains the token and the API version."""
    route = http.get(PAGE).mock(return_value=OK)
    assert client.get("/pages/1") == {"ok": True}
    headers = route.calls.last.request.headers
    assert headers["Authorization"] == "Bearer secret"
    assert headers["Notion-Version"] == "2026-12-01"


def test_not_found(http, client):
    """A missing object isn't an error."""
    http.get(PAGE).mock(return_value=error(404))
    assert client.get("/pages/1") is None


def test_rate_limit_waits_as_long_as_notion_asks(http, client, waits):
    """After a 429, the client waits for `Retry-After`, then tries again."""
    http.get(PAGE).mock(side_effect=[error(429, "rate_limited", **{"Retry-After": "7"}), OK])
    assert client.get("/pages/1") == {"ok": True}
    assert 7 in waits
    assert client.calls == 2


@pytest.mark.parametrize("status", [500, 502, 503, 504, 529])
def test_server_errors_are_retried(http, client, status):
    """Temporary server errors are tried again until it works."""
    http.get(PAGE).mock(side_effect=[error(status), error(status), OK])
    assert client.get("/pages/1") == {"ok": True}


def test_gives_up_after_too_many_errors(http, client):
    """The number of attempts is limited."""
    route = http.get(PAGE).mock(return_value=error(500, "internal"))
    with pytest.raises(NotionError, match="500 internal"):
        client.get("/pages/1")
    assert route.call_count == client_module.MAX_ATTEMPTS


def test_invalid_request_is_not_retried(http, client):
    """A request that Notion refuses is only sent once."""
    route = http.get(PAGE).mock(return_value=error(400, "validation_error"))
    with pytest.raises(NotionError, match="validation_error"):
        client.get("/pages/1")
    assert route.call_count == 1


@pytest.mark.parametrize(
    "response", [error(401), error(429, "rate_limited", "public_api_request_blocked")]
)
def test_refused_access_stops_the_run(http, client, response):
    """A wrong token or a blocked integration is fatal."""
    http.get(PAGE).mock(return_value=response)
    with pytest.raises(FatalNotionError):
        client.get("/pages/1")


def test_slow_answers_only_fail_one_item(http, client):
    """A timeout isn't fatal: the run can continue with other items."""
    http.get(PAGE).mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(NotionError, match="no answer"):
        client.get("/pages/1")


def test_network_comes_back(http, client):
    """Connection problems don't count as attempts."""
    offline = [httpx.ConnectError("offline")] * 20
    http.get(PAGE).mock(side_effect=[*offline, OK])
    assert client.get("/pages/1") == {"ok": True}


def test_network_stays_down(http, client, monkeypatch):
    """Without network for too long, the run stops."""
    monkeypatch.setattr(client_module, "MAX_OFFLINE_SECONDS", 0)
    http.get(PAGE).mock(side_effect=httpx.ConnectError("offline"))
    with pytest.raises(FatalNotionError, match="No connection"):
        client.get("/pages/1")


def test_pagination(http, client):
    """The results of all pages are put together."""
    http.get(f"{API_URL}/views", params={"start_cursor": "c"}).mock(
        return_value=httpx.Response(200, json={"results": [{"id": 2}], "has_more": False})
    )
    http.get(f"{API_URL}/views").mock(
        return_value=httpx.Response(
            200, json={"results": [{"id": 1}], "has_more": True, "next_cursor": "c"}
        )
    )
    assert client.get_all("/views") == [{"id": 1}, {"id": 2}]


def test_incomplete_results_are_an_error(http, client):
    """Results that Notion cut off are never used as if they were complete."""
    data = {"results": [{}], "has_more": False, "request_status": {"type": "incomplete"}}
    http.post(f"{API_URL}/search").mock(return_value=httpx.Response(200, json=data))
    with pytest.raises(NotionError, match="only returned the first 1 results"):
        client.post_all("/search", {})


def test_speed_limit(http, waits):
    """Requests are spread evenly over time."""
    http.get(PAGE).mock(return_value=OK)
    client = client_module.NotionClient("secret", requests_per_second=2)
    for _ in range(3):
        client.get("/pages/1")
    assert waits == pytest.approx([0, 0.5, 1], abs=0.1)


def test_stop(http, monkeypatch):
    """After `stop`, a waiting request ends immediately."""
    monkeypatch.undo()
    http.get(PAGE).mock(return_value=OK)
    client = client_module.NotionClient("secret", requests_per_second=2)
    client.stop()
    with pytest.raises(Stopped):
        client.get("/pages/1")
