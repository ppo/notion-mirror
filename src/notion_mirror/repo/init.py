"""Creation of a data repo."""

import getpass
import shutil
import subprocess
import tomllib
from importlib.resources import files
from pathlib import Path

from notion_mirror.export import create_folders
from notion_mirror.notion.client import NotionClient
from notion_mirror.notion.fetch import title_of
from notion_mirror.notion.tree import shared_tops
from notion_mirror.prompt import confirm
from notion_mirror.render.links import DATA_DIR, UNTITLED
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

PYPROJECT = Path("pyproject.toml")
UV_LOCK = Path("uv.lock")
CLAUDE_MD = Path("CLAUDE.md")
PACKAGE = "notion-mirror"
GITHUB, LOCAL = RUNNERS = ("github", "local")


class InitError(Exception):
    """The data repo can't be created."""


def init(runner: str | None = None, with_schedule: bool = False) -> None:
    """Create a data repo in the current folder, or complete it. Never overwrite a file."""
    runner = _choose_runner(runner)
    _check_programs(runner)
    _check_project()
    if runner == GITHUB:
        place = _init_for_github()
        hints = [
            f"The mirror is updated every night. To change the time: `{github.WORKFLOW_FILE}`",
            "To start the first run now: `uv run notion-mirror`",
            "To get an email when a run fails: https://github.com/settings/notifications",
        ]
    else:
        place = _init_for_this_machine()
        hints = ["To start the first run now: `uv run notion-mirror`"]
        if not with_schedule and not local.active_file().exists():
            command = "uv run notion-mirror init --schedule"
            hints.append(f"Nothing starts by itself. To create a schedule: `{command}`")
    if with_schedule:
        _create_schedule()
        hints.append(f"To activate the schedule, once:\n\n{local.activation_command()}")
    print("\n- ".join([f"\nReady: {place}", *hints]))


def _choose_runner(wanted: str | None) -> str:
    """Return the runner of this data repo. One that exists already keeps the one it has."""
    if github.is_runner():
        if wanted == LOCAL:
            raise InitError(
                "this data repo is updated on GitHub. To change that, delete"
                f" `{github.WORKFLOW_FILE}`"
            )
        return GITHUB
    return wanted or (LOCAL if _is_data_repo() else GITHUB)


def _is_data_repo() -> bool:
    """Say if this folder has a mirror, or a project with the tool."""
    if STATE_FILE.exists():
        return True
    return _has_tool()


def _has_tool() -> bool:
    """Say if this folder is a Python project with the tool."""
    return PYPROJECT.exists() and PACKAGE in PYPROJECT.read_text("utf-8")


def _init_for_github() -> str:
    """Create a data repo that GitHub updates. Return its URL."""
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
    return f"https://github.com/{name}"


def _init_for_this_machine() -> str:
    """Create a data repo that this machine updates. Return its path."""
    token = None if _is_data_repo() and find_token() else _ask_token()
    _create_data_repo({})
    if token and not find_token():
        store_token(token)
        print(f"Notion token stored in `{ENV_FILE}`")
    if url := git.public_url():
        print(f"⚠️ The repo is public: {url}")
    if not git.is_ignored(ENV_FILE):
        print(f"⚠️ Add `{ENV_FILE}` to `.gitignore`: a token must never be in a commit")
    if not has_stored_token():
        print(f"⚠️ Put `{TOKEN_NAME}` in `{ENV_FILE}`: the schedule can't see your environment")
    return str(Path.cwd())


def _create_schedule() -> None:
    """Create the file that makes this machine start the tool. Only the user can activate it."""
    path = local.schedule_file()
    if path.exists():
        print(f"⚠️ `{path}` already exists: check it before you activate it")
    else:
        path.write_text(local.schedule_text(), "utf-8")
        print(f"Created `{path}`")
    if not git.is_ignored(path):
        print(f"⚠️ Add `/{path}` to `.gitignore`: it's only valid for this machine")


def _create_data_repo(runner_files: dict[Path, str]) -> None:
    """Create the Git repo and the files that don't exist yet, install the tool, and commit."""
    git.create()
    paths = _create_files(runner_files)
    changed = [] if _has_tool() else _add_tool()
    _run_uv("sync", "--quiet")
    git.commit_new(f"Set up Notion Mirror {tool_version()}", paths, changed)


def _check_programs(runner: str) -> None:
    """Check first that everything needed is installed, and that `gh` is logged in."""
    for program, url in (("git", "https://git-scm.com/"), ("uv", "https://docs.astral.sh/uv/")):
        if not shutil.which(program):
            raise InitError(f"`{program}` is missing. To install it: {url}")
    if runner == GITHUB:
        github.run_gh("auth", "status")


def _check_project() -> None:
    """Refuse to add the tool to a project with uncommitted changes: they would be committed too."""
    if not PYPROJECT.exists():
        return
    committed = git.committed_text(str(PYPROJECT))
    is_added = committed is not None and PACKAGE not in committed
    if (is_added or not _has_tool()) and not git.is_clean(str(PYPROJECT), str(UV_LOCK)):
        raise InitError(
            f"commit your changes in `{PYPROJECT}` and `{UV_LOCK}` first. `init` adds Notion"
            " Mirror to them and commits the result."
        )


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
    explanation = _template("explanation-for-ai.md")
    targets = {
        Path(".gitignore"): _template("gitignore"),
        PYPROJECT: _template(PYPROJECT.name),
        CLAUDE_MD: explanation,
        **runner_files,
    }
    for path, text in targets.items():
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, "utf-8")
            print(f"Created `{path}`")
    if (text := CLAUDE_MD.read_text("utf-8")) != explanation:
        del targets[CLAUDE_MD]  # It's a file of the user.
        if f"/{FILES_DIR}/" not in text:
            print(
                f"⚠️ Add this to `{CLAUDE_MD}`, so that AI understands the mirror:\n\n{explanation}"
            )
    create_folders()
    keep = [Path(folder, git.GITKEEP) for folder in (DATA_DIR, FILES_DIR)]
    return [path.as_posix() for path in (*targets, UV_LOCK, *keep)]


def _add_tool() -> list[str]:
    """Add the tool to the Python project that exists already. Return the changed files."""
    source = tomllib.loads(_template(PYPROJECT.name))["tool"]["uv"]["sources"][PACKAGE]["git"]
    _run_uv("add", "--quiet", f"{PACKAGE} @ git+{source}")
    print(f"Added Notion Mirror to `{PYPROJECT}`")
    return [str(PYPROJECT), str(UV_LOCK)]


def _template(name: str) -> str:
    """Return the text of a template."""
    return files("notion_mirror").joinpath("templates", name).read_text("utf-8")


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
