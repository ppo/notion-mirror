"""Several runs one after the other, on the same mirror."""

import json
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from conftest import WORKSPACE, in_block, in_page, in_source, make_id, rich_text, short_id, url

from notion_mirror.cli import run
from notion_mirror.notion import tree
from notion_mirror.repo.cache import (
    RawCache,
    load_last_full_update,
    lock,
    save_last_full_update,
)
from notion_mirror.repo.git import GitError

HOSTED = "https://prod-files-secure.s3.us-west-2.amazonaws.com"
BROKEN = httpx.Response(400, json={"code": "bad"})


@pytest.fixture(autouse=True)
def token():
    """Create a `.env` with a token, and settings without speed limit."""
    Path(".env").write_text("NOTION_TOKEN=secret\n")
    Path(".notion-mirror/settings.yaml").write_text("api:\n  requests_per_second: 100000\n")


def tag(*numbers: int) -> str:
    """Return the tags of sub-pages."""
    return "".join(f'<page url="{url(number)}">P</page>\n' for number in numbers)


def mention(number: int) -> str:
    """Return a mention of an item."""
    return f'<mention url="{url(number)}" />\n'


def title(text: str) -> dict:
    """Return the properties of a page with this title."""
    return {"Name": {"id": "title", "type": "title", "title": rich_text(text)}}


@pytest.fixture
def workspace(notion):
    """Pages “A” (with “B”, with “C”) and “D”, which mentions “B”."""
    notion.page(1, WORKSPACE, tag(2), search=True, properties=title("A"))
    notion.page(2, in_page(1), tag(3), properties=title("B"))
    notion.page(3, in_page(2), "Text", properties=title("C"))
    notion.page(4, WORKSPACE, mention(2), search=True, properties=title("D"))
    assert run([]) == 0
    assert files() == ["A.md", "A/B.md", "A/B/C.md", "D.md"]
    return notion


def files() -> list[str]:
    """Return the paths of all files in `data/`, without `.gitkeep` and the custom emojis."""
    paths = Path("data").rglob("[!._]*")
    return sorted(path.relative_to("data").as_posix() for path in paths if path.is_file())


def text(path: str) -> str:
    """Return the text of a file in `data/`."""
    return Path("data", path).read_text("utf-8")


def commits() -> list[str]:
    """Return the subjects of all commits, the last one first."""
    log = subprocess.run(["git", "log", "--format=%s"], capture_output=True, text=True, check=True)
    return log.stdout.splitlines()


def state() -> dict:
    """Return the items in the state file."""
    return json.loads(Path(".notion-mirror/state.json").read_text())["items"]


# Changes


def test_first_run(workspace):
    """The state describes all items, and everything is committed."""
    assert state()[short_id(2)] == {
        "type": "page",
        "path": "data/A/B.md",
        "parent": short_id(1),
        "title": "B",
        "last_edited_time": "2026-12-24T10:00:00Z",
    }
    assert commits()[0].startswith(
        "Notion Mirror 0.1.0: 4 added, 0 updated, 0 moved, 0 deleted – 00:00:0"
    )
    status = subprocess.run(["git", "status", "--short"], capture_output=True, text=True)
    assert status.stdout.splitlines() == ["?? .env", "?? .notion-mirror/settings.yaml"]
    assert Path("files/.gitkeep").exists()


def test_run_without_changes(workspace):
    """No file is written, and there's no commit."""
    before = {path: path.stat().st_mtime_ns for path in Path("data").rglob("*")}
    assert run([]) == 0
    assert {path: path.stat().st_mtime_ns for path in Path("data").rglob("*")} == before
    assert len(commits()) == 1


def test_changed_and_new_page(workspace):
    """Only these files are written. A link to a page of the same run is right."""
    workspace.markdown(3, "New text\n" + mention(5))
    workspace.markdown(2, tag(3, 5))
    workspace.page(5, in_page(2), properties=title("E"))
    before = Path("data/D.md").stat().st_mtime_ns
    assert run([]) == 0
    assert "New text\n[E](<E.md>)" in text("A/B/C.md")
    assert Path("data/D.md").stat().st_mtime_ns == before
    assert "1 added, 2 updated, 0 moved, 0 deleted" in commits()[0]


