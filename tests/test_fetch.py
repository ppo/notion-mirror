import httpx
import pytest
from conftest import in_page, make_id, rich_text, short_id, url

from notion_mirror.notion.fetch import (
    Child,
    complete_properties,
    find_children,
    map_text,
    read_markdown,
)
from notion_mirror.notion.ids import notion_url


def unknown(number: int, kind: str = "") -> str:
    """Return the tag that Notion writes for a block without Markdown."""
    alt = f' alt="{kind}"' if kind else ""
    return f'<unknown url="https://notion.com/{short_id(1)}#{short_id(number)}"{alt}/>'


def test_find_children():
    """Only page and database tags are children, each one once."""
    markdown = f"""Text
<page url="{url(2)}" color="red">Two</page>
\t<database url="{url(3)}?v={short_id(9)}" inline="true">Three</database>
<page url="{url(2)}">Two again</page>
<mention url="{url(4)}">A mention</mention> and [a link]({url(5)})
"""
    assert find_children(markdown) == [Child("page", short_id(2)), Child("database", short_id(3))]


@pytest.mark.parametrize(
    "markdown",
    [
        '```html\n<page url="{}">x</page>\n```',
        '\t````\n```\n<page url="{}">x</page>\n\t````',
        'Write `<page url="{}">` like this',
        '``a ` <page url="{}">``',
        '\\<page url="{}">',
        'Write <code><page url="{}">x</page></code> like this',
    ],
)
def test_tags_in_code_are_not_children(markdown):
    """Tags in code, or escaped ones, are just text."""
    assert find_children(markdown.format(url(2))) == []


def test_map_text_leaves_code_alone():
    """Code blocks and inline code don't change."""
    markdown = "a `a` a\n```\na\n```\na ``a`a`` a <code>a</code> a"
    expected = "A `a` A\n```\na\n```\nA ``a`a`` A <code>a</code> A"
    assert map_text(markdown, str.upper) == expected


@pytest.mark.parametrize(
    ("kind", "value", "expected"),
    [
        (
            "bookmark",
            {"url": "https://a.b/?x=(1)", "caption": []},
            "[https://a.b/?x=(1)](<https://a.b/?x=(1)>)",
        ),
        (
            "bookmark",
            {"url": "https://a.b", "caption": rich_text("My [b]")},
            r"[My \[b\]](<https://a.b>)",
        ),
        ("link_preview", {"url": "https://a.b"}, "[https://a.b](<https://a.b>)"),
        (
            "embed",
            {"url": "https://a.b?c&d", "caption": rich_text("E")},
            '<embed source="https://a.b?c&amp;d">E</embed>',
        ),
        (
            "link_to_page",
            {"type": "page_id", "page_id": make_id(7)},
            f'<mention url="{notion_url(short_id(7))}" />',
        ),
        ("breadcrumb", {}, ""),
    ],
)
def test_blocks_without_markdown(notion, client, kind, value, expected):
    """The tool writes the Markdown of simple blocks itself."""
    notion.markdown(1, f"Before\n\t{unknown(2, kind)}\nAfter")
    notion.block(2, kind, in_page(1), **value)
    result = read_markdown(client, short_id(1))
    assert result == f"Before\n{'\t' + expected if expected else ''}\nAfter"


def test_unsupported_blocks_stay_visible(notion, client):
    """The tag stays if the API can't give the content."""
    markdown = f"{unknown(2, 'button')}\n{unknown(3)}\n<unknown/>"
    notion.markdown(1, markdown)
    notion.block(2, "unsupported", in_page(1))
    notion.markdown(2, unknown(2, "button"))  # Notion returns the same tag again.
    assert read_markdown(client, short_id(1)) == markdown


def test_refused_blocks_stay_visible(notion, client):
    """An error on one block doesn't fail the page."""
    notion.markdown(1, unknown(2))
    notion.objects[f"/blocks/{short_id(2)}"] = httpx.Response(400, json={"code": "nope"})
    assert read_markdown(client, short_id(1)) == unknown(2)


def test_very_long_pages(notion, client):
    """The missing parts are read separately, and keep their indentation."""
    notion.markdown(1, f"- a\n\t{unknown(2)}\n- z", truncated=True, unknown_block_ids=[make_id(2)])
    notion.block(2, "bulleted_list_item", in_page(1))
    notion.markdown(2, f"- b\n\t- c\n\n\t{unknown(3)}\n")
    notion.block(3, "paragraph", in_page(1))
    notion.markdown(3, "d")
    assert read_markdown(client, short_id(1)) == "- a\n\t- b\n\t\t- c\n\n\t\td\n- z"


def test_missing_blocks_are_reported(notion, client, caplog):
    """A missing block without a tag in the content gives a warning."""
    notion.markdown(1, "a", truncated=True, unknown_block_ids=[make_id(2)])
    read_markdown(client, short_id(1))
    assert "1 blocks are missing" in caplog.text


def test_long_properties(notion, client):
    """Long relations are completed, and so are the rollups that need it."""
    ids = [{"id": make_id(number)} for number in range(30)]
    page = notion.page(1, in_page(2))
    page["properties"] = {
        "Links": {"id": "li%3Ank", "type": "relation", "relation": ids[:25], "has_more": True},
        "Short": {"id": "s", "type": "relation", "relation": ids[:2], "has_more": False},
        "Sum": {"id": "sum", "type": "rollup", "rollup": {"type": "number", "number": 25}},
        "Other": {"id": "o", "type": "rollup", "rollup": {"type": "number", "number": 2}},
        "Titles": {"id": "t", "type": "rollup", "rollup": {"type": "array", "array": [{}] * 25}},
    }
    schema = {
        "Sum": {"rollup": {"relation_property_name": "Links"}},
        "Other": {"rollup": {"relation_property_name": "Short"}},
        "Titles": {"rollup": {"relation_property_name": "Short"}},
    }
    path = f"/pages/{make_id(1)}/properties"
    notion.objects[f"{path}/li:nk"] = {
        "results": [{"type": "relation", "relation": item} for item in ids]
    }
    notion.objects[f"{path}/sum"] = {
        "object": "list",
        "results": [],
        "property_item": {"rollup": {"type": "number", "number": 30}},
    }
    notion.objects[f"{path}/t"] = {
        "object": "list",
        "results": [{"type": "title", "title": {"plain_text": "x"}}],
        "property_item": {"rollup": {"type": "array", "array": []}},
    }
    complete_properties(client, page, schema)
    properties = page["properties"]
    assert properties["Links"]["relation"] == ids
    assert properties["Sum"]["rollup"]["number"] == 30
    assert properties["Other"]["rollup"]["number"] == 2
    assert properties["Titles"]["rollup"]["array"] == [
        {"type": "title", "title": [{"plain_text": "x"}]}
    ]
