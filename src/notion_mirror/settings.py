"""Settings and secrets of the data repo."""

import os
import re
from importlib.resources import files
from pathlib import Path
from typing import Any

import yaml

SETTINGS_FILE = Path("settings.yaml")
ENV_FILE = Path(".env")
TOKEN_NAME = "NOTION_TOKEN"

# In these lists, an empty key means an empty list.
LIST_KEYS = {"exclude", "naming.replacements"}


class SettingsError(Exception):
    """A setting or the token is missing or invalid."""


def load_settings() -> dict[str, Any]:
    """Return the default settings, overridden by the data repo's `settings.yaml`."""
    default_text = files("notion_mirror").joinpath("default-settings.yaml").read_text("utf-8")
    settings = _merge(yaml.safe_load(default_text), {})
    default_replacements = settings["naming"]["replacements"]
    if SETTINGS_FILE.exists():
        try:
            overrides = yaml.safe_load(SETTINGS_FILE.read_text("utf-8")) or {}
        except yaml.YAMLError as error:
            raise SettingsError(f"{SETTINGS_FILE} isn't valid YAML: {error}") from error
        settings = _merge(settings, overrides)
    naming = settings["naming"]
    naming["replacements"] = _replacement_rules(naming["replacements"], default_replacements)
    _check_reserved(naming["reserved"])
    return settings


def _replacement_rules(rules: list, defaults: list) -> list[list[str]]:
    """Return valid replacement rules, with the default ones in place of the item `defaults`."""
    result = []
    for rule in rules:
        if rule == "defaults":
            result += defaults
            continue
        try:
            pattern, replacement = rule
            # The empty alternative always matches, so that the replacement is checked too.
            re.sub(f"{pattern}|", replacement, "")
        except (TypeError, ValueError, re.error, IndexError) as error:
            raise SettingsError(f"`naming.replacements`: invalid rule {rule}: {error}") from error
        result.append(rule)
    return result


def _check_reserved(reserved: dict[str, str]) -> None:
    """Refuse a replacement that contains a reserved character."""
    for char, replacement in reserved.items():
        if not isinstance(replacement, str) or set(replacement) & set(reserved):
            raise SettingsError(f"`naming.reserved`: invalid replacement for `{char}`")


def _merge(defaults: Any, overrides: Any, prefix: str = "") -> dict[str, Any]:
    """Return the defaults with the overrides applied. An unknown key is an error."""
    if not isinstance(overrides, dict):
        raise SettingsError(f"{SETTINGS_FILE}: `{prefix.rstrip('.')}` must contain keys")
    if unknown := [prefix + str(key) for key in overrides if key not in defaults]:
        raise SettingsError(f"{SETTINGS_FILE}: unknown key `{unknown[0]}`")
    merged = {}
    for key, default in defaults.items():
        path = f"{prefix}{key}"
        value = overrides.get(key, default)
        if isinstance(default, dict):
            merged[key] = _merge(default, overrides.get(key) or {}, f"{path}.")
        elif path in LIST_KEYS and value is None:
            merged[key] = []
        else:
            merged[key] = value
    return merged


def load_token() -> str:
    """Return the Notion token from `.env`, otherwise from the environment."""
    if token := find_token():
        return token
    raise SettingsError(f"No Notion token: set `{TOKEN_NAME}` in `{ENV_FILE}`")


def find_token() -> str | None:
    """Return the Notion token, or None if there's none."""
    return _read_env_file().get(TOKEN_NAME) or os.environ.get(TOKEN_NAME)


def _read_env_file() -> dict[str, str]:
    """Return the variables in `.env`, by name."""
    if not ENV_FILE.exists():
        return {}
    values = {}
    for line in ENV_FILE.read_text("utf-8").splitlines():
        name, separator, value = line.strip().removeprefix("export ").partition("=")
        if separator and not name.startswith("#"):
            values[name.strip()] = value.strip().strip("\"'")
    return values
