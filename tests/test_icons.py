from pathlib import Path

import httpx
from conftest import WORKSPACE, make_id, short_id

from notion_mirror.cli import run
from notion_mirror.notion.icons import add_icon_links

OLD_HOST = "https://s3-us-west-2.amazonaws.com/secure.notion-static.com"
HOST = f"https://prod-files-secure.s3.us-west-2.amazonaws.com/{make_id(80)}"


def callout(icon: str) -> str:
    """Return a callout like Notion writes it."""
    return f'<callout color="blue_bg" icon="{icon}">\nText\n</callout>\n'


def block(number: int, kind: str = "callout", has_children: bool = False, **value) -> dict:
    """Return a block like in a list of blocks."""
    return {"id": make_id(number), "type": kind, kind: value, "has_children": has_children}


def file_icon(url: str) -> dict:
    """Return an uploaded icon in a block."""
    return {"type": "file", "file": {"url": url}}


def children(notion, parent: str, *blocks: dict) -> None:
    """Set the blocks in a page or a block."""
    notion.objects[f"/blocks/{parent}/children"] = {"results": list(blocks), "has_more": False}


def test_links_of_uploaded_icons(notion, client):
    """Recent and old files get the link of their block, also in a column."""
    recent = f"{HOST}/{make_id(90)}/a.png?X=1&Y=2"
    old = f"{OLD_HOST}/{make_id(91)}/1.png?X=1"
    children(
        notion,
        short_id(1),
        block(2, icon={"type": "emoji", "emoji": "💡"}),
        block(3, icon=None),
        block(4, "column_list", has_children=True),
        block(5, icon=file_icon(old)),
        block(6, "child_page", has_children=True),
    )
    children(notion, make_id(4), block(7, icon=file_icon(recent)))
    code = f"`{callout('attachment:x').splitlines()[0]}`\n"
    markdown = callout("💡") + callout(f"attachment:{make_id(90)}:a.png") + code
    result = add_icon_links(
        client, short_id(1), markdown + callout(f"{OLD_HOST}/{make_id(91)}/1.png")
    )
    assert result == callout("💡") + callout(recent.replace("&", "&amp;")) + code + callout(old)
    assert notion.requests == [f"/blocks/{short_id(1)}/children", f"/blocks/{make_id(4)}/children"]


def test_other_icons_need_no_request(notion, client):
    """Emojis, links with a signature and external images are fine."""
    icons = ("💡", ":custom:", f"{HOST}/{make_id(90)}/a.png?X=1", "https://example.com/a.png")
    markdown = "".join(callout(icon) for icon in icons)
    assert add_icon_links(client, short_id(1), markdown) == markdown
    assert notion.requests == []


def test_icon_not_found(notion, client, caplog):
    """The callout stays as it is, with a warning."""
    children(notion, short_id(1), block(2, "paragraph"))
    markdown = callout(f"attachment:{make_id(90)}:a.png")
    assert add_icon_links(client, short_id(1), markdown) == markdown
    assert "1 icons of callouts not found" in caplog.text


def test_run(notion, http):
    """The icon is in `files/`, and the callout leads to it."""
    Path(".env").write_text("NOTION_TOKEN=secret\n")
    http.get(url__startswith=HOST).mock(return_value=httpx.Response(200, content=b"x"))
    notion.page(1, WORKSPACE, callout(f"attachment:{make_id(90)}:a.png"), search=True)
    children(notion, short_id(1), block(2, icon=file_icon(f"{HOST}/{make_id(90)}/a.png?X=1")))
    assert run([]) == 0
    name = f"a.{{{short_id(90)}}}.png"
    assert Path("files", name).exists()
    assert f'icon="../files/{name}"' in Path("pages/Page 1.md").read_text("utf-8")
