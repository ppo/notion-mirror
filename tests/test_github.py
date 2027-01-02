"""GitHub as the runner: the form of the workflow, and starting a run."""

import json
import subprocess
from datetime import UTC, datetime, timedelta
from importlib.resources import files
from pathlib import Path

import pytest
import yaml
from conftest import WORKSPACE, make_id, short_id

from notion_mirror import cli
from notion_mirror.cli import run
from notion_mirror.repo.cache import save_last_full_update
from notion_mirror.runners import github
from notion_mirror.runners.github import FORM_VARIABLE, GitHubError, arguments_from_form, to_form
from notion_mirror.settings import TOKEN_NAME

ACTION = Path(__file__).parents[1] / "action.yaml"
TEMPLATES = files("notion_mirror").joinpath("templates")


@pytest.fixture
def on_github(monkeypatch, tmp_path_factory) -> Path:
    """Run like on GitHub. Return the file with the summary of the run."""
    summary = tmp_path_factory.mktemp("run") / "summary.md"
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    return summary


@pytest.fixture
def outputs(on_github, monkeypatch) -> Path:
    """Return the file with the outputs of the run."""
    path = on_github.with_name("outputs")
    monkeypatch.setenv("GITHUB_OUTPUT", str(path))
    return path


@pytest.fixture
def data_repo_on_github(monkeypatch) -> list[tuple]:
    """A data repo with the workflow, on GitHub. Return the calls of `gh`."""
    github.WORKFLOW_FILE.parent.mkdir(parents=True)
    github.WORKFLOW_FILE.touch()
    subprocess.run(["git", "add", "."], check=True)
    subprocess.run(["git", "commit", "--quiet", "-m", "First"], check=True)
    set_remote("git@github.com:ppo/notion.git")
    calls: list[tuple] = []
    monkeypatch.setattr(github, "run_gh", lambda *arguments, **_: calls.append(arguments))
    return calls


def set_remote(url: str) -> None:
    """Set the URL of the remote."""
    subprocess.run(["git", "config", "remote.origin.url", url], check=True)


def action_steps() -> dict[str, dict]:
    """Return the steps of the action, by ID or name."""
    steps = yaml.safe_load(ACTION.read_text())["runs"]["steps"]
    return {step.get("id", step["name"]): step for step in steps}


# Form


def test_fields_are_the_options():
    """The form has one field per option of `update`, and the commands that GitHub can run."""
    # YAML reads the key `on` as a boolean.
    triggers = yaml.safe_load(TEMPLATES.joinpath("workflow.yaml").read_text())[True]
    options = vars(cli._parse([]))
    del options["command"]
    fields = triggers["workflow_dispatch"]["inputs"]
    command = fields.pop("command")
    assert (command["options"], command["default"]) == (["update", "wipe"], "update")
    assert set(fields) == {name.replace("_", "-") for name in options}
    for name, value in options.items():
        expected = "boolean" if isinstance(value, bool) else "string"
        assert fields[name.replace("_", "-")]["type"] == expected


def test_workflow_gives_the_inputs_of_the_action():
    """The last step of the workflow is the action, with exactly its inputs."""
    workflow = yaml.safe_load(TEMPLATES.joinpath("workflow.yaml").read_text())
    step = workflow["jobs"]["update"]["steps"][-1]
    assert step["uses"] == "ppo/notion-mirror@github-action"
    assert set(step["with"]) == set(yaml.safe_load(ACTION.read_text())["inputs"])


def test_action_sets_the_variables_of_the_code():
    """The action runs the tool, with exactly the variables that it reads."""
    step = action_steps()["update"]
    assert step["run"] == "uv run --locked notion-mirror"
    assert set(step["env"]) == {TOKEN_NAME, FORM_VARIABLE}


def test_action_saves_the_cache_after_errors():
    """`--auto` needs the time of the last full update, also if some pages couldn't be read."""
    *_, restore, update, save = action_steps().values()
    assert update["id"] == "update"
    assert save["if"] == "${{ !cancelled() }}"
    assert save["with"]["path"] == restore["with"]["path"] == ".notion-mirror/raw"
    assert save["with"]["key"] == f"${{{{ steps.{restore['id']}.outputs.cache-primary-key }}}}"


def test_form_in_both_directions(monkeypatch):
    """Options sent to the form come back as the same options."""
    arguments = ["update", "--dry-run", "--force-delete", short_id(1), short_id(2)]
    options = vars(cli._parse(arguments))
    del options["command"]
    form = to_form(options)
    assert form == {
        "dry-run": "true",
        "force-delete": "true",
        "pages": f"{short_id(1)} {short_id(2)}",
    }
    monkeypatch.setenv(FORM_VARIABLE, json.dumps(form))
    assert vars(cli._parse(arguments_from_form())) == {"command": "update", **options}


def test_command_in_the_form(monkeypatch):
    """The form can give the command. `wipe` refuses the options of `update`."""
    monkeypatch.setenv(FORM_VARIABLE, '{"command": "update", "dry-run": true}')
    assert arguments_from_form() == ["update", "--dry-run"]
    monkeypatch.setenv(FORM_VARIABLE, json.dumps(to_form({"command": "wipe"})))
    assert arguments_from_form() == ["wipe"]
    monkeypatch.setenv(FORM_VARIABLE, '{"command": "wipe", "dry-run": true}')
    with pytest.raises(SystemExit):
        cli._parse(arguments_from_form())


