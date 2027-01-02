"""Deletion of the whole mirror."""

import json
import subprocess
from pathlib import Path

import pytest
from conftest import WORKSPACE, in_page, make_id, url

from notion_mirror.cli import run
from notion_mirror.repo.cache import lock
from notion_mirror.runners import github
from notion_mirror.runners.github import FORM_VARIABLE

HOSTED = "https://prod-files-secure.s3.us-west-2.amazonaws.com"


@pytest.fixture(autouse=True)
def mirror(notion, http):
    """A mirror with two pages and a file."""
    Path(".env").write_text("NOTION_TOKEN=secret\n")
    Path(".notion-mirror/settings.yaml").write_text("api:\n  requests_per_second: 100000\n")
    http.get(url__startswith=HOSTED).respond(content=b"png")
    image = f"![]({HOSTED}/{make_id(50)}/{make_id(51)}/a.png)"
    notion.page(1, WORKSPACE, f'<page url="{url(2)}">Two</page>', search=True)
    notion.page(2, in_page(1), image)
    assert run([]) == 0
    assert len(files("files")) == 1


@pytest.fixture
def answers(monkeypatch) -> list[str]:
    """The answers of the user, in order."""
    values: list[str] = []
    monkeypatch.setattr("builtins.input", lambda question: values.pop(0))
    return values


def files(*folders: str) -> list[str]:
    """Return the paths of all files in the given folders, except `.gitkeep`."""
    paths = [path for folder in folders for path in Path(folder).rglob("*") if path.is_file()]
    return sorted(path.as_posix() for path in paths if path.name != ".gitkeep")


def git(*arguments: str) -> list[str]:
    """Return the output lines of a Git command."""
    result = subprocess.run(["git", *arguments], capture_output=True, text=True, check=True)
    return result.stdout.splitlines()


def test_wipe(answers):
    """The mirror is empty and committed. Everything else stays."""
    answers.append("y")
    assert run(["wipe"]) == 0
    assert files("data", "files", ".notion-mirror/raw") == [
        ".notion-mirror/raw/.gitignore",
        ".notion-mirror/raw/.lock",
    ]
    assert not Path(".notion-mirror/state.json").exists()
    assert not Path("data/_emojis.tsv").exists()
    assert Path(".notion-mirror/settings.yaml").exists()
    assert Path(".env").exists()
    assert git("log", "-1", "--format=%s") == ["Notion Mirror 0.1.0: wiped"]
    assert git("ls-files") == ["data/.gitkeep", "files/.gitkeep"]
    assert git("status", "--short", "--", "data", "files") == []


def test_next_run_exports_everything(answers):
    """After a wipe, a run gives the same files as before."""
    before = {path: Path(path).read_bytes() for path in files("data", "files")}
    answers.append("yes")
    run(["wipe"])
    assert run([]) == 0
    assert {path: Path(path).read_bytes() for path in files("data", "files")} == before


def test_twice(answers):
    """If there's nothing to delete, there's no commit."""
    answers += ["y", "y"]
    run(["wipe"])
    assert run(["wipe"]) == 0
    assert len(git("log", "--format=%s")) == 2


@pytest.mark.parametrize("answer", ["", "n", "sure"])
def test_no(answers, answer, capsys):
    """Without a clear yes, nothing changes."""
    before = files("data", "files", ".notion-mirror/raw")
    answers.append(answer)
    assert run(["wipe"]) == 1
    assert "nothing changed" in capsys.readouterr().err
    assert files("data", "files", ".notion-mirror/raw") == before


def test_nobody_answers(monkeypatch):
    """In a script, the missing answer counts as no."""

    def fail(question: str) -> str:
        """Fail like `input` without a terminal."""
        raise EOFError

    monkeypatch.setattr("builtins.input", fail)
    assert run(["wipe"]) == 1
    assert Path("data/Page 1.md").exists()


def test_unknown_files_are_kept(answers, capsys):
    """Files that aren't from Notion go to the quarantine."""
    Path("data/todo.md").write_text("mine")
    answers.append("y")
    assert run(["wipe"]) == 0
    assert Path(".notion-mirror/quarantine/data/todo.md").read_text() == "mine"
    assert "- data/todo.md" in capsys.readouterr().out
    assert git("log", "-1", "--format=%s") == ["Notion Mirror 0.1.0: wiped, 1 unknown"]


def test_state_is_missing(answers, capsys):
    """Without the state, the tool can't know which files are its own."""
    Path(".notion-mirror/state.json").unlink()
    answers.append("y")
    assert run(["wipe"]) == 1
    assert "is missing" in capsys.readouterr().err
    assert Path("data/Page 1.md").exists()


def test_during_a_run(answers, capsys):
    """A run in progress must finish first."""
    answers.append("y")
    with lock():
        assert run(["wipe"]) == 1
    assert "already running" in capsys.readouterr().err
    assert Path("data/Page 1.md").exists()


@pytest.fixture
def calls(monkeypatch) -> list[tuple]:
    """Make GitHub the runner. Return the calls of `gh`."""
    github.WORKFLOW_FILE.parent.mkdir(parents=True)
    github.WORKFLOW_FILE.touch()
    git("config", "remote.origin.url", "git@github.com:ppo/notion.git")
    calls: list[tuple] = []
    monkeypatch.setattr(github, "run_gh", lambda *arguments, **_: calls.append(arguments))
    return calls


def test_start_on_github(answers, calls, capsys):
    """With GitHub as the runner, the question comes first, then GitHub does the work."""
    answers += ["n", "y"]
    assert run(["wipe"]) == 1
    assert calls == []
    assert run(["wipe"]) == 0
    arguments = "workflow run notion-mirror.yaml --repo ppo/notion --raw-field=command=wipe"
    assert calls == [tuple(arguments.split())]
    assert "ppo/notion on GitHub" in capsys.readouterr().out
    assert Path("data/Page 1.md").exists()


def test_run_on_github(answers, calls, monkeypatch, tmp_path_factory):
    """On GitHub, there's no question. The page of the run says what happened."""
    folder = tmp_path_factory.mktemp("run")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(folder / "summary.md"))
    monkeypatch.setenv("GITHUB_OUTPUT", str(folder / "outputs"))
    monkeypatch.setenv(FORM_VARIABLE, json.dumps({"command": "wipe", "dry-run": False}))
    assert run([]) == 0
    assert files("data", "files") == []
    assert (folder / "summary.md").read_text() == "## Mirror Deleted\n"
    assert (folder / "outputs").read_text() == "status=complete\n"
