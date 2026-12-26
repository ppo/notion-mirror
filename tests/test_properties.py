import pytest
from conftest import make_id, rich_text, short_id

from notion_mirror.notion.ids import notion_url
from notion_mirror.render.links import Links, Mirror
from notion_mirror.render.naming import Naming
from notion_mirror.render.properties import icon, property_value
from notion_mirror.settings import load_settings

HOSTED = f"https://prod-files-secure.s3.us-west-2.amazonaws.com/{make_id(9)}/a.png"


@pytest.fixture
def links() -> Links:
    """Links in an empty mirror, with one file."""
    mirror = Mirror([], Naming(load_settings()["naming"]), {short_id(9): "a.{9}.png"})
    return Links(mirror, "pages/Tasks/Row.md")


@pytest.mark.parametrize(
    ("kind", "value", "expected"),
    [
        ("title", rich_text("a\nb"), "a\nb"),
        ("rich_text", [], None),
        ("number", 0, 0),
        ("checkbox", False, False),
        ("select", {"name": "One"}, "One"),
        ("status", None, None),
        ("multi_select", [{"name": "One"}, {"name": "Two"}], ["One", "Two"]),
        ("date", {"start": "2026-05-01", "end": None}, "2026-05-01"),
        (
            "date",
            {"start": "2026-05-01T14:30:00.000+02:00", "end": "2026-05-02T14:30:00.000+02:00"},
            {"start": "2026-05-01T14:30:00+02:00", "end": "2026-05-02T14:30:00+02:00"},
        ),
        ("people", [{"id": "1", "name": "Someone"}, {"id": "2"}], ["Someone", "2"]),
        ("created_by", {"id": "1", "name": "Someone"}, ["Someone"]),
        ("created_time", "2026-05-01T14:30:00.000Z", "2026-05-01T14:30:00Z"),
        ("relation", [{"id": make_id(7)}], [notion_url(short_id(7))]),
        (
            "files",
            [
                {"type": "file", "file": {"url": f"{HOSTED}?s=1"}},
                {"type": "external", "external": {"url": "https://a.b/c.png"}},
            ],
            ["../../files/a.{9}.png", "https://a.b/c.png"],
        ),
        ("unique_id", {"prefix": "ROW", "number": 1}, "ROW-1"),
        ("unique_id", {"prefix": None, "number": 1}, "1"),
        ("formula", {"type": "string", "string": None}, None),
        ("formula", {"type": "date", "date": {"start": "2026-05-01", "end": None}}, "2026-05-01"),
        ("rollup", {"type": "number", "number": 26, "function": "sum"}, 26),
        (
            "rollup",
            {
                "type": "array",
                "array": [
                    {"type": "title", "title": rich_text("One")},
                    {"type": "multi_select", "multi_select": [{"name": "A"}, {"name": "B"}]},
                    {"type": "number", "number": None},
                ],
            },
            ["One", "A", "B"],
        ),
        (
            "place",
            {"lat": 1.5, "lon": 2, "name": "Here", "address": None, "google_place_id": "x"},
            {"name": "Here", "address": None, "lat": 1.5, "lon": 2},
        ),
        ("verification", {"state": "unverified", "verified_by": None}, "unverified"),
        (
            "verification",
            {"state": "verified", "verified_by": {"id": "1", "name": "Someone"}},
            "verified by Someone",
        ),
    ],
)
def test_property_value(links, kind, value, expected):
    """Each type of property has a simple value."""
    assert property_value({"type": kind, kind: value}, links) == expected


def test_unknown_type(links, caplog):
    """A new type isn't lost, and gives only one warning."""
    prop = {"type": "future", "future": {"a": 1}}
    assert property_value(prop, links) == '{"a": 1}'
    property_value(prop, links)
    assert caplog.text.count("future") == 1


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ({"type": "emoji", "emoji": "🙂"}, "🙂"),
        ({"type": "external", "external": {"url": "https://a.b/c.png"}}, "https://a.b/c.png"),
        ({"type": "file", "file": {"url": f"{HOSTED}?s=1"}}, "../../files/a.{9}.png"),
        (
            {"type": "custom_emoji", "custom_emoji": {"name": "a", "url": HOSTED}},
            "../../files/a.{9}.png",
        ),
        ({"type": "icon", "icon": {"name": "pizza", "color": "blue"}}, "pizza (blue)"),
    ],
)
def test_icon(links, value, expected):
    """An icon is an emoji, a file, a URL, or the name of an icon of Notion."""
    assert icon(value, links) == expected
