"""Creation of a data repo, with fake `gh` and `uv` programs."""

import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from conftest import WORKSPACE, in_block, in_page, rich_text

from notion_mirror.cli import run
from notion_mirror.runners.github import GitHubError

GH = """
import json, os, subprocess, sys
from pathlib import Path
github = Path(os.environ["FAKE_GITHUB"])
data = json.loads((github / "data.json").read_text())
command = sys.argv[1:3]
if command == ["auth", "status"] and not data["logged_in"]:
    sys.exit("You are not logged into any GitHub hosts.")
if command == ["repo", "create"]:
    name = f"ppo/{sys.argv[3]}"
    assert "--private" in sys.argv
    subprocess.run(["git", "init", "--bare", "--quiet", github / f"{name}.git"], check=True)
    subprocess.run(["git", "remote", "add", "origin", f"https://github.com/{name}.git"], check=True)
    subprocess.run(["git", "push", "--quiet", "--set-upstream", "origin", "HEAD"], check=True)
if command == ["repo", "view"]:
    print(data["visibility"])
if command == ["secret", "list"]:
    print("\\n".join(data["secrets"]))
if command == ["secret", "set"]:
    data["secrets"][sys.argv[3]] = sys.stdin.read()
    (github / "data.json").write_text(json.dumps(data))
"""
UV = """
from pathlib import Path
Path("uv.lock").touch()
"""

SETUP = [
    ".github/dependabot.yml",
    ".github/workflows/notion-mirror.yaml",
    ".gitignore",
    "files/.gitkeep",
    "pages/.gitkeep",
    "pyproject.toml",
    "uv.lock",
]


class FakeGitHub:
    """Repos in a folder instead of on GitHub, and the answers of `gh`."""

    def __init__(self, folder: Path) -> None:
        """Start without repos."""
        self.folder = folder
        self.set(logged_in=True, visibility="PRIVATE", secrets={})

    @property
    def data(self) -> dict:
        """Return what the fake `gh` knows."""
        return json.loads((self.folder / "data.json").read_text())

    def set(self, **values: object) -> None:
        """Change what the fake `gh` knows."""
        path = self.folder / "data.json"
        data = json.loads(path.read_text()) if path.exists() else {}
        path.write_text(json.dumps(data | values))

    def git(self, name: str, *arguments: str) -> list[str]:
        """Return the output lines of a Git command in a repo on the fake GitHub."""
        command = ["git", "-C", str(self.folder / "ppo" / f"{name}.git"), *arguments]
        return subprocess.run(command, capture_output=True, text=True).stdout.splitlines()


@pytest.fixture
def github(tmp_path_factory, monkeypatch) -> FakeGitHub:
    """Put the fake programs first in `PATH`, and make Git use the fake GitHub."""
    programs = tmp_path_factory.mktemp("programs")
    for name, code in (("gh", GH), ("uv", UV)):
        (programs / name).write_text(f"#!{sys.executable}\n{code}")
        (programs / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{programs}{os.pathsep}{os.environ['PATH']}")
    folder = tmp_path_factory.mktemp("github")
    monkeypatch.setenv("FAKE_GITHUB", str(folder))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{folder}/.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "https://github.com/")
    return FakeGitHub(folder)


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch) -> Path:
    """Start in a new folder that isn't a Git repo."""
    path = tmp_path / "Notion"
    path.mkdir()
    monkeypatch.chdir(path)
    return path


@pytest.fixture
def answers(monkeypatch) -> list[str]:
    """The answers of the user, in order. The first one is the token."""
    values = ["secret", "y", ""]
    monkeypatch.setattr("builtins.input", lambda question: values.pop(0))
    monkeypatch.setattr("getpass.getpass", lambda question: values.pop(0))
    return values


@pytest.fixture
def workspace(notion):
    """A page at the top with a sub-page. Search returns both."""
    properties = {"Name": {"id": "title", "type": "title", "title": rich_text("Projects")}}
    notion.page(1, WORKSPACE, search=True, properties=properties)
    notion.page(2, in_page(1), search=True)
    return notion


def test_empty_folder(workspace, github, answers, capsys):
    """Everything is created, committed and pushed. The token is only stored on GitHub."""
    assert run(["init"]) == 0
    assert answers == []
    assert github.git("Notion", "ls-tree", "-r", "--name-only", "main") == SETUP
    assert github.git("Notion", "log", "--format=%s", "main") == ["Set up Notion mirror 0.1.0"]
    assert github.data["secrets"] == {"NOTION_TOKEN": "secret"}
    assert not Path(".env").exists()
    assert "github.com/ppo/notion-mirror" in Path("pyproject.toml").read_text()
    output = capsys.readouterr().out
    assert "- Projects\n" in output
    assert "Page 2" not in output
    assert "https://github.com/ppo/Notion\n" in output