def test_renamed_page(workspace):
    """Everything below it moves too, and the links to it follow."""
    workspace.page(2, in_page(1), tag(3), properties=title("New"))
    assert run([]) == 0
    assert files() == ["A.md", "A/New.md", "A/New/C.md", "D.md"]
    assert "[New](<A/New.md>)" in text("D.md")
    assert "0 added, 2 updated, 2 moved, 0 deleted" in commits()[0]


def test_moved_page(workspace):
    """It goes to its new parent, with everything below it."""
    workspace.markdown(1, "")
    workspace.markdown(4, tag(2))
    workspace.page(2, in_page(4), tag(3), properties=title("B"))
    assert run([]) == 0
    assert files() == ["A.md", "D.md", "D/B.md", "D/B/C.md"]
    assert not Path("data/A").exists()


def test_swapped_names(workspace):
    """Two siblings exchange their names, and nothing is lost."""
    workspace.page(5, in_page(1), "Text of E", properties=title("E"))
    workspace.markdown(1, tag(2, 5))
    run([])
    workspace.page(5, in_page(1), "Text of E", properties=title("B"))
    workspace.page(2, in_page(1), tag(3), properties=title("E"))
    assert run([]) == 0
    assert files() == ["A.md", "A/B.md", "A/E.md", "A/E/C.md", "D.md"]
    assert "Text of E" in text("A/B.md")


def test_new_case(workspace):
    """A folder with a new case is really renamed, also if Finder left a file in it."""
    Path("data/A/.DS_Store").touch()
    page = workspace.page(1, WORKSPACE, tag(2), properties=title("a"))
    workspace.in_search[0] = page
    assert run([]) == 0
    assert files() == ["D.md", "a.md", "a/B.md", "a/B/C.md"]
    assert "A" not in os.listdir("data")  # `exists()` ignores the case on macOS.


def test_suffixes_stay(workspace):
    """The suffix never goes to another page, not even when the first page is gone."""
    workspace.page(5, in_page(1), "Second", properties=title("b"))
    workspace.markdown(1, tag(2, 5))
    run([])
    assert files() == ["A.md", "A/B.md", "A/B/C.md", "A/b.{1}.md", "D.md"]
    del workspace.objects[f"/pages/{short_id(2)}"], workspace.objects[f"/pages/{short_id(3)}"]
    older = {"created_time": "2026-01-01T09:00:00.000Z"}
    workspace.page(6, in_page(1), "Third", properties=title("B"), **older)
    workspace.markdown(1, tag(5, 6))
    assert run([]) == 0
    assert files() == ["A.md", "A/B.md", "A/b.{1}.md", "D.md"]
    assert "Second" in text("A/b.{1}.md")


def test_database_rows(notion):
    """A deleted row leaves the folder and the table. A relation follows its target."""
    relation = {"id": "a%3Ab", "type": "relation", "relation": [{"id": make_id(1)}]}
    page = notion.page(1, WORKSPACE, properties=title("Target"), search=True)
    row = notion.page(20, in_source(11), properties=title("Row") | {"Done": relation})
    other = notion.page(21, in_source(11), properties=title("Other") | {"Done": relation})
    notion.database(10, WORKSPACE, rows=[row, other], search=True)
    run([])
    assert files() == [
        "Database 10.tsv",
        "Database 10.yaml",
        "Database 10/Other.md",
        "Database 10/Row.md",
        "Target.md",
    ]
    notion.rows[short_id(11)] = [row]
    del notion.objects[f"/pages/{short_id(21)}"]
    page["properties"] = title("Moved")
    assert run([]) == 0
    assert "Database 10/Other.md" not in files()
    assert "Other" not in text("Database 10.tsv")
    assert "../Moved.md" in text("Database 10/Row.md")


# Deletions


