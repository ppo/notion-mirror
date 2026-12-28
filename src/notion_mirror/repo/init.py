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
from notion_mirror.prompt import confirm
from notion_mirror.render.links import PAGES_DIR, UNTITLED
from notion_mirror.repo import git
from notion_mirror.repo.files import FILES_DIR
from notion_mirror.repo.state import STATE_FILE, tool_version
from notion_mirror.runners import github, local
from notion_mirror.settings import (
    ENV_FILE,
    TOKEN_NAME,
    SettingsError,
    find_token,
    has_stored_token,
    load_settings,
    store_token,
)

UV_LOCK = Path("uv.lock")
GITHUB, LOCAL = RUNNERS = ("github", "local")


class InitError(Exception):
    """The data repo can't be created."""


def init(runner: str | None = None) -> None:
    """Create a data repo in the current folder, or complete it. Never overwrite a file."""
    runner = _choose_runner(runner)
    _check_programs(runner)
    if runner == GITHUB:
        _init_for_github()
    else:
        _init_for_this_machine()


def _choose_runner(wanted: str | None) -> str:
    """Return the runner of this data repo. One that exists already keeps the one it has."""
    if github.is_runner():
        if wanted == LOCAL:
            raise InitError(
                "this data repo is updated on GitHub. To change that, delete"
                f" `{github.WORKFLOW_FILE}`"
            )
        return GITHUB
    if local.is_set_up() and wanted == GITHUB:
        raise InitError(
            "this data repo is updated on a machine. To change that, deactivate the schedule there,"
            f" and delete `{local.SCHEDULE_DIR}/`"
        )
    # A mirror without the file of a runner is updated by hand, on a machine.
    has_mirror = local.is_set_up() or STATE_FILE.exists()
    return wanted or (LOCAL if has_mirror else GITHUB)


def _init_for_github() -> None:
    """Create a data repo that GitHub updates."""
    name = github.repo_name()
    if name and github.is_public(name):
        print(f"⚠️ The repo is public: https://github.com/{name}")
        if not confirm("Are you sure you want to continue?"):
            raise InitError("stopped, nothing changed")
    token = None
    if not (name and github.has_token(name)):
        token = _ask_token()

    _create_data_repo(github.setup_files())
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


def _init_for_this_machine() -> None:
    """Create a data repo that this machine updates."""
    schedule = local.setup_files()
    is_done = find_token() and all(path.exists() for path in schedule)
    token = None if is_done else _ask_token()
    _create_data_repo(schedule)
    if token and not find_token():
        store_token(token)
        print(f"Notion token stored in `{ENV_FILE}`")
    if url := git.public_url():
        print(f"⚠️ The repo is public: {url}")
    if not git.is_ignored(ENV_FILE):
        print(f"⚠️ Add `{ENV_FILE}` to `.gitignore`: a token must never be in a commit")
    if not has_stored_token():
        print(f"⚠️ Put `{TOKEN_NAME}` in `{ENV_FILE}`: the schedule can't see your environment")
    print(
        f"\nReady: {Path.cwd()}\n"
        "- To start the first run now: `uv run notion-mirror`\n"
        f"- To change the time of the daily run: `{next(iter(schedule))}`\n"
        f"- To activate the daily run, once:\n\n{local.activation_command()}"
    )


def _create_data_repo(runner_files: dict[Path, str]) -> None:
    """Create the Git repo and the files that don't exist yet, install the tool, and commit."""
    git.create()
    paths = _create_files(runner_files)
    _run_uv("sync", "--quiet")
    git.commit_new(f"Set up Notion Mirror {tool_version()}", paths)


def _check_programs(runner: str) -> None:
    """Check first that everything needed is installed, and that `gh` is logged in."""
    for program, url in (("git", "https://git-scm.com/"), ("uv", "https://docs.astral.sh/uv/")):
        if not shutil.which(program):
            raise InitError(f"`{program}` is missing. To install it: {url}")
    if runner == GITHUB:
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
    if not confirm("Is this what you want to mirror?"):
        raise InitError(
            "stopped, nothing created. Change the access of your integration in Notion, or put"
            f" another `{TOKEN_NAME}` in `.env`. Then run `notion-mirror init` again."
        )
    return token


def _create_files(runner_files: dict[Path, str]) -> list[str]:
    """Create the files that don't exist yet. Return the paths of all files of the setup."""
    templates = files("notion_mirror").joinpath("templates")
    targets = {
        Path(".gitignore"): templates.joinpath("gitignore").read_text("utf-8"),
        Path("pyproject.toml"): templates.joinpath("pyproject.toml").read_text("utf-8"),
        **runner_files,
    }
    for path, text in targets.items():
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, "utf-8")
            print(f"Created `{path}`")
    create_folders()
    keep = [Path(folder, git.GITKEEP) for folder in (PAGES_DIR, FILES_DIR)]
    return [path.as_posix() for path in (*targets, UV_LOCK, *keep)]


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
