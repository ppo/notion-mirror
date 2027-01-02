"""Creation of a data repo, with fake `gh` and `uv` programs."""

import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from conftest import WORKSPACE, in_block, in_page, rich_text

from notion_mirror.cli import run
from notion_mirror.runners import local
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
import sys
from pathlib import Path
Path("uv.lock").touch()
if sys.argv[1] == "add":
    with Path("pyproject.toml").open("a") as file:
        file.write(f"dependencies = ['{sys.argv[-1]}']")
"""

SETUP = [
    ".github/dependabot.yml",
    ".github/workflows/notion-mirror.yaml",
    ".gitignore",
    "CLAUDE.md",
    "data/.gitkeep",
    "files/.gitkeep",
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
    assert github.git("Notion", "log", "--format=%s", "main") == ["Set up Notion Mirror 0.1.0"]
    assert github.data["secrets"] == {"NOTION_TOKEN": "secret"}
    assert not Path(".env").exists()
    assert "github.com/ppo/notion-mirror" in Path("pyproject.toml").read_text()
    output = capsys.readouterr().out
    assert "- Projects\n" in output
    assert "Page 2" not in output
    assert "https://github.com/ppo/Notion\n" in output


def test_again(workspace, github, answers, capsys):
    """A second time, there's nothing to ask and nothing to change. A private repo is no problem."""
    run(["init"])
    assert run(["init"]) == 0
    assert len(github.git("Notion", "log", "--format=%s", "main")) == 1
    assert "⚠️" not in capsys.readouterr().out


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
    Path(".gitignore").write_text("mine")
    Path("notes.txt").write_text("mine")
    assert run(["init"]) == 0
    assert Path(".gitignore").read_text() == "mine"
    assert github.git("Notion", "ls-tree", "-r", "--name-only", "main") == SETUP


@pytest.mark.parametrize(("text", "is_printed"), [("mine", True), ("mine, see /files/", False)])
def test_existing_explanation(workspace, github, answers, capsys, text, is_printed):
    """The `CLAUDE.md` of the user stays as it is. The text to add is printed if it's missing."""
    Path("CLAUDE.md").write_text(text)
    assert run(["init"]) == 0
    assert Path("CLAUDE.md").read_text() == text
    assert "CLAUDE.md" not in github.git("Notion", "ls-tree", "-r", "--name-only", "main")
    output = capsys.readouterr().out
    assert ("⚠️ Add this to `CLAUDE.md`" in output) == is_printed
    assert ("_notion.id" in output) == is_printed


def commit_project(text: str) -> None:
    """Make the current folder a Git repo with a Python project."""
    subprocess.run(["git", "init", "--quiet", "--initial-branch=main"], check=True)
    Path("pyproject.toml").write_text(text)
    subprocess.run(["git", "add", "pyproject.toml"], check=True)
    subprocess.run(["git", "commit", "--quiet", "-m", "Mine"], check=True)


def test_existing_project(workspace, github, answers, capsys):
    """The tool is added to the project of the user, and committed for the runs on GitHub."""
    commit_project("[project]\n")
    Path("notes.txt").write_text("mine")
    assert run(["init"]) == 0
    text = "\n".join(github.git("Notion", "show", "main:pyproject.toml"))
    source = "https://github.com/ppo/notion-mirror"
    assert text == f"[project]\ndependencies = ['notion-mirror @ git+{source}']"
    assert github.git("Notion", "ls-tree", "-r", "--name-only", "main") == SETUP
    assert "Added Notion Mirror to `pyproject.toml`\n" in capsys.readouterr().out
    assert git_status() == "?? notes.txt\n"


def test_existing_project_with_the_tool(workspace, github, answers):
    """Nothing is added twice, and the changes of the user aren't committed."""
    commit_project("notion-mirror\n")
    Path("pyproject.toml").write_text("notion-mirror\nchanged\n")
    assert run(["init", "--runner", "github"]) == 0
    assert github.git("Notion", "show", "main:pyproject.toml") == ["notion-mirror"]
    assert git_status() == " M pyproject.toml\n"


