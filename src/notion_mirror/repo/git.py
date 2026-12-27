"""Git in the data repo: creation, pull before a run, commit and push after it."""

import os
import subprocess
from collections.abc import Iterable, Iterator
from pathlib import Path

from notion_mirror.repo.quarantine import QUARANTINE_DIR
from notion_mirror.repo.state import STATE_FILE

# Only these are committed. Everything else belongs to the user.
TOOL_PATHS = ("pages", "files", "emojis.tsv", str(STATE_FILE), str(QUARANTINE_DIR))
GITKEEP = ".gitkeep"

_IN_PROGRESS = {
    "rebase-merge": "rebase",
    "rebase-apply": "rebase",
    "MERGE_HEAD": "merge",
    "CHERRY_PICK_HEAD": "cherry-pick",
}


class GitError(Exception):
    """The data repo isn't in a usable state, or a Git command failed."""


def check() -> None:
    """Refuse to run if the current folder isn't a Git repo in a normal state."""
    root = _run("rev-parse", "--show-toplevel", check=False)
    if root.returncode or not Path(_text(root)).samefile(Path.cwd()):
        raise GitError("this folder isn't the root of a Git repo")
    for name, action in _IN_PROGRESS.items():
        if _git_path(name).exists():
            raise GitError(f"a {action} is in progress: finish or abort it first")
    if _run("symbolic-ref", "--quiet", "HEAD", check=False).returncode:
        raise GitError("HEAD is detached: switch to a branch first")
    _check_conflicts()


def create() -> None:
    """Make the current folder a Git repo, if it isn't one yet."""
    if not Path(".git").exists():
        _run("init", "--quiet", "--initial-branch=main")


def commit_new(message: str, paths: Iterable[str]) -> None:
    """Commit those of the given files that Git doesn't know yet, and nothing else."""
    if new := _text(_run("ls-files", "--others", "--", *paths)).splitlines():
        _run("add", "--force", "--", *new)
        _run("commit", "--quiet", "-m", message, "--", *new)


def push_branch() -> None:
    """Push the current branch to `origin`, and make it follow that branch from now on."""
    _run("push", "--quiet", "--set-upstream", "origin", "HEAD")


def pull() -> None:
    """Get the commits of the remote, if there's one. The local ones come after them."""
    if not _has_upstream():
        return
    try:
        _run("pull", "--rebase", "--autostash", "--quiet")
    except GitError:
        if any(_git_path(name).exists() for name in ("rebase-merge", "rebase-apply")):
            _run("rebase", "--abort")
        raise
    _check_conflicts()  # Git only warns if the local changes conflict with the new commits.


def commit(message: str) -> bool:
    """Commit the files of the tool, and nothing else. Return False if nothing changed.

    `git commit -- <paths>` isn't used: where the file system ignores the case, it doesn't see
    that only the case of a name changed. A separate index leaves out what the user has staged.
    """
    index = _git_path("notion-mirror-index")
    index.unlink(missing_ok=True)
    env = {"GIT_INDEX_FILE": str(index)}
    has_commits = not _run("rev-parse", "--verify", "--quiet", "HEAD", check=False).returncode
    try:
        if has_commits:
            _run("read-tree", "HEAD", env=env)
        _stage(env)
        if (
            has_commits
            and not _run("diff", "--cached", "--quiet", "HEAD", env=env, check=False).returncode
        ):
            return False
        _run("commit", "--quiet", "-m", message, env=env)
    finally:
        index.unlink(missing_ok=True)
    _stage({})  # The user's index must contain the new commit too.
    return True


def push() -> None:
    """Push if there are commits of the tool, also those of an interrupted run."""
    if not _has_upstream():
        return
    if _text(_run("rev-list", "--count", "@{upstream}..HEAD", "--", *TOOL_PATHS)) == "0":
        return
    if _run("push", "--quiet", check=False).returncode:
        pull()
        _run("push", "--quiet")


def _stage(env: dict[str, str]) -> None:
    """Make an index contain exactly the files of the tool that are on the disk."""
    on_disk = set(_tool_files())
    tracked = _run("ls-files", "-z", "--", *TOOL_PATHS, env=env).stdout.decode().split("\0")
    gone = {path for path in tracked if path} - on_disk
    # First: Git keeps the old case of a name as long as the index contains it.
    _run("update-index", "--force-remove", "-z", "--stdin", env=env, paths=gone)
    # Forced: a rule of a `.gitignore` could match the title of a page.
    add = ("add", "--force", "--pathspec-from-file=-", "--pathspec-file-nul")
    if on_disk:
        _run(*add, env=env, paths=on_disk)


def _tool_files() -> Iterator[str]:
    """Yield the files of the tool on the disk, with the real case of their names."""
    for tool_path in TOOL_PATHS:
        if Path(tool_path).is_file():
            yield tool_path
        for folder, _, names in os.walk(tool_path):
            for name in names:
                if name == GITKEEP or not name.startswith("."):
                    yield Path(folder, name).as_posix()


def unpushed() -> bool:
    """Say if the remote misses something: changes that aren't committed, or commits."""
    if _text(_run("status", "--porcelain")):
        return True
    return _has_upstream() and _text(_run("rev-list", "--count", "@{upstream}..HEAD")) != "0"


def _check_conflicts() -> None:
    """Refuse to run if files contain a conflict that isn't resolved."""
    if conflicts := _text(_run("diff", "--name-only", "--diff-filter=U")):
        raise GitError(f"conflicts to resolve first:\n{conflicts}")


def _has_upstream() -> bool:
    """Say if the current branch follows a branch of a remote."""
    result = _run("rev-parse", "--verify", "--quiet", "@{upstream}", check=False)
    return result.returncode == 0


def _git_path(name: str) -> Path:
    """Return the path of a file in `.git/`."""
    return Path(_text(_run("rev-parse", "--git-path", name)))


def _text(result: subprocess.CompletedProcess[bytes]) -> str:
    """Return the output of a command as text."""
    return result.stdout.decode().strip()


def _run(
    *arguments: str,
    env: dict[str, str] | None = None,
    paths: set[str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[bytes]:
    """Run a Git command. `paths` go to its input, `env` is added to the environment."""
    result = subprocess.run(
        ["git", *arguments],
        input="".join(f"{path}\0" for path in sorted(paths or ())).encode(),
        capture_output=True,
        # A title can contain characters with a meaning in Git's paths, like `[`.
        env={**os.environ, "GIT_LITERAL_PATHSPECS": "1", **(env or {})},
    )
    if check and result.returncode:
        message = result.stderr.decode().strip() or _text(result)
        raise GitError(f"`git {arguments[0]}` failed:\n{message}")
    return result
