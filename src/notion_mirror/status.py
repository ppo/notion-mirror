"""Overview of the data repo, and the runs on GitHub."""

from collections import Counter
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

from notion_mirror.repo import git
from notion_mirror.repo.files import local_files
from notion_mirror.repo.git import GitError
from notion_mirror.repo.state import StateItem, last_tool_version, load_state, tool_version
from notion_mirror.runners import github, local
from notion_mirror.runners.github import GitHubError, Run, Runs
from notion_mirror.runners.schedule import Schedule
from notion_mirror.settings import changed_settings, load_settings

# How close a run must be for a banner.
CLOSE = timedelta(hours=1)


def show_runs() -> bool:
    """Print the runs on GitHub. Return True if one is in progress or waiting."""
    if not github.is_runner():
        raise GitHubError(
            f"this data repo isn't updated on GitHub: there's no `{github.WORKFLOW_FILE}`"
        )
    runs, schedules = github.get_runs(), github.schedules()
    for run in runs.active:
        print(f"{_label(run)} since {local_time(run.start)}: {run.url}")
    print("\n".join(_lines(_run_rows(runs, schedules))))
    return bool(runs.active)


def show_status() -> None:
    """Print what a user wants to know at a glance."""
    git.check_root()
    state = load_state()
    updates: list[tuple[str, str]] = []
    if change := git.last_change():
        updates.append(("Last change", local_time(change)))
    else:
        updates.append(("Last change", "none yet"))
    if github.is_runner():
        schedules = github.schedules()
        banners, rows = _ask_github(schedules)
        for banner in banners:
            print(banner)
        if banners:
            print()
        updates += rows or _schedule_rows(schedules)
    updates.append(("This machine", _schedule_here()))

    _print_section("Updates", _lines(updates))
    counts = Counter(item.type for item in (state or {}).values())
    stats = f"{counts['page']} pages, {counts['database']} databases, {len(local_files())} files"
    _print_section("Stats", [stats])
    _print_section("Tool", _lines(_tool_rows()))
    _print_section("Mirrored", _roots(state or {}))
    if excluded := load_settings()["exclude"]:
        _print_section("Excluded", map(str, excluded))


def _ask_github(schedules: list[Schedule]) -> tuple[list[str], list[tuple[str, str]]]:
    """Return the banners, and the rows about the runs. Without network, there are no rows."""
    try:
        behind = git.commits_behind()
        runs = github.get_runs()
    except (GitError, GitHubError) as error:
        return [f"⚠️ This is only what your clone knows, because of an error: {error}"], []
    now = datetime.now(UTC)
    banners = []
    if behind:
        banners.append(f"⚠️ Newer commits on GitHub: {behind}. To get them: `git pull`")
    banners += [f"⏳ {_label(run)} since {local_time(run.start)}: {run.url}" for run in runs.active]
    if (last := runs.last) and now - last.end < CLOSE:
        icon = "✅" if last.result == "success" else "❌"
        banners.append(f"{icon} A run has just ended ({last.result}): {last.url}")
    if runs.is_enabled and (planned := _next_run(schedules, now)) and planned - now < CLOSE:
        banners.append(f"⏰ The next run starts soon, at about {local_time(planned)}")
    return banners, _run_rows(runs, schedules)


def _run_rows(runs: Runs, schedules: list[Schedule]) -> list[tuple[str, str]]:
    """Return the last run, the next one and the schedule, with their labels."""
    last = "none yet"
    if runs.last:
        last = f"{local_time(runs.last.end)}, {runs.last.result}: {runs.last.url}"
    rows = [("Last run", last)]
    if not runs.is_enabled:
        return [*rows, ("Next run", "none, because the workflow is disabled on GitHub")]
    if planned := _next_run(schedules, datetime.now(UTC)):
        rows.append(("Next run", f"{local_time(planned)}, or a bit later"))
    return rows + _schedule_rows(schedules)


def _schedule_rows(schedules: list[Schedule]) -> list[tuple[str, str]]:
    """Return the schedules with their label."""
    return [("Schedule", str(schedule)) for schedule in schedules] or [("Schedule", "none")]


def _schedule_here() -> str:
    """Return when this machine starts the tool."""
    path = local.active_file()
    if not path.exists():
        return "no schedule. To create one: `notion-mirror init --schedule`"
    return f"{local.start_times(path) or 'unknown start times'} ({path})"


def _next_run(schedules: Iterable[Schedule], now: datetime) -> datetime | None:
    """Return when the next run is planned, or None if a schedule is too complex to know it."""
    times = [schedule.next_run(now) for schedule in schedules]
    return min(times) if times and None not in times else None


def _label(run: Run) -> str:
    """Return what an unfinished run does."""
    return "Run in progress" if run.status == "in_progress" else "Run waiting"


def _tool_rows() -> list[tuple[str, str]]:
    """Return the releases of the tool, and the settings that were changed."""
    rows = [("Installed", tool_version())]
    if last := last_tool_version():
        rows.append(("Last change by", last))
    settings = {path: values for path, values in changed_settings().items() if path != "exclude"}
    for path, (value, default) in settings.items():
        rows.append(("Setting", f"{path} = {_value(value)} (default: {_value(default)})"))
    return rows


def _value(value: Any) -> str:
    """Return the value of a setting. A list is too long for an overview."""
    return f"list of {len(value)}" if isinstance(value, list) else repr(value)


def _roots(state: dict[str, StateItem]) -> list[str]:
    """Return the paths of the items at the top of the mirror."""
    return sorted(item.path for item in state.values() if item.parent not in state) or ["nothing"]


def _lines(rows: Iterable[tuple[str, str]]) -> Iterator[str]:
    """Yield the rows as lines, with their labels aligned."""
    rows = list(rows)
    width = max(len(label) for label, _ in rows) + 2
    for label, value in rows:
        yield f"{label + ':':{width}}{value}"


def _print_section(title: str, lines: Iterable[str]) -> None:
    """Print a title and the lines below it."""
    print(title)
    for line in lines:
        print(f"  {line}")
    print()


def local_time(time: datetime) -> str:
    """Return a time in the time zone of this machine."""
    return time.astimezone().strftime("%Y-%m-%d %H:%M %Z")
