"""A machine that starts the tool by itself: a Mac, or a Linux server.

With the `local` runner, the tool also runs there. With `github`, it only starts the run on GitHub.
"""

import getpass
import os
import plistlib
import re
import shlex
import shutil
import sys
from importlib.resources import files
from pathlib import Path
from string import Template
from xml.parsers.expat import ExpatError
from xml.sax.saxutils import escape

from notion_mirror.runners.schedule import Schedule

LAUNCH_AGENTS = Path("Library/LaunchAgents")  # In the home folder.
CRON_DIR = Path("/etc/cron.d")
# The keys of launchd, in the order of a cron line.
_LAUNCHD_FIELDS = ("Minute", "Hour", "Day", "Month", "Weekday")


class ScheduleError(Exception):
    """The schedule file can't be created."""


# The schedule file


def schedule_file() -> Path:
    """Return the path of the file that `init` creates. Its name also is the name of the job.

    It contains the folder, because several data repos on a machine need different names. On Linux,
    it has no dot, because cron ignores such files.
    """
    folder = re.sub(r"[^A-Za-z0-9_-]+", "-", Path.cwd().name)
    return Path(f"notion-mirror.{folder}.plist" if _is_mac() else f"notion-mirror-{folder}")


def schedule_text() -> str:
    """Return the text of the schedule file. It needs full paths, without the `PATH` of a shell."""
    folder, uv = str(Path.cwd()), shutil.which("uv") or "uv"
    if re.search(r"[\x00-\x1f\x7f]", folder):
        # In a cron file, the text after a line break would be a job of its own.
        raise ScheduleError(f"the path of this folder contains a control character: {folder!r}")
    programs = [shutil.which(name) for name in ("uv", "git", "gh")]
    folders = [str(Path(program).parent) for program in programs if program]
    values = {
        "folder": folder,
        "path": os.pathsep.join(dict.fromkeys([*folders, "/usr/bin", "/bin"])),
    }
    if _is_mac():
        label = schedule_file().stem
        log = str(Path.home() / "Library/Logs" / f"{label}.log")
        values |= {"label": label, "log": log, "uv": uv}
        return _template("launchd.plist", {name: escape(text) for name, text in values.items()})
    values |= {
        "user": getpass.getuser(),
        # In a cron line, `%` means a line break.
        "quoted_folder": shlex.quote(folder).replace("%", r"\%"),
        "quoted_uv": shlex.quote(uv).replace("%", r"\%"),
    }
    return _template("crontab", values)


def activation_command() -> str:
    """Return the command that moves the schedule file to its place, and activates it."""
    source = schedule_file()
    target = shlex.quote(str(active_file()))
    if not _is_mac():
        # cron only accepts files of root that nobody else can change.
        return f"sudo install -m 644 {source} {target} && rm {source}"
    # launchd only loads the files of this folder after a restart.
    return (
        f"mkdir -p {shlex.quote(str(active_file().parent))}"
        f" && mv {source} {target}"
        f" && (launchctl bootout gui/$(id -u)/{source.stem} 2>/dev/null; true)"
        f" && launchctl bootstrap gui/$(id -u) {target}"
    )


# The active schedule


def active_file() -> Path:
    """Return where the schedule file is once it's active."""
    folder = Path.home() / LAUNCH_AGENTS if _is_mac() else CRON_DIR
    return folder / schedule_file().name


def start_times(path: Path) -> str | None:
    """Return the start times in a schedule file, in words. None if they can't be found."""
    try:
        lines = _launchd_lines(path) if _is_mac() else _cron_lines(path)
    except (AttributeError, ExpatError, KeyError, OSError, ValueError):  # Changed by the user.
        return None
    times = []
    for line in lines:
        if not (match := re.fullmatch(r"(\d+) (\d+(?:,\d+)*) \* \* \*", line)):
            return "; ".join(str(Schedule(line, "local time")) for line in lines)
        times += [f"{int(hour):02}:{int(match[1]):02}" for hour in match[2].split(",")]
    return f"daily at {', '.join(times)} local time" if times else None


def _launchd_lines(path: Path) -> list[str]:
    """Return the start times in a launchd file, as the first five fields of a cron line."""
    starts = plistlib.loads(path.read_bytes())["StartCalendarInterval"]
    if isinstance(starts, dict):
        starts = [starts]
    return [" ".join(str(start.get(name, "*")) for name in _LAUNCHD_FIELDS) for start in starts]


def _cron_lines(path: Path) -> list[str]:
    """Return the first five fields of the lines in a cron file, without the other ones."""
    lines = path.read_text("utf-8").splitlines()
    return [" ".join(line.split()[:5]) for line in lines if re.match(r"[\d*]", line)]


def _is_mac() -> bool:
    """Say if this is a Mac, where launchd replaces cron."""
    return sys.platform == "darwin"


def _template(name: str, values: dict[str, str]) -> str:
    """Return the text of a template with its values."""
    text = files("notion_mirror").joinpath("templates", name).read_text("utf-8")
    return Template(text).substitute(values)