def test_deleted_page(workspace):
    """In the trash: its sub-pages are gone too, even if Notion doesn't say it for them."""
    workspace.markdown(1, "")
    workspace.objects[f"/pages/{short_id(2)}"]["in_trash"] = True
    assert run([]) == 0
    assert files() == ["A.md", "D.md"]
    assert RawCache().ids() == {short_id(1), short_id(4)}
    assert set(state()) == {short_id(1), short_id(4)}
    assert "2 updated, 0 moved, 2 deleted" in commits()[0]
    assert url(2) in text("D.md")


def test_page_in_a_deleted_block(workspace):
    """The block isn't found anymore. So the page is gone."""
    workspace.markdown(1, "")
    workspace.page(2, in_block(50), tag(3), properties=title("B"))
    run([])
    assert files() == ["A.md", "D.md"]


def test_page_that_moved_during_the_run(workspace):
    """The walk didn't find it. But it still exists, so it's read and kept."""
    workspace.markdown(1, "")
    workspace.page(2, in_page(4), tag(3), properties=title("B"))
    assert run([]) == 0
    assert files() == ["A.md", "D.md", "D/B.md", "D/B/C.md"]


@pytest.mark.parametrize("broken", [f"/pages/{short_id(4)}/markdown", f"/pages/{short_id(2)}"])
def test_no_deletion_after_an_error(workspace, broken):
    """If anything can't be read, also when checking a missing item, nothing is deleted."""
    workspace.markdown(1, "New text")
    workspace.objects[broken] = BROKEN
    assert run([]) == 1
    assert files() == ["A.md", "A/B.md", "A/B/C.md", "D.md"]
    assert "New text" in text("A.md")
    assert RawCache().ids() == {short_id(number) for number in (1, 2, 3, 4)}


def test_unreadable_row_stays_in_the_table(notion):
    """The file of the row stays, so its line in the table stays too."""
    rows = [notion.page(n, in_source(11), properties=title(f"Row {n}")) for n in (20, 21)]
    notion.database(10, WORKSPACE, rows=rows, search=True)
    run([])
    before = text("Database 10.tsv")
    notion.objects[f"/pages/{short_id(21)}/markdown"] = BROKEN
    assert run([]) == 1
    assert text("Database 10.tsv") == before


def test_too_many_deletions(workspace, capsys):
    """Above the limit, nothing is deleted, but everything else is done."""
    Path(".notion-mirror/settings.yaml").write_text("deletion:\n  max_items: 1\n")
    workspace.markdown(1, "New text")
    del workspace.objects[f"/pages/{short_id(2)}"], workspace.objects[f"/pages/{short_id(3)}"]
    assert run([]) == 1
    assert "--force-delete" in capsys.readouterr().out
    assert files() == ["A.md", "A/B.md", "A/B/C.md", "D.md"]
    assert "New text" in text("A.md")
    assert run(["--force-delete"]) == 0
    assert files() == ["A.md", "D.md"]


def test_newly_excluded(workspace):
    """An excluded page is deleted with everything below it, although it still exists."""
    Path(".notion-mirror/settings.yaml").write_text(f"exclude:\n  - {short_id(2)}\n")
    assert run([]) == 0
    assert files() == ["A.md", "D.md"]


def test_unused_files(notion, http):
    """A file is deleted when no page uses it anymore."""
    http.get(url__startswith=HOSTED).mock(return_value=httpx.Response(200, content=b"x"))
    images = [f"![]({HOSTED}/{make_id(number)}/{number}.png?s=1)\n" for number in (90, 91)]
    notion.page(1, WORKSPACE, "".join(images), search=True)
    notion.page(2, WORKSPACE, images[0], search=True)
    run([])
    notion.markdown(1, "")
    notion.objects[f"/pages/{short_id(2)}/markdown"] = BROKEN
    run([])
    assert len(list(Path("files").glob("*.png"))) == 2
    notion.markdown(2, images[0])
    assert run([]) == 0
    assert [path.name for path in Path("files").glob("*.png")] == [f"90.{{{short_id(90)}}}.png"]


