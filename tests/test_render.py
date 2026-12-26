"""Rendering of a whole mirror, from `.raw/` to the files."""

import json
from pathlib import Path

import httpx
import pytest
from conftest import WORKSPACE, in_page, in_source, make_id, rich_text, short_id, url

from notion_mirror.cli import run
from notion_mirror.repo.cache import RawCache

GOLDEN = Path(__file__).parent / "golden"
HOSTED = "https://prod-files-secure.s3.us-west-2.amazonaws.com"


@pytest.fixture(autouse=True)
def token():
    """Create a `.env` with a token, and settings without speed limit."""
    Path(".env").write_text("NOTION_TOKEN=secret\n")
    Path("settings.yaml").write_text("api:\n  requests_per_second: 100000\n")


def output() -> dict[str, str]:
    """Return the text of all files that the tool wrote, by path."""
    files = sorted(str(path) for path in Path("pages").rglob("*") if path.is_file())
    return {path: Path(path).read_text("utf-8") for path in files}


def test_kitchen_sink(request):
    """The output of the Kitchen Sink is the expected one (see `testing.md`)."""
    fixture = json.loads((GOLDEN / "kitchen-sink.json").read_text("utf-8"))
    cache = RawCache()
    for entry in fixture["entries"]:
        cache.save(entry)
    cache.save_emojis(fixture["emojis"])
    Path("files").mkdir()
    for path in fixture["files"]:
        Path("files", path).touch()

    assert run(["--render-only"]) == 0
    files = output() | {"emojis.tsv": Path("emojis.tsv").read_text("utf-8")}
    text = "\n".join(f"═══ {path} ═══\n{content}" for path, content in files.items())
    expected = GOLDEN / "kitchen-sink.txt"
    if request.config.getoption("--update-golden"):
        expected.write_text(text, "utf-8")
    assert text == expected.read_text("utf-8")


def test_run_writes_the_files(notion):
    """A run reads Notion and writes the pages, the database and its rows."""
    notion.page(1, WORKSPACE, f'<database url="{url(5)}">Tasks</database>', search=True)
    done = {"id": "a%3Ab", "type": "checkbox", "checkbox": True}
    title = {"id": "title", "type": "title", "title": rich_text("Row")}
    row = notion.page(3, in_source(6), "Text", properties={"Done": done, "Name": title})
    notion.database(5, in_page(1), rows=[row])
    assert run([]) == 0
    files = output()
    assert list(files) == [
        "pages/Page 1.md",
        "pages/Page 1/Database 5.tsv",
        "pages/Page 1/Database 5.yaml",
        "pages/Page 1/Database 5/Row.md",
    ]
    assert "[Database 5](<Page 1/Database 5.tsv>)" in files["pages/Page 1.md"]
    assert files["pages/Page 1/Database 5.tsv"].splitlines() == [
        "Name\tDone\t_file\t_id\t_created\t_updated",
        f"Row\ttrue\tDatabase 5/Row.md\t{short_id(3)}\t2026-12-24T09:00:00Z\t2026-12-24T10:00:00Z",
    ]
    assert "\nName: Row\nDone: true\n" in files["pages/Page 1/Database 5/Row.md"]
    assert Path("emojis.tsv").read_text() == "name\tfile\tid\n"


def test_old_files_disappear(notion):
    """The files of a page that has a new name or is gone don't stay."""
    notion.page(1, WORKSPACE, f'<page url="{url(2)}">Two</page>', search=True)
    notion.page(2, in_page(1))
    run([])
    assert list(output()) == ["pages/Page 1.md", "pages/Page 1/Page 2.md"]
    title = {"title": {"id": "title", "type": "title", "title": rich_text("page 1")}}
    notion.page(1, WORKSPACE, properties=title)
    notion.in_search.clear()
    notion.in_search.append(notion.objects[f"/pages/{short_id(1)}"])
    run([])
    assert [path.name for path in Path("pages").iterdir()] == ["page 1.md"]


def test_foreign_files_are_never_deleted(notion, capsys):
    """If `pages/` contains something else, the run stops and changes nothing there."""
    notion.page(1, WORKSPACE, search=True)
    run([])
    for name in ("index.tsx", "notes.md"):
        path = Path("pages", name)
        path.write_text("# Mine")
        before = output()
        assert run([]) == 1
        assert name in capsys.readouterr().err
        assert output() == before
        path.unlink()
    Path("pages/.DS_Store").touch()
    assert run([]) == 0


def test_render_only(notion, capsys):
    """`--render-only` doesn't call Notion and needs no token."""
    notion.page(1, WORKSPACE, "<b>Text</b>", search=True)
    run([])
    expected = output()
    Path("pages/Page 1.md").unlink()
    Path(".env").unlink()
    notion.requests.clear()
    assert run(["--render-only"]) == 0
    assert output() == expected
    assert notion.requests == []
    assert "2 files written" in capsys.readouterr().out


def test_render_only_without_content(capsys):
    """Without anything in `.raw/`, nothing changes."""
    assert run(["--render-only"]) == 1
    assert "nothing to render" in capsys.readouterr().err


def test_render_only_with_a_page():
    """`--render-only` renders everything, so `PAGE` is a usage error."""
    with pytest.raises(SystemExit) as error:
        run(["--render-only", make_id(1)])
    assert error.value.code == 2


def test_large_file(notion, http):
    """The size stays known without network. In a table, the link leads to the row."""
    Path("settings.yaml").write_text("files:\n  max_size_mb: 1\n")
    source = f"{HOSTED}/{make_id(9)}/a.mp4"
    http.get(url__startswith=HOSTED).mock(return_value=httpx.Response(200, content=b"x" * 2**21))
    file = {"type": "file", "file": {"url": f"{source}?X-Amz=1"}}
    properties = {
        "Name": {"id": "title", "type": "title", "title": rich_text("Row")},
        "Done": {"id": "a%3Ab", "type": "files", "files": [file]},
    }
    row = notion.page(3, in_source(6), f'<video source="{source}?s=1" />', properties=properties)
    notion.page(1, WORKSPACE, f'<database url="{url(5)}">Tasks</database>', search=True)
    notion.database(5, in_page(1), rows=[row])
    for arguments in ([], ["--render-only"]):
        assert run(arguments) == 0
        files = output()
        assert f"[a.mp4 (2 MB)](<{url(3)}>)" in files["pages/Page 1/Database 5/Row.md"]
        assert f'\t["{url(3)}"]\t' in files["pages/Page 1/Database 5.tsv"]


def test_missing_file(notion, http):
    """A file that wasn't downloaded leads to its page in Notion."""
    source = f"{HOSTED}/{make_id(9)}/a.png"
    http.get(url__startswith=HOSTED).mock(return_value=httpx.Response(403))
    notion.page(1, WORKSPACE, f'<image source="{source}?X-Amz=1" />', search=True)
    assert run([]) == 1
    assert f"[a.png](<{url(1)}>)" in output()["pages/Page 1.md"]
