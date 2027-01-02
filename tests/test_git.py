"""Git commands on real temporary repos."""

import subprocess
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from notion_mirror.repo import git
from notion_mirror.repo.git import GitError


def run_git(*arguments: str, folder: Path | None = None) -> str:
    """Run Git like the user does, and return its output."""
    result = subprocess.run(["git", *arguments], cwd=folder, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def write(path: str, text: str = "x\n", folder: Path = Path()) -> None:
    """Write a file, and its folder if needed."""
    (folder / path).parent.mkdir(parents=True, exist_ok=True)
    (folder / path).write_text(text)


def committed(revision: str = "HEAD") -> list[str]:
    """Return the paths of all files in a commit."""
    names = run_git("ls-tree", "-r", "-z", "--name-only", revision)
    return names.rstrip("\0").split("\0")


@pytest.fixture
def remote(tmp_path_factory) -> Path:
    """The data repo has one commit and a remote. Return another clone of it."""
    folder = tmp_path_factory.mktemp("remote")
    run_git("init", "--bare", "--quiet", "--initial-branch=main", str(folder / "origin"))
    write(".notion-mirror/settings.yaml", "a: 1\n")
    write("data/A.md")
    run_git("add", ".")
    run_git("commit", "-m", "First")
    run_git("remote", "add", "origin", str(folder / "origin"))
    run_git("push", "--set-upstream", "origin", "main")
    run_git("clone", "--quiet", str(folder / "origin"), str(folder / "other"))
    return folder / "other"


def push_from(other: Path, path: str, text: str) -> None:
    """Change a file in the other clone, and push it."""
    write(path, text, other)
    run_git("add", ".", folder=other)
    run_git("commit", "-m", "Other", folder=other)
    run_git("push", folder=other)


def test_not_a_repo(tmp_path_factory, monkeypatch):
    """A folder without Git, or below the root of a repo, is refused."""
    Path("below").mkdir()
    for folder in (tmp_path_factory.mktemp("empty"), Path("below").absolute()):
        monkeypatch.chdir(folder)
        with pytest.raises(GitError, match="root of a Git repo"):
            git.check()


def test_unusual_states():
    """A detached HEAD or a merge in progress is refused."""
    git.check()
    write("a")
    run_git("add", ".")
    run_git("commit", "-m", "1")
    run_git("checkout", "--detach")
    with pytest.raises(GitError, match="detached"):
        git.check()
    run_git("switch", "main")
    Path(".git/MERGE_HEAD").write_text(run_git("rev-parse", "HEAD"))
    with pytest.raises(GitError, match="merge is in progress"):
        git.check()


def test_commit_only_the_files_of_the_tool():
    """Changes of the user stay as they are, staged or not. A `.gitignore` doesn't hide pages."""
    for path in ("mine.txt", "staged.txt", "data/.DS_Store", "data/build/A [1].md"):
        write(path)
    write(".gitignore", "build/\n")
    write("data/.gitkeep", "")
    write("data/_emojis.tsv")
    write(".notion-mirror/state.json")
    write(".notion-mirror/raw/1.json")
    run_git("add", "staged.txt")
    assert git.commit("Tool")
    assert committed() == [
        ".notion-mirror/state.json",
        "data/.gitkeep",
        "data/_emojis.tsv",
        "data/build/A [1].md",
    ]
    assert run_git("status", "--short").splitlines() == [
        "A  staged.txt",
        "?? .gitignore",
        "?? .notion-mirror/raw/",
        "?? data/.DS_Store",
        "?? mine.txt",
    ]


def test_commit_deletions_and_nothing():
    """A deleted file disappears. Without changes, there's no commit."""
    write("data/A.md")
    write("data/B.md")
    assert git.commit("1")
    Path("data/A.md").unlink()
    assert git.commit("2")
    assert committed() == ["data/B.md"]
    assert not git.commit("3")
    assert run_git("log", "--format=%s").splitlines() == ["2", "1"]
    assert run_git("status", "--short") == ""


def test_new_case(monkeypatch):
    """If only the case of a name changes, Git's file name changes too, like on macOS."""
    run_git("config", "core.ignorecase", "true")
    write("data/Ideas.md")
    write("data/Ideas/A.md")
    git.commit("1")
    Path("data/Ideas.md").rename("data/ideas.md")
    Path("data/Ideas").rename("data/ideas")
    assert git.commit("2")
    assert committed() == ["data/ideas.md", "data/ideas/A.md"]
    assert run_git("status", "--short") == ""


def test_without_remote():
    """Nothing to pull or push."""
    write("data/A.md")
    git.pull()
    git.commit("1")
    git.push()


def test_pull_and_push(remote):
    """The run gets the changes of the user, keeps the local ones, and pushes its commit."""
    push_from(remote, ".notion-mirror/settings.yaml", "a: 2\n")
    write("data/A.md", "leftover\n")
    git.pull()
    assert Path(".notion-mirror/settings.yaml").read_text() == "a: 2\n"
    assert Path("data/A.md").read_text() == "leftover\n"
    git.commit("Tool")
    git.push()
    run_git("pull", folder=remote)
    assert (remote / "data/A.md").read_text() == "leftover\n"


def test_push_after_a_change_on_the_remote(remote):
    """If the push is refused, the commit goes after the new ones."""
    write("data/A.md", "new\n")
    git.commit("Tool")
    push_from(remote, ".notion-mirror/settings.yaml", "a: 2\n")
    git.push()
    assert run_git("log", "origin/main", "--format=%s").splitlines() == ["Tool", "Other", "First"]


def test_push_what_an_interrupted_run_left(remote):
    """A commit of the tool is pushed later, but not the commits of the user alone."""
    write("mine.txt")
    run_git("add", "mine.txt")
    run_git("commit", "-m", "Mine")
    git.push()
    assert run_git("log", "origin/main", "--format=%s") == "First"
    write("data/A.md", "new\n")
    git.commit("Tool")
    git.push()
    assert run_git("log", "origin/main", "--format=%s").splitlines() == ["Tool", "Mine", "First"]


def test_no_network_yet(remote, monkeypatch):
    """After waking up, a computer needs some time to find the remote."""
    push_from(remote, ".notion-mirror/settings.yaml", "a: 2\n")
    origin = run_git("remote", "get-url", "origin")
    run_git("remote", "set-url", "origin", "/nowhere")
    # Another error that needs no network, neither here nor on GitHub.
    monkeypatch.setattr(git, "OFFLINE_ERROR", "not appear to be a git repository")
    pauses = []

    def wait(seconds: float) -> None:
        """Get the network back at the second pause."""
        pauses.append(seconds)
        if len(pauses) == 2:
            run_git("remote", "set-url", "origin", origin)

    monkeypatch.setattr(git.time, "sleep", wait)
    git.pull()
    assert pauses == [git.OFFLINE_PAUSE] * 2
    assert Path(".notion-mirror/settings.yaml").read_text() == "a: 2\n"
    run_git("remote", "set-url", "origin", "/nowhere")
    monkeypatch.setattr(git, "MAX_OFFLINE_SECONDS", -1)
    with pytest.raises(GitError, match="not appear"):
        git.pull()


def test_commits_behind_and_last_change(remote):
    """Only the commits of the remote count as behind, and only those of the tool as change."""
    assert git.last_change() is None
    write("data/A.md", "new\n")
    git.commit(f"{git.COMMIT_PREFIX} 1.0: 1 updated")
    changed = git.last_change()
    assert changed is not None
    assert git.commits_behind() == 0
    push_from(remote, ".notion-mirror/settings.yaml", "a: 2\n")
    push_from(remote, ".notion-mirror/settings.yaml", "a: 3\n")
    assert git.commits_behind() == 2
    assert git.last_change() == changed


def test_last_change_with_former_name(remote, monkeypatch):
    """Older commits of the tool have another capitalization. Those of the user don't count."""
    time = "2026-12-26T12:00:00+01:00"
    monkeypatch.setenv("GIT_COMMITTER_DATE", time)
    write("data/A.md", "new\n")
    git.commit("Notion mirror 0.1.0: 1 updated")
    monkeypatch.delenv("GIT_COMMITTER_DATE")
    write(".notion-mirror/settings.yaml", "a: 2\n")
    run_git("commit", "-a", "-m", "My Notion mirror settings")
    assert git.last_change() == datetime.fromisoformat(time)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/ppo/notion",
        "https://user:secret@example.com/ppo/notion.git",
        "ssh://git@example.com:22/ppo/notion.git",
        "git@example.com:ppo/notion.git",
    ],
)
def test_public_remote(http, url):
    """A remote is public if it can be read without login. The login isn't in the address."""
    run_git("config", "remote.origin.url", url)
    route = http.get("https://example.com/ppo/notion.git/info/refs?service=git-upload-pack")
    route.respond(headers={"Content-Type": "application/x-git-upload-pack-advertisement"})
    assert git.public_url() == "https://example.com/ppo/notion"
    route.respond(401)
    assert git.public_url() is None
    route.respond(html="Please log in")
    assert git.public_url() is None
    route.mock(side_effect=httpx.ConnectError)
    assert git.public_url() is None


def test_no_public_remote():
    """Without a remote, or with one in a folder, there's nothing to ask."""
    assert git.public_url() is None
    run_git("config", "remote.origin.url", "/Volumes/nas/notion.git")
    assert git.public_url() is None


def test_conflict_between_commits(remote):
    """The rebase is undone, and the message comes from Git."""
    write("data/A.md", "here\n")
    git.commit("Tool")
    push_from(remote, "data/A.md", "there\n")
    with pytest.raises(GitError, match="CONFLICT|could not apply"):
        git.pull()
    git.check()
    assert Path("data/A.md").read_text() == "here\n"


def test_conflict_with_local_changes(remote):
    """Git only warns in this case, but the run must stop."""
    write("data/A.md", "here\n")
    push_from(remote, "data/A.md", "there\n")
    with pytest.raises(GitError, match="data/A.md"):
        git.pull()
