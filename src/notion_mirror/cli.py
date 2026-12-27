"""Command line of the tool."""

import argparse
import logging
import sys
from collections.abc import Sequence

from notion_mirror.export import Options, RenderError, Summary, update
from notion_mirror.notion.client import FatalNotionError, NotionError
from notion_mirror.notion.ids import parse_id
from notion_mirror.repo import git
from notion_mirror.repo.cache import LockError
from notion_mirror.repo.git import GitError
from notion_mirror.repo.init import InitError, init
from notion_mirror.repo.state import StateError
from notion_mirror.runners import github
from notion_mirror.runners.github import GitHubError
from notion_mirror.settings import SettingsError

COMMANDS = ("init", "update")
DEFAULT_COMMAND = "update"

EXIT_OK = 0
EXIT_ERRORS = 1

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
        if options.command == "init":
            init()
            return EXIT_OK
        if options.verbose:
            logging.getLogger("notion_mirror").setLevel(logging.INFO)
        if github.is_runner() and not github.is_running():
            return _start_on_github(options)
        return _update(options)
    except EXPECTED_ERRORS as error:
        print(f"Error: {error}", file=sys.stderr)
        github.add_to_summary("Update Failed", error=str(error))
        github.set_outputs(status="errors")
    except KeyboardInterrupt:
        print("\nInterrupted", file=sys.stderr)
    return EXIT_ERRORS


def _parse(arguments: Sequence[str]) -> argparse.Namespace:
    """Parse the arguments. Without a command, `update` is the default."""
    parser = argparse.ArgumentParser(
        prog="notion-mirror", description="Mirror Notion content to files in a Git repo."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="create a data repo in this folder, or complete it")
    update = commands.add_parser("update", help="update the mirror (default command)")
    update.add_argument("-v", "--verbose", action="store_true", help="show each item and retry")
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
    if not arguments or arguments[0] not in (*COMMANDS, "-h", "--help"):
        arguments = [DEFAULT_COMMAND, *arguments]
    options = parser.parse_args(arguments)
    if options.command == "update" and options.render_only and options.force_delete:
        update.error("--render-only can't be combined with --force-delete: it deletes nothing")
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
    options = {name: value for name, value in vars(arguments).items() if name != "command"}
    print(f"Run started on GitHub: {github.start_run(options)}")
    return EXIT_OK


def _update(arguments: argparse.Namespace) -> int:
    """Run the `update` command, then print the summary."""
    options = Options(
        pages=arguments.pages,
        dry_run=arguments.dry_run,
        render_only=arguments.render_only,
        force_delete=arguments.force_delete,
    )
    summary = update(options)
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
