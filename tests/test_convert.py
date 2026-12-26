import pytest
from conftest import make_id, rich_text, short_id, url

from notion_mirror.render.convert import convert
from notion_mirror.render.links import Links, Mirror
from notion_mirror.render.naming import Naming
from notion_mirror.settings import load_settings

FILE = f"https://prod-files-secure.s3.us-west-2.amazonaws.com/{make_id(90)}/{make_id(91)}/a%20b.png"
FAILED_FILE = FILE.replace(make_id(91), make_id(92))
LARGE_FILE = FILE.replace(make_id(91), make_id(93))


def page(number: int, title: str, parent: int | None = None) -> dict:
    """Return the raw entry of a page."""
    return {
        "id": short_id(number),
        "kind": "page",
        "parent_item": short_id(parent) if parent else None,
        "page": {
            "created_time": "2026-12-24T10:00:00.000Z",
            "properties": {"title": {"type": "title", "title": rich_text(title)}},
        },
    }


@pytest.fixture
def links() -> Links:
    """Links that start from the page “Home”, with a sub-page, a database and a file."""
    database = page(3, "") | {
        "kind": "database",
        "parent_item": short_id(1),
        "database": {
            "id": make_id(4),
            "title": rich_text("Tasks"),
            "created_time": "2026-12-24T10:00:00.000Z",
        },
    }
    entries = [page(1, "Home"), page(2, "Sub [*1*]", parent=1), database]
    naming = Naming(load_settings()["naming"])
    files, large_files = {short_id(91): "a b.{91}.png"}, {short_id(93): 456_000_000}
    mirror = Mirror(entries, naming, files, large_files)
    return Links(mirror, "pages/Home.md", url(1))


def test_loop_of_parents():
    """Two pages that moved during the reading can contain each other. None is lost."""
    entries = [page(1, "A", parent=2), page(2, "B", parent=1), page(3, "C", parent=1)]
    mirror = Mirror(entries, Naming(load_settings()["naming"]), {})
    assert {item.path for item in mirror.items.values()} == {"pages/A", "pages/A/B", "pages/A/C"}


def lines(*text: str) -> str:
    """Return lines as one text."""
    return "\n".join(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a <b>bold</b> <i>italic</i> <s>gone</s>", "a **bold** _italic_ ~~gone~~"),
        ("<i><b>both</b></i>", "_**both**_"),
        ("<b>one </b>two", "**one** two"),
        ("<b>one</b><b>two</b>", "**onetwo**"),
        ("<b> </b>", ""),
        ("wo<b>r</b>d", "wo**r**d"),
        ("<b>Note:</b> text", "**Note:** text"),
        ("<b><code>x</code></b>", "**`x`**"),
        # Markers would stay visible here.
        ("wo<i>r</i>d", "wo<i>r</i>d"),
        ("a<b>(b)</b>c", "a<b>(b)</b>c"),
        ("<u>under</u> \\<b>", "<u>under</u> \\<b>"),
        ("a<br />b", "a<br />b"),
    ],
)
def test_formats(links, text, expected):
    """Formats become plain Markdown, except where it wouldn't work."""
    assert convert(text, links) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("<code>a</code>", "`a`"),
        ("<code><b>a</b></code>", "`<b>a</b>`"),
        ("<code>a `b` c</code>", "``a `b` c``"),
        ("<code>`</code>", "`` ` ``"),
        ("<code>a<br />b</code>", "<code>a<br />b</code>"),
    ],
)
def test_inline_code(links, text, expected):
    """Inline code gets backticks, and its content doesn't change."""
    assert convert(text, links) == expected


