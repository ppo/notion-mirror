"""Command line of the tool."""

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from notion_mirror.export import Options, RenderError, Summary, update
from notion_mirror.notion.client import FatalNotionError, NotionError
from notion_mirror.notion.ids import parse_id
from notion_mirror.prompt import confirm
from notion_mirror.repo import git
from notion_mirror.repo.cache import LockError, load_last_full_update
from notion_mirror.repo.git import GitError
from notion_mirror.repo.init import RUNNERS, InitError, init
from notion_mirror.repo.quarantine import QUARANTINE_DIR
from notion_mirror.repo.state import StateError
from notion_mirror.runners import github
from notion_mirror.runners.github import GitHubError
from notion_mirror.runners.local import ScheduleError
from notion_mirror.settings import SettingsError
from notion_mirror.status import local_time, show_runs, show_status
from notion_mirror.wipe import wipe

COMMANDS = ("init", "update", "status", "cron", "wipe")
DEFAULT_COMMAND = "update"

EXIT_OK = 0
EXIT_ERRORS = 1
EXIT_RUNNING = 4  # Only for `cron`.

log = logging.getLogger(__name__)

# Errors with a clear message for the user. Any other one is a bug.
EXPECTED_ERRORS = (
    FatalNotionError,
    GitError,
    GitHubError,
    InitError,
    LockError,
    NotionError,
    RenderError,
    ScheduleError,
    SettingsError,
    StateError,
)


def main() -> None:
    """Entry point of the `notion-mirror` command."""
    sys.exit(run(sys.argv[1:]))


def run(arguments: Sequence[str]) -> int:
    """Run a command and return its exit code."""
    options = _parse(arguments or github.arguments_from_form())
    logging.basicConfig(format="%(message)s", level=logging.WARNING)
    try:
        return _run_command(options)
    except EXPECTED_ERRORS as error:
        print(f"Error: {error}", file=sys.stderr)
        github.add_to_summary(f"{options.command.capitalize()} Failed", error=str(error))
        github.set_outputs(status="errors")
    except KeyboardInterrupt:
        print("\nInterrupted", file=sys.stderr)
    return EXIT_ERRORS


def _run_command(options: argparse.Namespace) -> int:
    """Run the command here or on GitHub, and return its exit code."""
    match options.command:
        case "init":
            init(options.runner, with_schedule=options.schedule)
            return EXIT_OK
        case "status":
            show_status()
            return EXIT_OK
        case "cron":
            return EXIT_RUNNING if show_runs() else EXIT_OK
        case "wipe" if not github.is_running() and not _confirm_wipe():
            print("Stopped, nothing changed", file=sys.stderr)
            return EXIT_ERRORS
    if github.is_runner() and not github.is_running():
        return _start_on_github(options)
    if options.command == "wipe":
        return _wipe()
    if options.verbose:
        logging.getLogger("notion_mirror").setLevel(logging.INFO)
    return _update(options)


