"""Creation of a data repo."""

import getpass
import shutil
import subprocess
from importlib.resources import files
from pathlib import Path

from notion_mirror.export import create_folders
from notion_mirror.notion.client import NotionClient
from notion_mirror.notion.fetch import title_of
from notion_mirror.notion.tree import shared_tops
from notion_mirror.render.links import PAGES_DIR, UNTITLED
from notion_mirror.repo import git
from notion_mirror.repo.files import FILES_DIR
from notion_mirror.repo.state import tool_version
from notion_mirror.runners import github
from notion_mirror.settings import (
    TOKEN_NAME,
    SettingsError,
    find_token,
    load_settings,
)

# Template → file in the data repo.
TEMPLATES = {"gitignore": Path(".gitignore"), "pyproject.toml": Path("pyproject.toml")}
UV_LOCK = Path("uv.lock")


class InitError(Exception):
    """The data repo can't be created."""


def init() -> None:
    """Create a data repo in the current folder, or complete it. Never overwrite a file."""
    _check_programs()
    name = github.repo_name()
    if name and not github.is_private(name):
        print(f"⚠️ {name} isn't private on GitHub: other people can read what you mirror")
        if not _confirm("Are you sure you want to continue?"):
            raise InitError("stopped, nothing changed")
    token = None
    if not (name and github.has_token(name)):
        token = _ask_token()

    git.create()
    paths = _create_files()
    _run_uv("sync", "--quiet")
    git.commit_new(f"Set up Notion mirror {tool_version()}", paths)

    if name:
        git.push_branch()
    else:
        name = _create_github_repo()
    if token:
        github.store_token(name, token)
        print(f"Notion token stored on GitHub, as the secret `{TOKEN_NAME}`")
    print(
        f"\nReady: https://github.com/{name}\n"
        f"- The mirror is updated every night. To change the time: `{github.WORKFLOW_FILE}`\n"
        "- To start the first run now: `uv run notion-mirror`\n"
        "- To get an email when a run fails: https://github.com/settings/notifications"
    )


def _check_programs() -> None:
    """Check first that everything needed is installed, and that `gh` is logged in."""
    for program, url in (("git", "https://git-scm.com/"), ("uv", "https://docs.astral.sh/uv/")):
        if not shutil.which(program):
            raise InitError(f"`{program}` is missing. To install it: {url}")
    github.run_gh("auth", "status")


def _ask_token() -> str:
    """Return the Notion token, once the user has confirmed what it gives access to."""
    token = find_token()
    if token:
        print(f"Notion token: `{TOKEN_NAME}` from `.env` or the environment")
    else:
        token = getpass.getpass("Notion token (hidden): ").strip()
    if not token:
        raise SettingsError("no Notion token")
    client = NotionClient(token, load_settings()["api"]["requests_per_second"])
    print("Asking Notion what this token can read…")
    titles = sorted(title_of(item) or UNTITLED for item in shared_tops(client))
    if not titles:
        raise InitError(
            "this token can't read any page. In Notion, give your integration access to the pages"
            " to mirror, then run `notion-mirror init` again."
        )
    print("Pages and databases at the top, mirrored with everything below them:")
    for title in titles:
        print(f"- {title}")
    if not _confirm("Is this what you want to mirror?"):
        raise InitError(
            "stopped, nothing created. Change the access of your integration in Notion, or put"
            f" another `{TOKEN_NAME}` in `.env`. Then run `notion-mirror init` again."
        )
    return token


def _confirm(question: str) -> bool:
    """Ask a question. Only a clear yes counts as yes."""
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def _create_files() -> list[str]:
    """Create the files that don't exist yet. Return the paths of all files of the setup."""
    templates = files("notion_mirror").joinpath("templates")
    targets = TEMPLATES | github.TEMPLATES
    for template, path in targets.items():
        if not path.exists():
            text = templates.joinpath(template).read_text("utf-8")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, "utf-8")
            print(f"Created `{path}`")
    create_folders()
    keep = [Path(folder, git.GITKEEP) for folder in (PAGES_DIR, FILES_DIR)]
    return [path.as_posix() for path in (*targets.values(), UV_LOCK, *keep)]


def _create_github_repo() -> str | None:
    """Create a private repo on GitHub, with the name that the user wants, and push."""
    default = Path.cwd().name
    question = f"Name of the private GitHub repo to create (Ctrl-C to stop) [{default}]: "
    github.create_repo(input(question).strip() or default)
    return github.repo_name()


def _run_uv(*arguments: str) -> None:
    """Run a uv command."""
    result = subprocess.run(["uv", *arguments], capture_output=True, text=True)
    if result.returncode:
        raise InitError(f"`uv {arguments[0]}` failed:\n{result.stderr.strip()}")
