"""Overview of the data repo, and the runs on GitHub."""

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from importlib.resources import files
from pathlib import Path

import pytest
from conftest import WORKSPACE, in_page, short_id, url

from notion_mirror.cli import run
from notion_mirror.runners import github, local
from notion_mirror.runners.github import GitHubError

RUN_URL = "https://github.com/ppo/notion/actions/runs/"


@pytest.fixture(autouse=True)
def mirror(notion, monkeypatch):
    """A mirror with a page and a sub-page, seen from a machine in UTC."""
    monkeypatch.setenv("TZ", "UTC")
    monkeypatch.setenv("NOTION_TOKEN", "secret")
    Path(".notion-mirror/settings.yaml").write_text("api:\n  requests_per_second: 100000\n")
    notion.page(1, WORKSPACE, f'<page url="{url(2)}">Two</page>', search=True)
    notion.page(2, in_page(1))


class FakeRuns:
    """The runs that the fake `gh` knows."""

    def __init__(self) -> None:
        """Start without runs."""
        self.runs: list[dict] = []
        self.state = "active"
        self.error = ""

    def add(self, status: str, minutes_ago: int, result: str | None = None) -> None:
        """Add a run that started or ended some minutes ago."""
        time = (datetime.now(UTC) - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.runs.append(
            {
                "status": status,
                "conclusion": result,
                "run_started_at": time,
                "updated_at": time,
                "html_url": f"{RUN_URL}{len(self.runs) + 1}",
            }
        )

    def run_gh(self, command: str, path: str, query: str) -> str:
        """Answer like `gh api`."""
        assert command == "api"
        if self.error:
            raise GitHubError(self.error)
        workflow = "repos/ppo/notion/actions/workflows/notion-mirror.yaml"
        if path == f"{workflow}/runs":
            return json.dumps(self.runs)
        assert (path, query) == (workflow, "--jq=.state")
        return f"{self.state}\n"


@pytest.fixture
def on_github(monkeypatch) -> FakeRuns:
    """Make GitHub the runner."""
    template = files("notion_mirror").joinpath("templates", "workflow.yaml").read_text()
    github.WORKFLOW_FILE.parent.mkdir(parents=True)
    github.WORKFLOW_FILE.write_text(template)
    subprocess.run(
        ["git", "config", "remote.origin.url", "git@github.com:ppo/notion.git"], check=True
    )
    fake = FakeRuns()
    monkeypatch.setattr(github, "run_gh", fake.run_gh)
    return fake


def set_schedule(time: datetime) -> None:
    """Make the workflow start every day at a time."""
    text = github.WORKFLOW_FILE.read_text()
    github.WORKFLOW_FILE.write_text(text.replace("17 3 *", f"{time.minute} {time.hour} *"))


# Runs


def test_no_run(on_github, capsys):
    """Without a run in progress, the exit code is 0."""
    assert run(["cron"]) == 0
    output = capsys.readouterr().out.splitlines()
    assert output[0] == "Last run: none yet"
    assert output[1].startswith("Next run: ")
    assert output[1].endswith(" 03:17 UTC, or a bit later")
    assert output[2] == "Schedule: daily at 03:17 UTC"


def test_active_runs(on_github, capsys):
    """If a run is in progress or waiting, the exit code is 4. The oldest one comes first."""
    on_github.add("pending", 1)
    on_github.add("in_progress", 5)
    on_github.add("completed", 90, "failure")
    on_github.add("completed", 30, "success")
    assert run(["cron"]) == 4
    output = capsys.readouterr().out.splitlines()
    assert output[0].startswith("Run in progress since ")
    assert output[0].endswith(f" UTC: {RUN_URL}2")
    assert output[1].startswith("Run waiting since ")
    assert output[2].startswith("Last run: ")
    assert output[2].endswith(f", success: {RUN_URL}4")


def test_disabled_workflow(on_github, capsys):
    """A disabled workflow has no next run, whatever its file says."""
    on_github.state = "disabled_inactivity"
    assert run(["cron"]) == 0
    output = capsys.readouterr().out
    assert "Next run: none, because the workflow is disabled" in output
    assert "daily" not in output


def test_runs_cannot_be_checked(on_github, capsys):
    """If `gh` fails or GitHub isn't the runner, the exit code is 1."""
    on_github.error = "not logged in"
    assert run(["cron"]) == 1
    assert "not logged in" in capsys.readouterr().err
    github.WORKFLOW_FILE.unlink()
    assert run(["cron"]) == 1
    assert "isn't updated on GitHub" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "on: {schedule: [{cron: '1 2 * * *', timezone: Asia/Tokyo}]}",
            ["daily at 02:01 Asia/Tokyo"],
        ),
        ("'on': {schedule: [{cron: '1 2 * * *'}]}", ["daily at 02:01 UTC"]),
        ("on: {workflow_dispatch: }", []),
    ],
)
def test_schedules_in_the_workflow(on_github, text, expected):
    """The schedule comes from the workflow, with its time zone. It can be missing."""
    github.WORKFLOW_FILE.write_text(text)
    assert [str(schedule) for schedule in github.schedules()] == expected