# Interruptions


@pytest.fixture
def interrupted(workspace, monkeypatch):
    """A run that read A, D and B, then stopped at C."""
    monkeypatch.setattr(tree, "WORKERS", 1)
    workspace.markdown(4, "New text")
    path = f"/pages/{short_id(3)}/markdown"
    content = workspace.objects[path]
    workspace.objects[path] = httpx.Response(401, json={})
    assert run([]) == 1
    workspace.objects[path] = content
    return workspace


def test_interruption_while_reading(interrupted):
    """The mirror doesn't change. The next run starts again and reads everything."""
    assert "New text" not in text("D.md")
    assert len(commits()) == 1
    interrupted.markdown(4, "Newer text")
    assert run([]) == 0
    assert "Newer text" in text("D.md")


def test_interruption_while_writing(workspace, monkeypatch):
    """The next run repairs what's half done, also if a page got another name meanwhile."""
    workspace.page(2, in_page(1), tag(3), properties=title("New"))
    write = Path.write_text

    def fail_at_c(path: Path, *arguments, **options) -> None:
        """Stop in the middle of the files."""
        if path.name == "C.md":
            raise KeyboardInterrupt
        write(path, *arguments, **options)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "write_text", fail_at_c)
        assert run([]) == 1
    assert "A/New/C.md" not in files()
    workspace.page(2, in_page(1), tag(3), properties=title("Newer"))
    assert run([]) == 0
    assert files() == ["A.md", "A/Newer.md", "A/Newer/C.md", "D.md"]
    assert "[Newer]" in text("D.md")
    assert not Path(".notion-mirror/quarantine").exists()


def test_second_run_at_the_same_time(workspace, capsys):
    """It stops right away."""
    workspace.requests.clear()
    with lock():
        assert run([]) == 1
    assert "already running" in capsys.readouterr().err
    assert workspace.requests == []


# Files that don't come from Notion


def test_unknown_files(workspace, capsys):
    """They go to the quarantine, with a warning. The run isn't blocked, and nothing is lost."""
    copy = text("A.md")
    Path("data/A/A copy.md").write_text(copy)  # Looks like a file of the tool.
    Path("data/mine").mkdir()
    Path("data/mine/todo.txt").write_text("Mine")
    Path("files/photo.png").write_text("Mine")
    Path("data/.DS_Store").touch()
    before = commits()
    assert run(["--dry-run"]) == 0
    assert "Unknown:  data/mine/todo.txt" in capsys.readouterr().out
    assert Path("data/mine/todo.txt").exists()
    assert commits() == before

    assert run([]) == 0
    assert "moved to `.notion-mirror/quarantine/`" in capsys.readouterr().out
    assert files() == ["A.md", "A/B.md", "A/B/C.md", "D.md"]
    assert not Path("data/mine").exists()
    assert Path(".notion-mirror/quarantine/data/A/A copy.md").read_text() == copy
    assert Path(".notion-mirror/quarantine/data/mine/todo.txt").read_text() == "Mine"
    assert Path(".notion-mirror/quarantine/files/photo.png").read_text() == "Mine"
    assert "0 deleted, 3 unknown" in commits()[0]
    assert run([]) == 0
    assert len(commits()) == 2


def test_new_page_with_the_name_of_an_unknown_file(workspace):
    """The file isn't overwritten. In the quarantine, the second one gets another name."""
    for content in ("First", "Second"):
        Path("data/E.md").write_text(content)
        assert run([]) == 0
    Path("data/E.md").write_text("Third")
    workspace.page(5, WORKSPACE, "From Notion", search=True, properties=title("E"))
    assert run([]) == 0
    assert "From Notion" in text("E.md")
    quarantine = {
        path.name: path.read_text() for path in Path(".notion-mirror/quarantine/data").iterdir()
    }
    assert quarantine == {"E.md": "First", "E.{1}.md": "Second", "E.{2}.md": "Third"}


# `PAGE`


