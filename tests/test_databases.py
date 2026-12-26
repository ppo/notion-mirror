import pytest
from conftest import make_id

from notion_mirror.render.databases import _cell, column_names


@pytest.fixture
def entry() -> dict:
    """The raw entry of a database with four properties, and without view."""
    properties = {
        "Done": {"id": "a%3Ab", "type": "checkbox"},
        "Name": {"id": "title", "type": "title"},
        "Due": {"id": "due", "type": "date"},
        "Note": {"id": "note", "type": "rich_text"},
    }
    return {"id": make_id(1), "view": None, "data_source": {"properties": properties}}


def test_columns_without_view(entry):
    """Without view, the title comes first."""
    assert column_names(entry) == ["Name", "Done", "Due", "Note"]


def test_columns_of_the_view(entry):
    """The visible columns come first, then the hidden ones, then those that the view ignores."""
    columns = [
        {"property_id": "due", "visible": False},
        {"property_id": "a:b", "visible": True},
        {"property_id": "deleted", "visible": True},
        {"property_id": "title", "visible": True},
    ]
    entry["view"] = {"configuration": {"type": "table", "properties": columns}}
    assert column_names(entry) == ["Done", "Name", "Due", "Note"]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, ""),
        ([], ""),
        (True, "true"),
        (12.5, "12.5"),
        ("a\tb\\\r\nc", "a\\tb\\\\\\nc"),
        ({"start": "2026-05-01", "end": "2026-05-02"}, "2026-05-01, 2026-05-02"),
        (['é "a"\n', 1], '["é \\"a\\"\\n", 1]'),
        ([{"start": "a", "end": "b"}], '["a, b"]'),
        (
            {"name": "Here", "address": "Street 1, City", "lat": 1, "lon": 2},
            "Here, Street 1, City (1, 2)",
        ),
        ({"name": None, "address": None, "lat": 1, "lon": 2}, "(1, 2)"),
    ],
)
def test_cells(value, expected):
    """A value never breaks the lines and columns of the table."""
    assert _cell(value) == expected
