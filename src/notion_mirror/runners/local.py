"""A machine as the place where the tool runs: a Mac, or a Linux server."""

import os
import re
import shlex
import shutil
import sys
from importlib.resources import files
from pathlib import Path
from string import Template
from xml.sax.saxutils import escape

SCHEDULE_DIR = Path("schedule")
CRON_FILE = SCHEDULE_DIR / "notion-mirror.cron"
LAUNCH_AGENTS = Path("Library/LaunchAgents")  # In the home folder.


def is_set_up() -> bool:
    """Say if `init` has already created the schedule of a machine."""
    return SCHEDULE_DIR.exists()


def setup_files() -> dict[Path, str]:
    """Return the files that `init` creates for this runner: their text by path."""
    if _is_mac():
        return {_launchd_file(): _launchd_text()}
    return {CRON_FILE: _cron_text()}


def activation_command() -> str:
    """Return the command that activates the schedule on this machine."""
    if not _is_mac():
        return f"(crontab -l 2>/dev/null; cat {CRON_FILE}) | crontab -"
    source = _launchd_file()
    # launchd only loads the files of this folder after a restart.
    target = shlex.quote(str(Path.home() / LAUNCH_AGENTS / source.name))
    return (
        f"cp {source} {target}"
        f" && (launchctl bootout gui/$(id -u)/{_label()} 2>/dev/null; true)"
        f" && launchctl bootstrap gui/$(id -u) {target}"
    )


def _is_mac() -> bool:
    """Say if this is a Mac, where launchd replaces cron."""
    return sys.platform == "darwin"


def _label() -> str:
    """Return the name of the job. Several data repos on a Mac need different ones."""
    return "notion-mirror." + re.sub(r"[^A-Za-z0-9_-]+", "-", Path.cwd().name)


def _launchd_file() -> Path:
    """Return the path of the launchd file."""
    return SCHEDULE_DIR / f"{_label()}.plist"


def _launchd_text() -> str:
    """Return the launchd file. launchd needs full paths, and doesn't know the `PATH` of a shell."""
    programs = [str(Path(path).parent) for name in ("uv", "git") if (path := shutil.which(name))]
    values = {
        "label": _label(),
        "folder": str(Path.cwd()),
        "uv": _uv(),
        "path": os.pathsep.join(dict.fromkeys([*programs, "/usr/bin", "/bin"])),
        "log": str(Path.home() / "Library/Logs" / f"{_label()}.log"),
    }
    return _template("launchd.plist", {name: escape(value) for name, value in values.items()})


def _cron_text() -> str:
    """Return the cron file."""
    folder = Path.cwd()
    values = {
        "folder": str(folder),
        # In a cron line, `%` means a line break.
        "quoted_folder": shlex.quote(str(folder)).replace("%", r"\%"),
        "quoted_uv": shlex.quote(_uv()).replace("%", r"\%"),
    }
    return _template("crontab", values)


def _uv() -> str:
    """Return the full path of `uv`. `init` has checked that it's installed."""
    return shutil.which("uv") or "uv"


def _template(name: str, values: dict[str, str]) -> str:
    """Return the text of a template with its values."""
    text = files("notion_mirror").joinpath("templates", name).read_text("utf-8")
    return Template(text).substitute(values)
