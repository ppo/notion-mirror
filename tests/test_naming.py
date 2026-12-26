import pytest

from notion_mirror.render.naming import MAX_BYTES, Naming, unique_names
from notion_mirror.settings import load_settings

ID = "0" * 32


@pytest.fixture
def naming() -> Naming:
    """The default rules."""
    return Naming(load_settings()["naming"])


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Wiring", "Wiring"),
        ("e\u0301te\u0301", "été"),  # Decomposed, like on macOS.
        ("Ｗｈｙ？ ＡＢ", "Why AB"),
        ("a\x00b\u200bc\ufeff", "abc"),
        ("two\nlines\tand  spaces", "two lines and spaces"),
        ("👨\u200d👩\u200d👧", "👨\u200d👩\u200d👧"),
        ("Use <Tag> – it's 'here'", "Use “Tag” - it’s ‘here’"),
        ("a/b\\c|d", "a-b-c-d"),
        ("Why? *Now*: #1", "Why Now - 1"),
        ("- ...Draft. .", "Draft"),
        ("v1.2", "v1.2"),
        ("Foo.md", "Foo_md"),
        ("Foo.TSV", "Foo_TSV"),
        ("Foo.md.txt", "Foo.md.txt"),
        ("", "Untitled"),
        ("???", "Untitled"),
    ],
)
def test_safe_filename(naming, title, expected):
    """A title becomes a name that works in paths and links."""
    assert naming.safe_filename(title) == expected


def test_long_titles(naming):
    """A name is cut after 100 characters, or earlier if it has too many bytes."""
    assert naming.safe_filename("x" * 99 + " y") == "x" * 99
    name = naming.safe_filename("👨\u200d👩\u200d👧" * 30)
    assert len(name.encode()) <= MAX_BYTES
    assert not name.endswith("\u200d")


@pytest.mark.parametrize(
    ("original", "expected"),
    [
        ("My photo?.png", f"My photo.{{{ID}}}.png"),
        ("notes.md", f"notes.{{{ID}}}.md"),
        ("README", f"README.{{{ID}}}"),
        ("?.png", f"Untitled.{{{ID}}}.png"),
    ],
)
def test_safe_file(naming, original, expected):
    """A file keeps its extension, and the ID comes before it."""
    assert naming.safe_file(original, ID) == expected


def test_names_of_the_last_run():
    """An item keeps its suffix, unless its name changes. Then it gets the first free one."""
    names = ["Ideas", "Ideas", "Ideas", "New", "Ideas.{5}"]
    current = [None, "ideas.{2}", "Ideas", "Ideas.{3}", "Ideas.{5}"]
    taken = {"new"}
    assert unique_names(names, current, taken) == [
        "Ideas.{1}",
        "Ideas.{2}",
        "Ideas",
        "New.{1}",
        "Ideas.{5}",
    ]
    assert "ideas.{1}" in taken


def test_unique_names():
    """The first one keeps its name. The next ones get the first free number."""
    names = ["Ideas", "ideas", "Ideas.{2}", "IDEAS", "Other"]
    assert unique_names(names) == ["Ideas", "ideas.{1}", "Ideas.{2}", "IDEAS.{3}", "Other"]