@pytest.mark.parametrize("text", ["changed\n", "changed\nnotion-mirror\n"])
def test_existing_project_with_changes(workspace, github, answers, capsys, text):
    """The user must commit first, also if only the tool isn't committed yet."""
    commit_project("mine\n")
    Path("pyproject.toml").write_text(text)
    assert run(["init"]) == 1
    assert "commit your changes in `pyproject.toml`" in capsys.readouterr().err
    assert Path("pyproject.toml").read_text() == text
    assert not Path("CLAUDE.md").exists()


def test_existing_project_without_git(workspace, github, answers, capsys):
    """A project that isn't in Git must be committed first too."""
    Path("pyproject.toml").write_text("mine\n")
    assert run(["init"]) == 1
    assert "commit your changes" in capsys.readouterr().err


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
    assert "⚠️ The repo is public: https://github.com/ppo/Notion\n" in capsys.readouterr().out
    assert bool(github.data["secrets"]) == (code == 0)
    assert bool(github.git("Notion", "ls-tree", "-r", "--name-only", "main")) == (code == 0)
    assert Path("pyproject.toml").exists() == (code == 0)


# On a machine


@pytest.fixture(params=["darwin", "linux"])
def machine(request, monkeypatch, github, tmp_path) -> str:
    """A Mac or a Linux server, without access to GitHub."""
    monkeypatch.setattr(sys, "platform", request.param)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    github.set(logged_in=False)
    return request.param


def committed() -> list[str]:
    """Return the paths of all files in the last commit."""
    command = ["git", "ls-tree", "-r", "--name-only", "HEAD"]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.splitlines()


def git_status() -> str:
    """Return what Git says about changed and unknown files."""
    command = ["git", "status", "--porcelain"]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout


def test_local(workspace, machine, answers, capsys):
    """Everything is created and committed, except the token. Nothing starts by itself."""
    assert run(["init", "--runner", "local"]) == 0
    assert committed() == [path for path in SETUP if not path.startswith(".github")]
    assert Path(".env").read_text() == "NOTION_TOKEN=secret\n"
    assert not local.schedule_file().exists()
    output = capsys.readouterr().out
    assert "⚠️" not in output
    assert (
        "Nothing starts by itself. To create a schedule: `uv run notion-mirror init --schedule`"
        in output
    )


def test_schedule_on_a_machine(workspace, machine, answers, capsys):
    """The schedule file is only for this machine, so Git ignores it. The user activates it."""
    run(["init", "--runner", "local"])
    capsys.readouterr()
    assert run(["init", "--schedule"]) == 0
    name = "notion-mirror.Notion.plist" if machine == "darwin" else "notion-mirror-Notion"
    assert Path(name).read_text() == local.schedule_text()
    assert name not in committed()
    assert git_status() == ""
    output = capsys.readouterr().out
    assert f"Created `{name}`\n" in output
    assert "⚠️" not in output
    assert "Nothing starts by itself" not in output
    command = local.activation_command()
    assert output.endswith(f"To activate the schedule, once:\n\n{command}\n")
    assert f" {name} {shlex.quote(str(local.active_file()))} " in command


def test_active_schedule(workspace, machine, answers, monkeypatch, tmp_path, capsys):
    """Once the file is at its place, `init` doesn't propose to create one."""
    monkeypatch.setattr(local, "CRON_DIR", tmp_path / "cron.d")
    local.active_file().parent.mkdir(parents=True)
    local.active_file().touch()
    assert run(["init", "--runner", "local"]) == 0
    assert "Nothing starts by itself" not in capsys.readouterr().out


def test_schedule_with_github(workspace, github, answers, capsys):
    """A machine can also start the runs on GitHub."""
    assert run(["init", "--schedule"]) == 0
    assert local.schedule_file().exists()
    assert github.git("Notion", "ls-tree", "-r", "--name-only", "main") == SETUP
    assert capsys.readouterr().out.endswith(f"{local.activation_command()}\n")


