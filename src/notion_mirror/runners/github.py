"""GitHub Actions as the place where the tool runs."""

import json
import os
import re
import subprocess
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

import yaml

from notion_mirror.runners.schedule import Schedule
from notion_mirror.settings import TOKEN_NAME

WORKFLOW_FILE = Path(".github/workflows/notion-mirror.yaml")
DEPENDABOT_FILE = Path(".github/dependabot.yml")
# `action.yaml` gives the values of the workflow's form in this variable.
FORM_VARIABLE = "NOTION_MIRROR_FORM"

_REMOTE_URL = re.compile(
    r"(?:https://|ssh://git@|git@)github\.com[:/](?P<name>[^/]+/[^/]+?)(\.git)?/?"
)


class GitHubError(Exception):
    """GitHub can't do what's needed."""


@dataclass(frozen=True)
class Run:
    """A run of the workflow. `end` and `result` are None as long as it isn't finished."""

    status: str  # "in_progress", "queued", "pending"…
    start: datetime
    end: datetime | None
    result: str | None  # "success", "failure", "cancelled"…
    url: str


@dataclass(frozen=True)
class Runs:
    """What GitHub knows about the runs."""

    active: list[Run]  # In progress or waiting, the oldest one first.
    last: Run | None
    is_enabled: bool  # GitHub or the user can disable a workflow: then it has no next run.


# Which runner


def is_runner() -> bool:
    """Say if GitHub runs the tool for this data repo."""
    return WORKFLOW_FILE.exists()


def setup_files() -> dict[Path, str]:
    """Return the files that `init` creates for this runner: their text by path."""
    templates = files("notion_mirror").joinpath("templates")
    return {
        WORKFLOW_FILE: templates.joinpath("workflow.yaml").read_text("utf-8"),
        DEPENDABOT_FILE: templates.joinpath("dependabot.yml").read_text("utf-8"),
    }


def is_running() -> bool:
    """Say if this is a run on GitHub."""
    return os.environ.get("GITHUB_ACTIONS") == "true"


# The form of the workflow. Each field has the name of an option of the command line.


def to_form(options: Mapping[str, Any]) -> dict[str, str]:
    """Return options as values of the form. Those that aren't used are left out."""
    form = {}
    for name, value in options.items():
        if value:
            if isinstance(value, list):
                text = " ".join(value)
            else:
                text = value if isinstance(value, str) else json.dumps(value)
            form[name.replace("_", "-")] = text
    return form


def arguments_from_form() -> list[str]:
    """Return the values of the form as arguments. A scheduled run has no form."""
    if os.environ.get("GITHUB_EVENT_NAME") == "schedule":
        return ["--auto"]
    form = json.loads(os.environ.get(FORM_VARIABLE) or "null") or {}
    command = [form.pop("command")] if form.get("command") else []
    pages = (form.pop("pages", None) or "").split()
    # The API gives texts, the page of the workflow gives booleans.
    options = [f"--{name}" for name, value in form.items() if value in (True, "true")]
    return command + options + pages


# Runs


def start_run(options: Mapping[str, Any]) -> str:
    """Start the workflow with the given options. Return the URL of its runs."""
    name = _existing_repo_name()
    url = f"https://github.com/{name}/actions/workflows/{WORKFLOW_FILE.name}"
    fields = [f"--raw-field={field}={value}" for field, value in to_form(options).items()]
    try:
        run_gh("workflow", "run", WORKFLOW_FILE.name, "--repo", name, *fields)
    except GitHubError as error:
        raise GitHubError(f"{error}\nTo start the run by hand: {url}") from error
    return url


def get_runs() -> Runs:
    """Ask GitHub for the current runs, the last one, and if there will be others."""
    path = f"repos/{_existing_repo_name()}/actions/workflows/{WORKFLOW_FILE.name}"
    fields = "status, conclusion, run_started_at, updated_at, html_url"
    answer = run_gh("api", f"{path}/runs", f"--jq=[.workflow_runs[] | {{{fields}}}]")
    runs = [_to_run(run) for run in json.loads(answer)]
    active = sorted((run for run in runs if not run.end), key=lambda run: run.start)
    last = max((run for run in runs if run.end), key=lambda run: run.end, default=None)
    state = run_gh("api", path, "--jq=.state").strip()
    return Runs(active, last, is_enabled=state == "active")


def _to_run(data: dict[str, str]) -> Run:
    """Return a run from an answer of the API."""
    is_finished = data["status"] == "completed"
    return Run(
        data["status"],
        datetime.fromisoformat(data["run_started_at"]),
        # The API has no field for the end. A finished run doesn't change anymore.
        datetime.fromisoformat(data["updated_at"]) if is_finished else None,
        data["conclusion"],
        data["html_url"],
    )


