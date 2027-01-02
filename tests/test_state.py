import json
from pathlib import Path

import pytest

from notion_mirror.repo.state import (
    STATE_VERSION,
    StateError,
    StateItem,
    items_below,
    load_state,
    save_state,
)

PAGE = StateItem("page", "data/A.b.md", None, "A.b", "2026-12-24T10:00:00Z")
DATABASE = StateItem("database", "data/A.b/T.tsv", "1", "T", "2026-12-24T10:00:00Z", "9")


def test_save_and_load():
    """The state comes back unchanged, and the same state gives the same file."""
    assert load_state() is None
    save_state({"2": DATABASE, "1": PAGE})
    text = Path(".notion-mirror/state.json").read_text()
    assert load_state() == {"1": PAGE, "2": DATABASE}
    save_state({"1": PAGE, "2": DATABASE})
    assert Path(".notion-mirror/state.json").read_text() == text
    assert "database_id" not in json.loads(text)["items"]["1"]


def test_newer_state():
    """The state of a newer version of the tool is refused."""
    save_state({})
    data = json.loads(Path(".notion-mirror/state.json").read_text())
    data["versions"]["state"] = STATE_VERSION + 1
    Path(".notion-mirror/state.json").write_text(json.dumps(data))
    with pytest.raises(StateError, match="upgrade"):
        load_state()


def test_stem():
    """Only the extension of the tool is removed."""
    assert PAGE.stem == "data/A.b"


def test_items_below():
    """Also through several levels. Loops and unknown parents don't matter."""
    parents = {"1": None, "2": "1", "3": "2", "4": "x", "5": "6", "6": "5"}
    assert items_below(["2"], parents) == {"2", "3"}
    assert items_below(["1", "y"], parents) == {"1", "2", "3"}
    assert items_below([], parents) == set()