def test_schedule_file_is_kept(workspace, machine, answers, capsys):
    """A file that exists already stays, with a warning. Another one if Git doesn't ignore it."""
    local.schedule_file().write_text("mine")
    Path(".gitignore").write_text(".env\n")
    assert run(["init", "--runner", "local", "--schedule"]) == 0
    assert local.schedule_file().read_text() == "mine"
    output = capsys.readouterr().out
    assert f"⚠️ `{local.schedule_file()}` already exists: check it" in output
    assert f"⚠️ Add `/{local.schedule_file()}` to `.gitignore`" in output


def test_local_with_public_remote(workspace, http, machine, answers, capsys):
    """A public repo is allowed, but it can be a mistake: there's a warning, no question."""
    http.get(url__startswith="https://github.com/ppo/notes.git/").respond(
        headers={"Content-Type": "application/x-git-upload-pack-advertisement"}
    )
    subprocess.run(["git", "init", "--quiet", "--initial-branch=main"], check=True)
    url = "git@github.com:ppo/notes.git"
    subprocess.run(["git", "remote", "add", "origin", url], check=True)
    answers[:] = ["secret", "y"]
    assert run(["init", "--runner", "local"]) == 0
    assert "⚠️ The repo is public: https://github.com/ppo/notes\n" in capsys.readouterr().out


def test_local_again(workspace, machine, answers):
    """A second time, there's nothing to ask, also without repeating the runner."""
    run(["init", "--runner", "local"])
    del answers[:]
    assert run(["init"]) == 0
    assert not Path(".github").exists()
    assert Path(".env").read_text() == "NOTION_TOKEN=secret\n"


@pytest.mark.parametrize("name", [".notion-mirror/state.json", "pyproject.toml"])
def test_existing_data_repo_stays_local(workspace, machine, answers, name):
    """A mirror that's updated by hand doesn't move to GitHub by itself."""
    Path(name).parent.mkdir(exist_ok=True)
    Path(name).write_text('{"dependencies": "notion-mirror"}')
    assert run(["init"]) == 0
    assert not Path(".github").exists()


def test_local_warnings(workspace, machine, answers, monkeypatch, capsys):
    """A token of the environment isn't stored, but a schedule can't see it."""
    monkeypatch.setenv("NOTION_TOKEN", "secret")
    Path(".gitignore").write_text("mine\n")
    answers[:] = ["y"]
    assert run(["init", "--runner", "local"]) == 0
    assert not Path(".env").exists()
    output = capsys.readouterr().out
    assert "⚠️ Add `.env` to `.gitignore`" in output
    assert "⚠️ Put `NOTION_TOKEN` in `.env`" in output


def test_from_github_to_local(workspace, http, github, answers, capsys):
    """A data repo has one runner. To leave GitHub, the user removes the workflow."""
    http.get(url__startswith="https://github.com/").respond(401)
    run(["init"])
    assert run(["init", "--runner", "local"]) == 1
    assert "delete `.github/workflows/notion-mirror.yaml`" in capsys.readouterr().err
    Path(".github/workflows/notion-mirror.yaml").unlink()
    answers[:] = ["secret", "y"]
    assert run(["init", "--runner", "local"]) == 0


def test_from_local_to_github(workspace, github, answers):
    """The workflow is added, and the token of the machine goes to GitHub."""
    run(["init", "--runner", "local"])
    answers[:] = ["y", ""]
    assert run(["init", "--runner", "github"]) == 0
    assert answers == []
    assert github.git("Notion", "ls-tree", "-r", "--name-only", "main") == SETUP
    assert github.data["secrets"] == {"NOTION_TOKEN": "secret"}


def in_folder(name: str, monkeypatch) -> Path:
    """Go to a new folder with this name, and return its path."""
    path = Path.cwd() / name
    path.mkdir()
    monkeypatch.chdir(path)
    return path


