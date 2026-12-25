import pytest

from notion_mirror.notion.ids import parse_block_id, parse_id

ID = "12a3b4d5efa678bcd90ef1ab234c567d"
DASHED = "12a3b4d5-efa6-78bc-d90e-f1ab234c567d"


@pytest.mark.parametrize(
    "value",
    [
        ID,
        DASHED,
        ID.upper(),
        f" {ID} ",
        f"https://www.notion.so/{ID}",
        f"https://www.notion.so/me/My-Title-{ID}?v=aaaabbbbccccddddeeeeffff00001111&pvs=4",
        f"https://app.notion.com/p/{DASHED}#aaaabbbbccccddddeeeeffff00001111",
    ],
)
def test_parse_id(value):
    """IDs are found with or without dashes, and in all kinds of Notion URLs."""
    assert parse_id(value) == ID


@pytest.mark.parametrize("value", ["", "Title", ID[:-1], f"a{ID}", "https://example.com/page"])
def test_parse_id_without_id(value):
    """Anything else gives None."""
    assert parse_id(value) is None


def test_parse_block_id():
    """The block ID comes after the `#`, the page ID doesn't count."""
    assert parse_block_id(f"https://notion.com/{'a' * 32}#{DASHED}") == ID
    assert parse_block_id(f"https://notion.com/{ID}") is None
