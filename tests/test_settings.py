from pathlib import Path

import pytest

from notion_mirror.settings import (
    SettingsError,
    changed_settings,
    has_stored_token,
    load_settings,
    load_token,
    store_token,
)


def write_settings(text: str) -> None:
    """Create the `settings.yaml` of the data repo."""
    Path(".notion-mirror/settings.yaml").write_text(text, "utf-8")


def test_defaults():
    """Without `settings.yaml`, the defaults apply."""
    settings = load_settings()
    assert settings["exclude"] == []
    assert settings["deletion"]["max_items"] == 10
    assert settings["naming"]["reserved"]["/"] == "-"


def test_only_the_given_keys_change():
    """Mappings are merged key by key, also nested ones."""
    write_settings("deletion:\n  max_items: 3\nnaming:\n  reserved:\n    '?': '!'\nfiles:\n")
    settings = load_settings()
    assert settings["deletion"]["max_items"] == 3
    assert settings["naming"]["reserved"]["?"] == "!"
    assert settings["naming"]["reserved"]["/"] == "-"
    assert settings["files"]["max_size_mb"] == 97


def test_lists_replace_the_default():
    """An empty list replaces the default list."""
    write_settings("naming:\n  replacements:\n")
    assert load_settings()["naming"]["replacements"] == []


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("deletions: 1", "unknown key `deletions`"),
        ("naming:\n  max: 1", "unknown key `naming.max`"),
        ("naming: 3", "`naming` must contain keys"),
        ("a: [", "isn't valid YAML"),
    ],
)
def test_invalid_settings(text, message):
    """Typos and invalid YAML give a clear message."""
    write_settings(text)
    with pytest.raises(SettingsError, match=message):
        load_settings()


def test_token(monkeypatch):
    """The `.env` of the data repo wins over the environment."""
    with pytest.raises(SettingsError, match="No Notion token"):
        load_token()
    monkeypatch.setenv("NOTION_TOKEN", "from environment")
    assert load_token() == "from environment"
    Path(".env").write_text("# NOTION_TOKEN=old\nOTHER=1\nexport NOTION_TOKEN='from file'\n")
    assert load_token() == "from file"


def test_default_replacements_in_a_list():
    """The item `defaults` adds the default rules at its place."""
    defaults = load_settings()["naming"]["replacements"]
    write_settings("naming:\n  replacements:\n    - ['a', 'b']\n    - defaults\n")
    assert load_settings()["naming"]["replacements"] == [["a", "b"], *defaults]


@pytest.mark.parametrize(
    "text",
    [
        "replacements: [['(', '']]",
        "replacements: [['a', '\\1']]",
        "replacements: ['a']",
        "replacements: [['a']]",
        "reserved: {'/': '|'}",
        "reserved: {'/': }",
        "reserved: {'!': ''}",
    ],
)
def test_invalid_naming_rules(text):
    """A rule that can't work is an error at the start, not in the middle of a run."""
    write_settings(f"naming:\n  {text}\n")
    with pytest.raises(SettingsError, match="naming"):
        load_settings()


def test_changed_settings():
    """Only the settings with another value than the default are returned, by path."""
    assert changed_settings() == {}
    write_settings("deletion:\n  max_items: 3\nfiles:\n  max_size_mb: 97\nexclude: [a]\n")
    assert changed_settings() == {"deletion.max_items": (3, 10), "exclude": (["a"], [])}


def test_store_token():
    """The token is added to `.env`. Only the user can read a new file."""
    store_token("one")
    assert Path(".env").stat().st_mode & 0o777 == 0o600
    assert load_token() == "one"
    Path(".env").write_text("OTHER=1")
    assert not has_stored_token()
    store_token("two")
    assert Path(".env").read_text() == "OTHER=1\nNOTION_TOKEN=two\n"
    assert has_stored_token()