def test_launchd_file(github, monkeypatch):
    """The file is valid, also if the path contains special characters."""
    monkeypatch.setattr(sys, "platform", "darwin")
    folder = in_folder("My <Notes> & Co", monkeypatch)
    assert local.schedule_file().name == "notion-mirror.My-Notes-Co.plist"
    data = plistlib.loads(local.schedule_text().encode())
    assert data["Label"] == "notion-mirror.My-Notes-Co"
    assert data["WorkingDirectory"] == str(folder)
    caffeinate, option, uv, *arguments = data["ProgramArguments"]
    assert (caffeinate, option) == ("/usr/bin/caffeinate", "-i")
    assert Path(uv).is_absolute()
    assert arguments == ["run", "--locked", "notion-mirror", "--auto"]
    # Also for `gh`, which can be in another folder than `git`.
    assert str(Path(shutil.which("gh")).parent) in data["EnvironmentVariables"]["PATH"].split(":")
    assert data["StandardOutPath"].endswith("Library/Logs/notion-mirror.My-Notes-Co.log")


def test_cron_file(github, monkeypatch):
    """The line has the user and a command that a shell understands, with `%` escaped."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr("getpass.getuser", lambda: "ppo")
    folder = in_folder("It's 100%", monkeypatch)
    # cron on Debian ignores names with other characters.
    assert re.fullmatch(r"[A-Za-z0-9_-]+", local.schedule_file().name)
    *_, path, line = local.schedule_text().splitlines()
    assert str(Path(shutil.which("gh")).parent) in path.removeprefix("PATH=").split(":")
    assert "%" not in line.replace(r"\%", "")
    *_, user, command = line.split(maxsplit=6)
    assert user == "ppo"
    words = shlex.split(command.replace(r"\%", "%"))
    assert words[:3] == ["cd", str(folder), "&&"]
    assert " ".join(words[4:]) == (
        "run --locked notion-mirror --auto 2>&1 | logger -t notion-mirror"
    )


def test_folder_with_a_line_break(workspace, machine, answers, monkeypatch, capsys):
    """It's refused, because cron would see a second job."""
    in_folder("x\n* * * * * root id #", monkeypatch)
    assert run(["init", "--runner", "local", "--schedule"]) == 1
    assert "contains a control character" in capsys.readouterr().err
    assert not local.schedule_file().exists()


def test_start_times(machine):
    """Both kinds of files start the tool at the same times."""
    path = local.schedule_file()
    path.write_text(local.schedule_text())
    assert local.start_times(path) == "daily at 05:17, 10:17, 14:17, 18:17 local time"


@pytest.mark.parametrize(
    ("platform", "text", "expected"),
    [
        (
            "linux",
            "# 1 2 * * *\n5 13 * * * ppo x\n0 9 * * * ppo x",
            "daily at 13:05, 09:00 local time",
        ),
        ("linux", "17 5 * * 1-5 ppo x", "Day: *, Month: *, Weekday: 1-5 at 05:17 local time"),
        ("linux", "@daily ppo x", None),
        ("linux", "17", "17"),
        ("darwin", {"Hour": 5, "Minute": 17}, "daily at 05:17 local time"),
        (
            "darwin",
            [{"Hour": 5, "Minute": 17, "Weekday": 1}],
            "Day: *, Month: *, Weekday: 1 at 05:17 local time",
        ),
        ("darwin", None, None),
        ("darwin", "not XML", None),
    ],
)
def test_changed_start_times(monkeypatch, platform, text, expected):
    """The user can edit the active file."""
    monkeypatch.setattr(sys, "platform", platform)
    path = Path("schedule")
    if platform == "darwin" and not isinstance(text, str):
        text = plistlib.dumps({"StartCalendarInterval": text} if text else {}).decode()
    path.write_text(text)
    assert local.start_times(path) == expected