@pytest.mark.parametrize("text", ["", "on: [push]", "on: {schedule: [x]}", "a: b", "a: [", "- a"])
def test_invalid_workflow(on_github, text):
    """A file that isn't a workflow gives a clear message."""
    github.WORKFLOW_FILE.write_text(text)
    with pytest.raises(GitHubError, match="isn't a valid workflow"):
        github.schedules()


# Status


def test_status(capsys):
    """The overview of a data repo that a machine updates."""
    run([])
    Path(".notion-mirror/settings.yaml").write_text(
        f"deletion:\n  max_items: 20\nnaming:\n  replacements:\nexclude:\n  - {short_id(9)}\n"
    )
    capsys.readouterr()
    assert run(["status"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[1].startswith("  Last change:  20")
    del lines[1]
    assert "\n".join(lines) == (
        "Updates\n"
        "  This machine: no schedule. To create one: `notion-mirror init --schedule`\n"
        "\n"
        "Stats\n"
        "  2 pages, 0 databases, 0 files\n"
        "\n"
        "Tool\n"
        "  Installed:      0.1.0\n"
        "  Last change by: 0.1.0\n"
        "  Setting:        deletion.max_items = 20 (default: 10)\n"
        "  Setting:        naming.replacements = list of 0 (default: list of 4)\n"
        "\n"
        "Mirrored\n"
        "  data/Page 1.md\n"
        "\n"
        "Excluded\n"
        f"  {short_id(9)}\n"
    )


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_schedule_of_the_machine(on_github, monkeypatch, tmp_path_factory, capsys, platform):
    """It comes from the active file, with both runners."""
    monkeypatch.setattr(sys, "platform", platform)
    folder = tmp_path_factory.mktemp("system")
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setattr(local, "CRON_DIR", folder)
    path = local.active_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(local.schedule_text())
    assert run(["status"]) == 0
    times = "daily at 05:17, 10:17, 14:17, 18:17 local time"
    assert f"This machine: {times} ({path})\n" in capsys.readouterr().out
    path.write_text("broken")
    assert run(["status"]) == 0
    assert f"This machine: unknown start times ({path})\n" in capsys.readouterr().out


def test_status_without_mirror(capsys):
    """Before the first run, there's nothing yet."""
    assert run(["status"]) == 0
    output = capsys.readouterr().out
    assert "Last change:  none yet" in output
    assert "Mirrored\n  nothing\n" in output


def test_status_elsewhere(tmp_path_factory, monkeypatch, capsys):
    """Outside a data repo, the message says so."""
    monkeypatch.chdir(tmp_path_factory.mktemp("elsewhere"))
    assert run(["status"]) == 1
    assert "isn't the root of a Git repo" in capsys.readouterr().err


def test_banners(on_github, capsys):
    """What's important now comes first."""
    set_schedule(datetime.now(UTC) + timedelta(minutes=30))
    on_github.add("in_progress", 5)
    on_github.add("completed", 10, "failure")
    assert run(["status"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("⏳ Run in progress since ")
    assert lines[1] == f"❌ A run has just ended (failure): {RUN_URL}2"
    assert lines[2].startswith("⏰ The next run starts soon")
    assert lines[3:5] == ["", "Updates"]


def test_no_banner(on_github, capsys):
    """A quiet data repo has no banner."""
    set_schedule(datetime.now(UTC) + timedelta(hours=5))
    on_github.add("completed", 300, "success")
    assert run(["status"]) == 0
    output = capsys.readouterr().out
    assert output.startswith("Updates\n")
    assert f", success: {RUN_URL}1\n" in output
    assert "Schedule:     daily at " in output


def test_clone_is_behind(on_github, capsys, monkeypatch):
    """The overview describes the clone, so the user must know if it's old."""
    monkeypatch.setattr("notion_mirror.repo.git.commits_behind", lambda: 2)
    assert run(["status"]) == 0
    assert capsys.readouterr().out.startswith("⚠️ Newer commits on GitHub: 2.")


def test_status_offline(on_github, capsys):
    """Without GitHub, the rest is still there."""
    on_github.error = "no network"
    assert run(["status"]) == 0
    output = capsys.readouterr().out
    assert "no network" in output
    assert "Schedule:     daily at 03:17 UTC" in output
    assert "Last run" not in output