def test_page_changes_nothing_else(workspace):
    """Only the page and what's below it is updated."""
    workspace.markdown(3, "New C")
    workspace.markdown(4, "New D")
    del workspace.objects[f"/pages/{short_id(1)}"]
    assert run([url(2)]) == 0
    assert "New C" in text("A/B/C.md")
    assert "New D" not in text("D.md")
    assert files() == ["A.md", "A/B.md", "A/B/C.md", "D.md"]
    assert "(selected pages): 0 added, 1 updated, 0 moved, 0 deleted" in commits()[0]


def test_page_below_an_unknown_one(notion):
    """Its folder has the name of the parent, but the parent itself isn't written."""
    notion.database(10, in_page(1))
    notion.page(1, WORKSPACE, properties=title("Top"))
    notion.page(20, in_source(11), properties=title("Row"))
    notion.page(21, in_page(20), mention(20), properties=title("Sub"))
    assert run([make_id(21)]) == 0
    assert files() == ["Top/Database 10/Row/Sub.md"]
    assert url(20) in text("Top/Database 10/Row/Sub.md")
    assert run(["--render-only"]) == 0
    assert files() == ["Top/Database 10/Row/Sub.md"]


def test_deleted_below_a_page(workspace):
    """Something that's gone below the page is deleted, and the page itself too."""
    del workspace.objects[f"/pages/{short_id(3)}"]
    workspace.markdown(2, "")
    assert run([make_id(2)]) == 0
    assert files() == ["A.md", "A/B.md", "D.md"]
    del workspace.objects[f"/pages/{short_id(2)}"]
    assert run([make_id(2)]) == 0
    assert files() == ["A.md", "D.md"]


# `--dry-run` and `--render-only`


def test_dry_run(workspace, capsys, http):
    """It shows the changes, and only reads."""
    image = f"![]({HOSTED}/{make_id(90)}/a.png?s=1)"
    workspace.markdown(1, tag(5) + image)
    workspace.page(5, in_page(1), properties=title("E"))
    del workspace.objects[f"/pages/{short_id(3)}"]
    workspace.page(2, in_page(4), "", properties=title("B"))
    before = {path: path.read_bytes() for path in Path("data").rglob("*.md")}
    assert run(["--dry-run"]) == 0
    assert capsys.readouterr().out.splitlines()[-20:-14] == [
        "Added:    data/A/E.md",
        "Updated:  data/A.md",
        "Updated:  data/D.md",
        "Moved:    data/A/B.md → data/D/B.md",
        "Deleted:  data/A/B/C.md",
        "Dry run: nothing changed",
    ]
    assert {path: path.read_bytes() for path in Path("data").rglob("*.md")} == before
    assert len(commits()) == 1


def test_render_only_one_page(workspace):
    """Only the page and what's below it."""
    for path in ("A.md", "A/B.md", "A/B/C.md"):
        Path("data", path).write_text("---\n_notion:\nchanged")
    assert run(["--render-only", make_id(2)]) == 0
    assert [text(path).endswith("changed") for path in ("A.md", "A/B.md", "A/B/C.md")] == [
        True,
        False,
        False,
    ]


def test_render_only_with_old_content(workspace, caplog):
    """An entry that's older than the mirror isn't used, and its files stay."""
    items = json.loads(Path(".notion-mirror/state.json").read_text())
    items["items"][short_id(3)]["last_edited_time"] = "2026-12-25T10:00:00Z"
    Path(".notion-mirror/state.json").write_text(json.dumps(items))
    path = Path(f".notion-mirror/raw/{short_id(3)}.json")
    path.write_text(path.read_text().replace('"Text"', '"Old text"'))
    assert run(["--render-only"]) == 0
    assert "Old text" not in text("A/B/C.md")
    assert "1 items not rendered" in caplog.text


def test_render_only_after_an_interruption(interrupted, caplog):
    """`.notion-mirror/raw/` contains old and new content. Both are rendered, with a warning."""
    assert run(["--render-only"]) == 0
    assert "New text" in text("D.md")
    assert files() == ["A.md", "A/B.md", "A/B/C.md", "D.md"]
    assert "interrupted" in caplog.text
    run([])
    caplog.clear()
    assert run(["--render-only"]) == 0
    assert caplog.text == ""