@pytest.mark.parametrize("form", ["", "null", "{}", '{"pages": "", "dry-run": false}'])
def test_empty_form(monkeypatch, form):
    """A form with nothing filled in updates everything. A scheduled run uses `--auto`."""
    monkeypatch.setenv(FORM_VARIABLE, form)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    assert arguments_from_form() == []
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    assert arguments_from_form() == ["--auto"]


# Runs


def test_run_on_github(notion, on_github, data_repo_on_github, monkeypatch):
    """On GitHub, the tool uses the form, updates the mirror and writes the summary."""
    monkeypatch.setenv("NOTION_TOKEN", "secret")
    monkeypatch.setenv(FORM_VARIABLE, json.dumps({"dry-run": True, "pages": make_id(1)}))
    subprocess.run(["git", "config", "--remove-section", "remote.origin"], check=True)
    notion.page(1, WORKSPACE)
    assert run([]) == 0
    assert data_repo_on_github == []
    text = on_github.read_text()
    assert text.startswith("## Dry Run\n\n| Item | Result |\n| --- | --- |\n| Pages | 1 |\n")
    assert text.endswith("\n\n### Changes\n\n- Added: `data/Page 1.md`\n")


def test_summary_is_safe_markdown(on_github):
    """Backticks and line breaks in a text can't end the code. Empty lists are left out."""
    lists = {"Errors": [github.code("a ``b`\nc")], "Changes": []}
    github.add_to_summary("Title", error="x\n```\ny", lists=lists)
    assert on_github.read_text() == (
        "## Title\n\n````\nx\n```\ny\n````\n\n### Errors\n\n- ``` a ``b` c ```\n"
    )


def test_outputs(notion, outputs, monkeypatch):
    """The outputs of the action are those that the tool writes."""
    monkeypatch.setenv("NOTION_TOKEN", "secret")
    notion.page(1, WORKSPACE, search=True)
    assert run([]) == 0
    values = dict(line.split("=") for line in outputs.read_text().splitlines())
    assert values == {
        "status": "complete",
        "added": "1",
        "updated": "0",
        "moved": "0",
        "deleted": "0",
    }
    declared = yaml.safe_load(ACTION.read_text())["outputs"]
    assert {name: output["value"] for name, output in declared.items()} == {
        name: f"${{{{ steps.update.outputs.{name} }}}}" for name in values
    }


def test_too_early_on_github(notion, on_github, outputs, monkeypatch):
    """A scheduled run that has nothing to do says so on its page, and is a success."""
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    monkeypatch.setenv("TZ", "UTC")
    start = datetime.now(UTC) - timedelta(hours=2)
    Path(".notion-mirror/raw").mkdir()
    save_last_full_update(start)
    assert run([]) == 0
    assert on_github.read_text().startswith("## No Update Needed Yet\n\n| Item | Result |")
    assert f"| Last full update | {start:%Y-%m-%d %H:%M} UTC |" in on_github.read_text()
    assert outputs.read_text() == "status=complete\n"


def test_error_on_github(on_github, outputs, data_repo_on_github):
    """An error is on the page of the run, and in the outputs."""
    subprocess.run(["git", "config", "--remove-section", "remote.origin"], check=True)
    assert run([]) == 1
    assert on_github.read_text().startswith("## Update Failed\n\n```\nNo Notion token")
    assert outputs.read_text() == "status=errors\n"


def test_start_from_a_machine(data_repo_on_github, capsys):
    """Elsewhere, the command starts the workflow with the same options."""
    assert run(["--dry-run", make_id(1)]) == 0
    assert data_repo_on_github == [
        (
            *("workflow", "run", "notion-mirror.yaml", "--repo", "ppo/notion"),
            *("--raw-field=dry-run=true", f"--raw-field=pages={short_id(1)}"),
        )
    ]
    captured = capsys.readouterr()
    assert "github.com/ppo/notion/actions/workflows/notion-mirror.yaml" in captured.out
    assert captured.err == ""
    assert not Path(".notion-mirror/raw").exists()


def test_local_changes(data_repo_on_github, caplog):
    """The tool warns about changes that GitHub can't see."""
    Path(".notion-mirror/settings.yaml").touch()
    assert run([]) == 0
    assert "commit and push" in caplog.text


def test_start_fails(data_repo_on_github, monkeypatch, capsys):
    """If `gh` can't start the run, the message says where to do it by hand."""

    def fail(*arguments: str) -> None:
        """Fail like `gh` without login."""
        raise GitHubError("not logged in")

    monkeypatch.setattr(github, "run_gh", fail)
    assert run([]) == 1
    error = capsys.readouterr().err
    assert "not logged in\nTo start the run by hand: https://github.com/ppo/notion/" in error


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/ppo/notion",
        "https://github.com/ppo/notion.git",
        "git@github.com:ppo/notion.git",
        "ssh://git@github.com/ppo/notion.git",
    ],
)
def test_repo_name(url):
    """The name of the repo comes from the URL of the remote, in all its forms."""
    set_remote(url)
    assert github.repo_name() == "ppo/notion"


def test_other_remote():
    """A remote that isn't on GitHub is refused."""
    assert github.repo_name() is None
    set_remote("https://gitlab.com/ppo/notion.git")
    with pytest.raises(GitHubError, match="isn't on GitHub"):
        github.repo_name()
