import json
from pathlib import Path

import httpx
import pytest
from conftest import WORKSPACE, in_page, make_id, short_id, url

from notion_mirror.cli import run
from notion_mirror.repo.cache import RawCache

EMOJI = {
    "id": make_id(80),
    "name": "bufo",
    "url": f"https://s3-us-west-2.amazonaws.com/public.notion-static.com/{make_id(81)}/bufo.png",
}


@pytest.fixture(autouse=True)
def token():
    """Create a `.env` with a token, and settings without speed limit."""
    Path(".env").write_text("NOTION_TOKEN=secret\n")
    Path(".notion-mirror/settings.yaml").write_text("api:\n  requests_per_second: 100000\n")


@pytest.fixture
def workspace(notion, http):
    """A page with a sub-page, and a custom emoji."""
    notion.page(1, WORKSPACE, f'<page url="{url(2)}">Two</page>', search=True)
    notion.page(2, in_page(1), "Text")
    notion.objects["/custom_emojis"] = {"results": [EMOJI]}
    http.get(EMOJI["url"]).mock(return_value=httpx.Response(200, content=b"png"))
    return notion


def raw(number: int) -> dict:
    """Return the raw entry of an item."""
    return json.loads(Path(f".notion-mirror/raw/{short_id(number)}.json").read_text())


def test_everything(workspace, capsys):
    """A run saves pages, files and emojis, and prints a summary."""
    assert run([]) == 0
    assert raw(2)["markdown"] == "Text"
    assert raw(2)["parent_item"] == short_id(1)
    assert Path(f"files/bufo.{{{short_id(81)}}}.png").exists()
    assert json.loads(Path(".notion-mirror/raw/emojis.json").read_text()) == [EMOJI]
    output = capsys.readouterr().out
    assert "Pages:         2\n" in output
    assert "Errors:        0" in output


def test_deleted_items_are_removed(workspace):
    """The entry of a page that's gone from Notion is deleted."""
    run([])
    workspace.page(1, WORKSPACE, "")
    del workspace.objects[f"/pages/{short_id(2)}"]
    run(["update"])
    assert RawCache().ids() == {short_id(1)}


def test_nothing_is_removed_after_an_error(workspace, capsys):
    """If an item can't be read, all entries stay and the run fails."""
    run([])
    workspace.objects[f"/pages/{short_id(1)}/markdown"] = httpx.Response(400, json={})
    assert run([]) == 1
    assert RawCache().ids() == {short_id(1), short_id(2)}
    assert short_id(1) in capsys.readouterr().out


def test_one_page(workspace):
    """With `PAGE`, only this page is read."""
    assert run([url(2)]) == 0
    assert RawCache().ids() == {short_id(2)}


def test_exclude_accepts_urls(workspace):
    """`exclude` can contain URLs, not only IDs."""
    Path(".notion-mirror/settings.yaml").write_text(f"exclude:\n  - {url(2)}\n")
    assert run([]) == 0
    assert RawCache().ids() == {short_id(1)}


def test_entry_of_another_version(workspace):
    """An entry with another format version counts as missing."""
    run([])
    entry = raw(1)
    Path(f".notion-mirror/raw/{short_id(1)}.json").write_text(json.dumps(entry | {"fetch": 0}))
    assert RawCache().load(short_id(1)) is None
    assert RawCache().load(short_id(2)) == raw(2)


def test_no_token(capsys):
    """Without a token, the run stops with a clear message."""
    Path(".env").unlink()
    assert run([]) == 1
    assert "No Notion token" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["not-an-id"], "no Notion ID"),
        (["--render-only", "--force-delete"], "it deletes nothing"),
        (["--auto", make_id(1)], "it updates everything"),
        (["--auto", "--render-only"], "it updates everything"),
    ],
)
def test_usage_error(capsys, arguments, message):
    """An argument without a Notion ID, or options that can't be combined."""
    with pytest.raises(SystemExit) as error:
        run(arguments)
    assert error.value.code == 2
    assert message in capsys.readouterr().err