def _parse(arguments: Sequence[str]) -> argparse.Namespace:
    """Parse the arguments. Without a command, `update` is the default."""
    parser = argparse.ArgumentParser(
        prog="notion-mirror", description="Mirror Notion content to files in a Git repo."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    init_ = commands.add_parser("init", help="create a data repo in this folder, or complete it")
    init_.add_argument(
        "--runner",
        choices=RUNNERS,
        help="where the tool runs (default: `github`, or what the data repo already has)",
    )
    init_.add_argument(
        "--schedule",
        action="store_true",
        help="also create a file that makes this machine start the updates",
    )
    update = commands.add_parser("update", help="update the mirror (default command)")
    update.add_argument("-v", "--verbose", action="store_true", help="show each item and retry")
    update.add_argument(
        "--auto",
        action="store_true",
        help="update everything, but only if the last full update is about a day old",
    )
    update.add_argument(
        "--dry-run",
        action="store_true",
        help="read Notion and show what would change, without changing the mirror",
    )
    update.add_argument(
        "--render-only",
        action="store_true",
        help="write the files again from what was read before, without calling Notion",
    )
    update.add_argument(
        "--force-delete",
        action="store_true",
        help="delete also when more items are gone than `deletion.max_items`",
    )
    update.add_argument(
        "pages",
        metavar="PAGE",
        nargs="*",
        type=_page_id,
        help="ID or URL of a page or database to update, with everything below it"
        " (default: everything)",
    )
    commands.add_parser("status", help="show an overview of the data repo")
    commands.add_parser(
        "cron", help="show the runs on GitHub (exit code 4 if one is in progress or waiting)"
    )
    commands.add_parser("wipe", help="delete the whole mirror, so that the next run starts anew")
    if not arguments or arguments[0] not in (*COMMANDS, "-h", "--help"):
        arguments = [DEFAULT_COMMAND, *arguments]
    options = parser.parse_args(arguments)
    if options.command == "update" and options.render_only and options.force_delete:
        update.error("--render-only can't be combined with --force-delete: it deletes nothing")
    if options.command == "update" and options.auto and (options.pages or options.render_only):
        update.error("--auto can't be combined with PAGE or --render-only: it updates everything")
    return options


def _page_id(value: str) -> str:
    """Return the ID in a `PAGE` argument. argparse shows the error."""
    if item_id := parse_id(value):
        return item_id
    raise argparse.ArgumentTypeError(f"no Notion ID in “{value}”")


def _start_on_github(arguments: argparse.Namespace) -> int:
    """Start the run on GitHub, because that's where this data repo is updated."""
    if git.unpushed():
        log.warning("⚠️ GitHub doesn't see your local changes: commit and push them first")
    options = vars(arguments)
    if arguments.command == DEFAULT_COMMAND:
        # Left out, because a workflow of an older release doesn't have this field.
        options = {name: value for name, value in options.items() if name != "command"}
    print(f"Run started on GitHub: {github.start_run(options)}")
    return EXIT_OK


def _confirm_wipe() -> bool:
    """Ask if the mirror can really be deleted."""
    place = str(Path.cwd())
    if github.is_runner():
        place = f"{github.repo_name() or 'this data repo'} on GitHub"
    print(
        f"This deletes the whole mirror in {place}. Your settings, `{QUARANTINE_DIR}/` and the"
        " history of Git stay. The next run exports everything again."
    )
    return confirm("Delete the mirror?")


def _wipe() -> int:
    """Run the `wipe` command, then say what happened."""
    unknown = wipe()
    print("Mirror deleted. The next run exports everything again.")
    if unknown:
        print(f"\n⚠️ Not from Notion, so moved to `{QUARANTINE_DIR}/`:")
        print("\n".join(f"- {path}" for path in unknown))
    github.add_to_summary(
        "Mirror Deleted", lists={"Moved to Quarantine": map(github.code, unknown)}
    )
    github.set_outputs(status="complete")
    return EXIT_OK


def _update(arguments: argparse.Namespace) -> int:
    """Run the `update` command, then print the summary."""
    options = Options(
        pages=arguments.pages,
        auto=arguments.auto,
        dry_run=arguments.dry_run,
        render_only=arguments.render_only,
        force_delete=arguments.force_delete,
    )
    if (summary := update(options)) is None:
        return _report_too_early()
    changes = [
        (name.capitalize(), path)
        for name, paths in summary.changes.by_name().items()
        for path in paths
    ]
    if options.dry_run:
        for label, path in changes:
            print(f"{label + ':':10}{path}")
        print("Dry run: nothing changed\n")
    print(summary)
    _report_to_github(summary, changes if options.dry_run else None)
    return EXIT_ERRORS if summary.reading.errors else EXIT_OK


def _report_too_early() -> int:
    """Say that `--auto` has nothing to do yet."""
    last = load_last_full_update()
    time = local_time(last) if last else "unknown"
    print(f"No update needed yet: the last full update started at {time}")
    github.add_to_summary("No Update Needed Yet", rows=[("Last full update", time)])
    github.set_outputs(status="complete")
    return EXIT_OK


def _report_to_github(summary: Summary, plan: list[tuple[str, str]] | None) -> None:
    """Give the result to GitHub. `plan` is what a dry run would change, None for a real run."""
    errors, unknown = summary.reading.errors, summary.changes.unknown
    github.add_to_summary(
        "Mirror Updated" if plan is None else "Dry Run",
        rows=summary.rows,
        lists={
            "Errors": map(github.code, errors),
            "Changes": (f"{label}: {github.code(path)}" for label, path in plan or ()),
            "Moved to Quarantine": map(github.code, unknown),
        },
    )
    counts = {name: len(paths) for name, paths in summary.changes.by_name().items()}
    github.set_outputs(status="errors" if errors else "complete", **counts)