def test_again(workspace, github, answers):
    """A second time, there's nothing to ask and nothing to change."""
    run(["init"])
    assert run(["init"]) == 0
    assert len(github.git("Notion", "log", "--format=%s", "main")) == 1


def test_after_a_problem(workspace, github, answers, monkeypatch, capsys):
    """What's missing is done the next time, and nothing twice."""
    with monkeypatch.context() as patch:

        def fail(*arguments: str) -> None:
            """Fail like `gh` without network."""
            raise GitHubError("no network")

        patch.setattr("notion_mirror.runners.github.store_token", fail)
        assert run(["init"]) == 1
    assert "no network" in capsys.readouterr().err
    answers += ["secret", "y"]
    assert run(["init"]) == 0
    assert answers == []
    assert "Created" not in capsys.readouterr().out
    assert github.data["secrets"] == {"NOTION_TOKEN": "secret"}
    assert len(github.git("Notion", "log", "--format=%s", "main")) == 1


def test_existing_files_are_kept(workspace, github, answers):
    """A file of the user stays as it is. Other files aren't committed."""
    Path("pyproject.toml").write_text("mine")
    Path("notes.txt").write_text("mine")
    assert run(["init"]) == 0
    assert Path("pyproject.toml").read_text() == "mine"
    assert github.git("Notion", "ls-tree", "-r", "--name-only", "main") == SETUP


def test_other_name(workspace, github, answers):
    """The user can choose the name of the repo on GitHub."""
    answers[2] = "notes"
    assert run(["init"]) == 0
    assert github.data["secrets"]
    assert github.git("notes", "log", "--format=%s", "main")


def test_not_logged_in(workspace, github, answers, capsys):
    """Without access to GitHub, nothing is asked and nothing is created."""
    github.set(logged_in=False)
    assert run(["init"]) == 1
    assert "not logged into" in capsys.readouterr().err
    assert len(answers) == 3
    assert not list(Path().iterdir())


def test_missing_program(github, monkeypatch, capsys):
    """If a program is missing, the message says how to install it."""
    monkeypatch.setenv("PATH", "")
    assert run(["init"]) == 1
    assert "`git` is missing. To install it: https://" in capsys.readouterr().err


def test_wrong_token(http, github, answers, capsys):
    """If Notion refuses the token, nothing is created."""
    http.route().mock(return_value=httpx.Response(401, json={}))
    assert run(["init"]) == 1
    assert "refused the token" in capsys.readouterr().err
    assert not list(Path().iterdir())


def test_nothing_shared(notion, github, answers, capsys):
    """Without any page, the message says what to do in Notion."""
    assert run(["init"]) == 1
    assert "give your integration access" in capsys.readouterr().err


def test_only_a_sub_page_is_shared(notion, github, answers, capsys):
    """If no page is at the top of the workspace, the highest ones are shown."""
    notion.page(2, in_page(1), search=True)
    notion.page(3, in_page(2), search=True)
    assert run(["init"]) == 0
    output = capsys.readouterr().out
    assert "- Page 2\n" in output
    assert "Page 3" not in output


def test_sub_page_in_a_block(notion, github, answers, capsys):
    """A page in a column or a toggle isn't at the top, unless this block isn't shared."""
    notion.page(2, in_page(1), search=True)
    notion.block(10, "column", in_page(2))
    notion.page(3, in_block(10), search=True)
    notion.page(4, in_block(11), search=True)
    assert run(["init"]) == 0
    output = capsys.readouterr().out
    assert "- Page 2\n- Page 4\n" in output
    assert "Page 3" not in output


def test_wrong_pages(workspace, github, answers, capsys):
    """If the user says no, nothing is created."""
    answers[1] = ""
    assert run(["init"]) == 1
    assert "nothing created" in capsys.readouterr().err
    assert not list(Path().iterdir())


@pytest.mark.parametrize(("answer", "code"), [("y", 0), ("", 1)])
def test_public_repo(workspace, github, answers, capsys, answer, code):
    """The user can mirror to a public repo, after a warning. Without a clear yes, it stops."""
    subprocess.run(["git", "init", "--quiet", "--initial-branch=main"], check=True)
    url = "https://github.com/ppo/Notion.git"
    subprocess.run(["git", "remote", "add", "origin", url], check=True)
    bare = github.folder / "ppo" / "Notion.git"
    subprocess.run(["git", "init", "--bare", "--quiet", bare], check=True)
    github.set(visibility="PUBLIC")
    answers[:] = [answer, "secret", "y"]
    assert run(["init"]) == code
    assert "ppo/Notion isn't private" in capsys.readouterr().out
    assert bool(github.data["secrets"]) == (code == 0)
    assert bool(github.git("Notion", "ls-tree", "-r", "--name-only", "main")) == (code == 0)
    assert Path("pyproject.toml").exists() == (code == 0)
