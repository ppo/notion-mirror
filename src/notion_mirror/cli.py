"""Command line of the tool."""

import argparse
import logging
import sys
from collections.abc import Sequence

from notion_mirror.export import RenderError, read_notion, render
from notion_mirror.notion.client import FatalNotionError, NotionError
from notion_mirror.notion.ids import parse_id
from notion_mirror.settings import SettingsError, load_settings, load_token

COMMANDS = ("update",)
DEFAULT_COMMAND = "update"

EXIT_OK = 0
EXIT_ERRORS = 1


def main() -> None:
    """Entry point of the `notion-mirror` command."""
    sys.exit(run(sys.argv[1:]))


def run(arguments: Sequence[str]) -> int:
    """Run a command and return its exit code."""
    options = _parse(arguments)
    logging.basicConfig(format="%(message)s", level=logging.WARNING)
    if options.verbose:
        logging.getLogger("notion_mirror").setLevel(logging.INFO)
    try:
        return _update(options)
    except (SettingsError, NotionError, FatalNotionError, RenderError) as error:
        print(f"Error: {error}", file=sys.stderr)
    except KeyboardInterrupt:
        print("\nInterrupted", file=sys.stderr)
    return EXIT_ERRORS


def _parse(arguments: Sequence[str]) -> argparse.Namespace:
    """Parse the arguments. Without a command, `update` is the default."""
    parser = argparse.ArgumentParser(
        prog="notion-mirror", description="Mirror Notion content to files in a Git repo."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    update = commands.add_parser("update", help="update the mirror (default command)")
    update.add_argument("-v", "--verbose", action="store_true", help="show each item and retry")
    update.add_argument(
        "--render-only",
        action="store_true",
        help="write all files again from what was read before, without calling Notion",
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
    if options.render_only and options.pages:
        update.error("--render-only renders everything: it can't be combined with PAGE")
    return options


def _page_id(value: str) -> str:
    """Return the ID in a `PAGE` argument. argparse shows the error."""
    if item_id := parse_id(value):
        return item_id
    raise argparse.ArgumentTypeError(f"no Notion ID in “{value}”")


def _update(options: argparse.Namespace) -> int:
    """Run the `update` command: read Notion, write the files, then print the summary."""
    settings = load_settings()
    if options.render_only:
        print(f"{render(settings)} files written")
        return EXIT_OK
    excluded = set()
    for value in settings["exclude"]:
        if (item_id := parse_id(str(value))) is None:
            raise SettingsError(f"`exclude`: no Notion ID in “{value}”")
        excluded.add(item_id)
    summary = read_notion(settings, load_token(), excluded, options.pages)
    render(settings)
    print(summary)
    return EXIT_ERRORS if summary.errors else EXIT_OK