def test_code_blocks(links):
    """The content of a code block doesn't change, only its indentation."""
    code = lines("```", "<b>a</b>", "", "", f"  [x]({url(2)})", "# b", "```")
    assert convert(code, links) == code
    indented = lines("  ```", "  <b>a</b>", "", "", f"    [x]({url(2)})", "  # b", "  ```")
    assert convert(lines("<toggle>", "T", "", code, "</toggle>"), links) == f"- T\n\n{indented}"
    quoted = lines("> Q", ">", "> ```", "> a", "> ```")
    assert convert(lines("<quote>", "Q", "", "```", "a", "```", "</quote>"), links) == quoted


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"[text]({url(2)})", "[text](<Home/Sub [1].md>)"),
        (f"[text]({url(2)}#{short_id(8)})", "[text](<Home/Sub [1].md>)"),
        (f"[text](<{url(4)}?v={short_id(8)}>)", "[text](<Home/Tasks.tsv>)"),
        (f"[text]({url(3)})", "[text](<Home/Tasks.tsv>)"),
        (f"[text](https://my.notion.site/{short_id(2)})", "[text](<Home/Sub [1].md>)"),
        (
            f"[text](https://example.com/{short_id(2)})",
            f"[text](https://example.com/{short_id(2)})",
        ),
        (f"[text]({url(7)})", f"[text]({url(7)})"),
        (f"\\[text\\]({url(2)})", f"\\[text\\]({url(2)})"),
        (f'<mention url="{url(2)}">Old</mention>', r"[Sub \[\*1\*\]](<Home/Sub [1].md>)"),
        (f'<mention url="{url(4)}" type="database" />', "[Tasks](<Home/Tasks.tsv>)"),
        (f'<mention url="{url(7)}">Far</mention>', f"[Far](<{url(7)}>)"),
        (f'<mention url="{url(7)}" />', f'<mention url="{url(7)}" />'),
        (
            f'<mention url="user://{make_id(5)}">Someone</mention>',
            f'<mention url="user://{make_id(5)}">Someone</mention>',
        ),
        ('<link-preview url="https://a.b/c" />', "[https://a.b/c](<https://a.b/c>)"),
    ],
)
def test_links(links, text, expected):
    """Links lead to the files in the mirror. The others don't change."""
    assert convert(text, links) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f'<page url="{url(2)}">\nOld\n</page>', r"[Sub \[\*1\*\]](<Home/Sub [1].md>)"),
        (f'<page url="{url(7)}">\nFar\n</page>', f"[Far](<{url(7)}>)"),
        (f'<page url="{url(7)}"></page>', f"[Untitled](<{url(7)}>)"),
        (
            f'<page url="{url(2)}" color="red">\nOld\n</page>',
            r'<span color="red">[Sub \[\*1\*\]](<Home/Sub [1].md>)</span>',
        ),
        (
            f'<database url="{url(4)}" inline="true">\nTasks\n</database>',
            "[Tasks](<Home/Tasks.tsv>)",
        ),
        (
            f'<database url="{url(8)}" data-source-url="collection://{make_id(3)}"></database>',
            "[Tasks](<Home/Tasks.tsv>)",
        ),
    ],
)
def test_children(links, text, expected):
    """Sub-pages and databases become links with their current title."""
    assert convert(text, links) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f'<image source="{FILE}?s=1" />', "![](<../files/a b.{91}.png>)"),
        (f"![Caption]({FILE}?s=1)", "![Caption](<../files/a b.{91}.png>)"),
        (
            f'<image source="{FILE}?s=1&amp;t=2" color="red" />',
            '<image source="../files/a b.{91}.png" color="red" />',
        ),
        (f'<pdf source="{FILE}?s=1" />', "[a b.png](<../files/a b.{91}.png>)"),
        (f'<file source="{FILE}?s=1">\nMy file\n</file>', "[My file](<../files/a b.{91}.png>)"),
        ('<bookmark source="https://a.b" />', "[https://a.b](<https://a.b>)"),
        ("![Caption](https://a.b/c.png)", "![Caption](https://a.b/c.png)"),
        (f"[{FILE}]({FILE}?s=1)", "[../files/a b.{91}.png](<../files/a b.{91}.png>)"),
        ("Not a URL: https://[a", "Not a URL: https://[a"),
        ('<file source="https://[a/b.pdf" />', "[b.pdf](<https://[a/b.pdf>)"),
    ],
)
def test_media(links, text, expected):
    """Files lead to `files/`."""
    assert convert(text, links) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f'<video source="{LARGE_FILE}?s=1" />', f"[a b.png (456 MB)](<{url(1)}>)"),
        (f'<video source="{LARGE_FILE}?s=1">\nFilm\n</video>', f"[Film (456 MB)](<{url(1)}>)"),
        (f'<image source="{LARGE_FILE}?s=1&amp;t=2" />', f"[a b.png (456 MB)](<{url(1)}>)"),
        (f"![Caption]({LARGE_FILE}?s=1&t=2)", f"[Caption (456 MB)](<{url(1)}>)"),
        (f'<image source="{FAILED_FILE}?s=1" />', f"[a b.png](<{url(1)}>)"),
        (f'<embed source="{FAILED_FILE}?s=1" />', f'<embed source="{url(1)}" />'),
    ],
)
def test_missing_files(links, text, expected):
    """A file that isn't in `files/` leads to its page in Notion, with its size if it's known."""
    assert convert(text, links) == expected