def test_render_only_deletes_nothing():
    """So `--force-delete` is a usage error."""
    with pytest.raises(SystemExit) as error:
        run(["--render-only", "--force-delete"])
    assert error.value.code == 2


# State


# `--auto`


def set_age(hours: float) -> datetime:
    """Make the last full update some hours old. Return when it started."""
    start = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=hours)
    save_last_full_update(start)
    return start


@pytest.mark.parametrize(("hours", "is_due"), [(22.9, False), (23.1, True), (-1, True)])
def test_auto(workspace, capsys, hours, is_due):
    """Everything is updated if the last full update is old enough, or in the future."""
    before = set_age(hours)
    workspace.requests.clear()
    assert run(["--auto"]) == 0
    assert bool(workspace.requests) == is_due
    assert (load_last_full_update() != before) == is_due
    assert ("No update needed yet: " in capsys.readouterr().out) != is_due


@pytest.mark.parametrize("content", [None, "", "yesterday"])
def test_auto_without_a_known_time(workspace, content):
    """If the time is unknown, everything is updated."""
    path = Path(".notion-mirror/raw/last-full-update")
    path.unlink()
    if content is not None:
        path.write_text(content)
    workspace.requests.clear()
    assert run(["--auto"]) == 0
    assert workspace.requests


def test_time_of_a_full_update(workspace):
    """It's the start, in UTC, with or without `--auto`. An unreadable page doesn't matter."""
    set_age(30)
    workspace.objects[f"/pages/{short_id(3)}/markdown"] = BROKEN
    before = datetime.now(UTC).replace(microsecond=0)
    assert run([]) == 1
    assert before <= load_last_full_update() <= datetime.now(UTC)
    assert Path(".notion-mirror/raw/last-full-update").read_text().endswith("+00:00\n")


@pytest.mark.parametrize("arguments", [[make_id(2)], ["--dry-run"], ["--render-only"]])
def test_time_of_another_update(workspace, arguments):
    """Only a full update counts."""
    before = set_age(30)
    assert run(arguments) == 0
    assert load_last_full_update() == before


def test_time_after_a_fatal_error(workspace, monkeypatch):
    """If the update can't be pushed, the next start must try again."""

    def fail() -> None:
        """Fail like Git without network."""
        raise GitError("no network")

    before = set_age(30)
    monkeypatch.setattr("notion_mirror.repo.git.push", fail)
    assert run(["--auto"]) == 1
    assert load_last_full_update() == before


def test_missing_state(workspace, capsys):
    """Without its state, the tool doesn't touch `data/`."""
    Path(".notion-mirror/state.json").unlink()
    assert run([]) == 1
    assert ".notion-mirror/state.json" in capsys.readouterr().err
    assert "A.md" in files()


# Progress


def test_progress_in_a_log(workspace, monkeypatch, capsys):
    """Outside a terminal, there's a line per phase, and one with the numbers now and then."""
    capsys.readouterr()
    assert run([]) == 0
    lines = [line.split("  ", 1) for line in capsys.readouterr().err.splitlines()]
    assert [text for _, text in lines] == [
        "Reading Notion",
        "Writing the mirror",
        "Committing and pushing",
    ]
    assert all(duration.startswith("00:00:0") for duration, _ in lines)
    monkeypatch.setattr("notion_mirror.export.PROGRESS_INTERVAL", 0)
    assert run([]) == 0
    assert "  4 pages, 0 databases, 0 rows\n" in capsys.readouterr().err


def test_progress_in_a_terminal(workspace, monkeypatch, capsys):
    """In a terminal, a single line changes."""
    capsys.readouterr()
    monkeypatch.setattr("sys.stderr.isatty", lambda: True)
    assert run([]) == 0
    error = capsys.readouterr().err
    assert "\r4 pages, 0 databases, 0 rows" in error
    assert error.count("\n") == 1
