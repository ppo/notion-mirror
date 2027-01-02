from pathlib import Path

import httpx
import pytest
from conftest import make_id, short_id

from notion_mirror.render.naming import Naming
from notion_mirror.repo.files import (
    FILES_DIR,
    FileError,
    FileStore,
    file_identity,
    find_file_urls,
    is_hosted_by_notion,
    local_files,
)
from notion_mirror.settings import load_settings

SPACE = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"
FILE = "bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb"
FILE_ID = FILE.replace("-", "")
HOST = "https://prod-files-secure.s3.us-west-2.amazonaws.com"
URL = f"{HOST}/{SPACE}/{FILE}/My%20photo.png"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (f"{URL}?X-Amz-Signature=1", True),
        (f"https://file.notion.so/f/f/{SPACE}/{FILE}/a.pdf?table=block", True),
        (f"https://s3-us-west-2.amazonaws.com/secure.notion-static.com/{FILE}/a.png", True),
        ("https://s3-us-west-2.amazonaws.com/my-own-bucket/a.png", False),
        ("https://www.notion.so/icons/star_red.svg", False),
        ("https://example.com/notion-static.com/a.png", False),
        ("https://prod-files-secure.example.com/a.png", False),
        ("https://my-notion-static.com/a.png", False),
        ("https://my-bucket.s3.us-west-2.amazonaws.com/secure.notion-static.com/a.png", False),
        (URL.replace("https", "http"), False),
    ],
)
def test_is_hosted_by_notion(url, expected):
    """Only files on Notion's own hosts count, not all of Amazon S3."""
    assert is_hosted_by_notion(url) is expected


def test_file_identity():
    """The identity doesn't depend on the signature."""
    assert file_identity(f"{URL}?X-Amz-Signature=1") == FILE_ID
    assert file_identity(f"{URL}?X-Amz-Signature=2") == FILE_ID
    assert file_identity("https://file.notion.so/some/path.png?a=1") == "some-path-png"


def test_find_file_urls():
    """Files are found in properties, icons and content, but not in code."""
    entry = {
        "page": {
            "icon": {"type": "file", "file": {"url": f"{URL}?icon"}},
            "cover": {"type": "external", "external": {"url": "https://example.com/a.png"}},
            "properties": {"Docs": {"type": "files", "files": [{"file": {"url": f"{URL}?doc"}}]}},
        },
        "markdown": f"""![Caption]({HOST}/a_(1).png?x=1&y=2)
<image source="{URL}?a=1&amp;b=2">Caption</image>
`{URL}?code`
[Link](https://example.com)
""",
    }
    assert find_file_urls(entry) == [
        f"{URL}?icon",
        f"{URL}?doc",
        f"{HOST}/a_(1).png?x=1&y=2",
        f"{URL}?a=1&b=2",
    ]


def new_store() -> FileStore:
    """Return a file store with a limit of 1 MB, like a new run does."""
    return FileStore(1, Naming(load_settings()["naming"]))


@pytest.fixture
def store() -> FileStore:
    """A file store with a limit of 1 MB."""
    return new_store()


def test_download_once(http, store):
    """A file is downloaded once, also over several runs, and without the token."""
    route = http.get(url__startswith=HOST).mock(return_value=httpx.Response(200, content=b"png"))
    store.download(f"{URL}?signature=1")
    store.download(f"{URL}?signature=2")
    new_store().download(f"{URL}?signature=3")  # Next run.
    assert route.call_count == 1
    assert "Authorization" not in route.calls.last.request.headers
    assert (FILES_DIR / f"My photo.{{{FILE_ID}}}.png").read_bytes() == b"png"
    assert store.downloaded == 1


def test_expired_url(http, store):
    """A refused download is an error, and leaves no file."""
    http.get(url__startswith=HOST).mock(return_value=httpx.Response(403))
    with pytest.raises(FileError, match="My photo.png.*403"):
        store.download(URL)
    assert list(FILES_DIR.iterdir()) == []


def test_redirects(http, store):
    """A redirect is only followed to another host of Notion."""
    first = "https://file.notion.so/f/a.png"
    http.get(first).mock(return_value=httpx.Response(302, headers={"Location": URL}))
    http.get(URL).mock(return_value=httpx.Response(200, content=b"png"))
    store.download(first)
    assert store.downloaded == 1

    second = "https://file.notion.so/f/b.png"
    other = http.get("http://localhost/b.png").mock(return_value=httpx.Response(200))
    http.get(second).mock(
        return_value=httpx.Response(302, headers={"Location": "http://localhost/b.png"})
    )
    with pytest.raises(FileError, match="localhost"):
        store.download(second)
    assert not other.called


def test_connection_problem(http, store):
    """An interrupted download is tried again."""
    http.get(url__startswith=HOST).mock(
        side_effect=[httpx.ReadError("cut"), httpx.Response(200, content=b"png")]
    )
    store.download(URL)
    assert store.downloaded == 1


def test_same_name(http, store):
    """The ID keeps files with the same name apart, also without extension."""
    http.get(url__startswith=HOST).mock(return_value=httpx.Response(200, content=b"x"))
    paths = [(1, "a.png"), (2, "a.png"), (3, "README"), (4, "README")]
    for number, name in paths:
        store.download(f"{HOST}/{SPACE}/{make_id(number)}/{name}")
    assert {path.name for path in FILES_DIR.iterdir()} == {
        f"a.{{{short_id(1)}}}.png",
        f"a.{{{short_id(2)}}}.png",
        f"README.{{{short_id(3)}}}",
        f"README.{{{short_id(4)}}}",
    }


def test_leftover_of_an_interrupted_run(store):
    """A half-written file is deleted when the next run starts."""
    (FILES_DIR / f".{FILE_ID}.tmp").write_bytes(b"half")
    new_store()
    assert list(FILES_DIR.iterdir()) == []


def test_too_large(http, store):
    """A file above the limit is skipped, and leaves no file."""
    http.get(url__startswith=HOST).mock(
        return_value=httpx.Response(200, content=b"x" * (1024 * 1024 + 1))
    )
    store.download(URL)
    assert store.too_large == {FILE_ID: 1024 * 1024 + 1}
    assert list(FILES_DIR.iterdir()) == []


def test_new_name_after_a_change_in_the_settings(http, store):
    """The file gets its new name, without another download."""
    route = http.get(url__startswith=HOST).mock(return_value=httpx.Response(200, content=b"x"))
    store.download(URL)
    Path(".notion-mirror/settings.yaml").write_text(
        "naming:\n  replacements:\n    - ['photo', 'picture']\n"
    )
    new_store().download(URL)
    assert local_files() == {FILE_ID: f"My picture.{{{FILE_ID}}}.png"}
    assert route.call_count == 1