def test_toggles_join_the_list(links):
    """Toggles become items of the list around them, with their content indented."""
    markdown = lines(
        "- Bullet",
        "",
        "<toggle>",
        "One",
        "",
        "Paragraph",
        "",
        "- Nested",
        "",
        "<toggle>",
        "Two",
        "</toggle>",
        "</toggle>",
        "",
        "<toggle>",
        "</toggle>",
        "",
        "- Bullet",
        "",
        "Text",
    )
    assert convert(markdown, links) == lines(
        "- Bullet",
        "- One",
        "",
        "  Paragraph",
        "",
        "  - Nested",
        "  - Two",
        "-",
        "- Bullet",
        "",
        "Text",
    )


def test_blocks_in_list_items(links):
    """In a list item, tags are indented. Only the list items are joined."""
    markdown = lines(
        "1. Number",
        "",
        "   <toggle>",
        "   Toggle",
        "",
        "   - Nested",
        "   </toggle>",
        "",
        "   <p>",
        "   Paragraph",
        "   </p>",
        "2. Next",
    )
    assert convert(markdown, links) == lines(
        "1. Number", "   - Toggle", "     - Nested", "", "   Paragraph", "2. Next"
    )


def test_colored_blocks(links):
    """The color stays, around the text of the block."""
    markdown = lines(
        "<ul>",
        '<li color="red">',
        "One",
        "",
        "- Nested",
        "</li>",
        "<li>",
        "Two",
        "</li>",
        "</ul>",
        "",
        "<ol>",
        '<li color="red">',
        "One",
        "</li>",
        "<li>",
        "Two",
        "</li>",
        "</ol>",
        "",
        '<todo checked="true" color="blue_bg">',
        "Done",
        "</todo>",
        "",
        '<p color="red">',
        "Text",
        "</p>",
        "",
        '<quote color="red">',
        "Quote",
        "",
        "- Nested",
        "</quote>",
    )
    assert convert(markdown, links) == lines(
        '- <span color="red">One</span>',
        "  - Nested",
        "- Two",
        '1. <span color="red">One</span>',
        "2. Two",
        '- [x] <span color="blue_bg">Done</span>',
        "",
        '<span color="red">Text</span>',
        "",
        '> <span color="red">Quote</span>',
        ">",
        "> - Nested",
    )


def test_headings(links):
    """Colored headings and toggle headings are regular ones, with two blank lines before them."""
    markdown = lines(
        "# One",
        "",
        "## Two",
        "",
        "Text",
        "",
        '<h2 color="red">',
        "Red",
        "</h2>",
        "",
        '<toggle heading="h3" color="blue">',
        "Toggle",
        "",
        "Text",
        "",
        "#### Nested",
        "</toggle>",
        "",
        "---",
        "",
        "# After a divider",
        "",
        "<callout>",
        "# In a callout",
        "</callout>",
    )
    assert convert(markdown, links) == lines(
        "# One",
        "",
        "## Two",
        "",
        "Text",
        "",
        "",
        '## <span color="red">Red</span>',
        "",
        '### <span color="blue">Toggle</span>',
        "",
        "Text",
        "",
        "",
        "#### Nested",
        "",
        "---",
        "",
        "# After a divider",
        "",
        "<callout>",
        "# In a callout",
        "</callout>",
    )


def test_other_tags_stay(links):
    """Tags without equivalent stay, but what's in them is converted."""
    markdown = lines(
        '<callout icon="💡">',
        "<b>Text</b>",
        "",
        "<toggle>",
        "Toggle",
        "</toggle>",
        "</callout>",
        "",
        "<p>",
        "Paragraph with",
        "",
        "a nested <b>one</b>",
        "</p>",
        "",
        "<toggle>",
        "Without end",
    )
    assert convert(markdown, links) == lines(
        '<callout icon="💡">',
        "**Text**",
        "",
        "- Toggle",
        "</callout>",
        "",
        "<p>",
        "Paragraph with",
        "",
        "a nested **one**",
        "</p>",
        "",
        "<toggle>",
        "Without end",
    )


def test_empty_paragraphs(links):
    """Empty paragraphs disappear, and only one blank line stays."""
    assert convert(lines("One", "", "<p />", "", "<p />", "", "Two", "", ""), links) == "One\n\nTwo"