def schedules() -> list[Schedule]:
    """Return when GitHub starts the workflow, from its file."""
    try:
        workflow = yaml.safe_load(WORKFLOW_FILE.read_text("utf-8"))
        # YAML reads the key `on` as a boolean, unless it has quotes.
        triggers = workflow.get(True) or workflow["on"]
        lines = triggers.get("schedule") or []
        return [Schedule(line["cron"], line.get("timezone", "UTC")) for line in lines]
    except (AttributeError, KeyError, TypeError, yaml.YAMLError) as error:
        raise GitHubError(f"`{WORKFLOW_FILE}` isn't a valid workflow: {error!r}") from error


def add_to_summary(
    title: str,
    *,
    error: str = "",
    rows: Iterable[tuple[str, object]] = (),
    lists: Mapping[str, Iterable[str]] | None = None,
) -> None:
    """Show the result on the page of the run, as Markdown. Does nothing elsewhere than on GitHub.

    The lists have a title each, and contain Markdown. Those that are empty are left out.
    """
    if not (path := os.environ.get("GITHUB_STEP_SUMMARY")):
        return
    parts = [f"## {title}"]
    if error:
        fence = _fence(error, 3)
        parts.append(f"{fence}\n{error}\n{fence}")
    if table := [f"| {label} | {value} |" for label, value in rows]:
        parts.append("\n".join(["| Item | Result |", "| --- | --- |", *table]))
    for name, items in (lists or {}).items():
        if lines := [f"- {item}" for item in items]:
            parts += [f"### {name}", "\n".join(lines)]
    with Path(path).open("a", encoding="utf-8") as file:
        file.write("\n\n".join(parts) + "\n")


def code(text: str) -> str:
    """Return a text as a Markdown code span, whatever it contains."""
    text = text.replace("\n", " ")
    fence = _fence(text, 1)
    space = " " if "`" in text else ""
    return f"{fence}{space}{text}{space}{fence}"


def _fence(text: str, minimum: int) -> str:
    """Return more backticks than the text has in a row, so that it can't end the code."""
    return "`" * max(minimum, *(len(run) + 1 for run in re.findall("`+", text)), 0)


def set_outputs(**values: object) -> None:
    """Give the outputs of `action.yaml` their values. Does nothing elsewhere than on GitHub."""
    if path := os.environ.get("GITHUB_OUTPUT"):
        with Path(path).open("a", encoding="utf-8") as file:
            file.writelines(f"{name}={value}\n" for name, value in values.items())


# The repo


def repo_name() -> str | None:
    """Return the `<owner>/<name>` of the data repo on GitHub, or None if it has no remote."""
    result = subprocess.run(
        ["git", "config", "--get", "remote.origin.url"], capture_output=True, text=True
    )
    if not (url := result.stdout.strip()):
        return None
    if match := _REMOTE_URL.fullmatch(url):
        return match["name"]
    raise GitHubError(f"the remote `origin` isn't on GitHub: {url}")


def _existing_repo_name() -> str:
    """Return the `<owner>/<name>` of the data repo, which must be on GitHub."""
    if name := repo_name():
        return name
    raise GitHubError("this data repo isn't on GitHub yet: run `notion-mirror init`")


def create_repo(name: str) -> None:
    """Create a private repo, make it the remote `origin`, and push the current branch."""
    run_gh("repo", "create", name, "--private", "--source=.", "--remote=origin", "--push")


def is_public(name: str) -> bool:
    """Say if anyone can see a repo."""
    result = run_gh("repo", "view", name, "--json=visibility", "--jq=.visibility")
    return result.strip() == "PUBLIC"


def has_token(name: str) -> bool:
    """Say if the Notion token is stored on GitHub."""
    secrets = run_gh("secret", "list", "--repo", name, "--json=name", "--jq=.[].name")
    return TOKEN_NAME in secrets.split()


def store_token(name: str, token: str) -> None:
    """Store the Notion token on GitHub, as a secret."""
    run_gh("secret", "set", TOKEN_NAME, "--repo", name, text=token)


def run_gh(*arguments: str, text: str = "") -> str:
    """Run a command of GitHub's CLI and return its output. `text` goes to its input."""
    try:
        result = subprocess.run(["gh", *arguments], input=text, capture_output=True, text=True)
    except FileNotFoundError as error:
        raise GitHubError("`gh` is missing. To install it: https://cli.github.com/") from error
    if result.returncode:
        message = result.stderr.strip() or result.stdout.strip()
        raise GitHubError(f"`gh {arguments[0]}` failed:\n{message}")
    return result.stdout
