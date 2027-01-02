"""Git in the data repo: creation, pull before a run, commit and push after it."""

import logging
import os
import re
import subprocess
import time
from collections.abc import Iterable, Iterator
from datetime import datetime
from pathlib import Path

import httpx

from notion_mirror.render.links import DATA_DIR
from notion_mirror.repo.files import FILES_DIR
from notion_mirror.repo.quarantine import QUARANTINE_DIR
from notion_mirror.repo.state import STATE_FILE

# Only these are committed. Everything else belongs to the user.
# Never the whole folder of the tool, because `raw/` is in it.
TOOL_PATHS = (DATA_DIR, str(FILES_DIR), str(STATE_FILE), str(QUARANTINE_DIR))
GITKEEP = ".gitkeep"
# The messages of all commits of the tool start with this, except the one of `init`.
COMMIT_PREFIX = "Notion Mirror"

# A computer that just woke up has no network yet.
MAX_OFFLINE_SECONDS = 5 * 60
OFFLINE_PAUSE = 10
OFFLINE_ERROR = "Could not resolve host"  # From curl, and from ssh with “hostname”.

# `https://host/path`, `ssh://git@host/path` or `git@host:path`.
_REMOTE_URL = re.compile(
    r"(?:(?:https?|ssh)://(?:[^@/]+@)?(?P<host>[^/:]+)(?::\d+)?/|[^@/]+@(?P<ssh_host>[^/:]+):)"
    r"(?P<path>.+?)(?:\.git)?/?"
)

_IN_PROGRESS = {
    "rebase-merge": "rebase",
    "rebase-apply": "rebase",
    "MERGE_HEAD": "merge",
    "CHERRY_PICK_HEAD": "cherry-pick",
}

log = logging.getLogger(__name__)


class GitError(Exception):
    """The data repo isn't in a usable state, or a Git command failed."""


def check() -> None:
    """Refuse to run if the current folder isn't a Git repo in a normal state."""
    check_root()
    for name, action in _IN_PROGRESS.items():
        if _git_path(name).exists():
            raise GitError(f"a {action} is in progress: finish or abort it first")
    if _run("symbolic-ref", "--quiet", "HEAD", check=False).returncode:
        raise GitError("HEAD is detached: switch to a branch first")
    _check_conflicts()


def check_root() -> None:
    """Refuse any other folder than the root of a Git repo."""
    root = _run("rev-parse", "--show-toplevel", check=False)
    if root.returncode or not Path(_text(root)).samefile(Path.cwd()):
        raise GitError("this folder isn't the root of a Git repo")


def create() -> None:
    """Make the current folder a Git repo, if it isn't one yet."""
    if not Path(".git").exists():
        _run("init", "--quiet", "--initial-branch=main")


def is_clean(*paths: str) -> bool:
    """Say if the current folder is a Git repo where these files have no uncommitted changes."""
    return Path(".git").exists() and not _text(_run("status", "--porcelain", "--", *paths))


def committed_text(path: str) -> str | None:
    """Return the text of a file in the last commit, or None if it isn't there."""
    result = _run("show", f"HEAD:./{path}", check=False)
    return None if result.returncode else result.stdout.decode()


def commit_new(message: str, paths: Iterable[str], changed: Iterable[str] = ()) -> None:
    """Commit those of the given files that Git doesn't know yet, and the changed ones."""
    new = _text(_run("ls-files", "--others", "--", *paths)).splitlines()
    if files := {*new, *changed}:
        _run("add", "--force", "--", *files)
        _run("commit", "--quiet", "-m", message, "--", *files)


def push_branch() -> None:
    """Push the current branch to `origin`, and make it follow that branch from now on."""
    _run("push", "--quiet", "--set-upstream", "origin", "HEAD")


def pull() -> None:
    """Get the commits of the remote, if there's one. The local ones come after them."""
    if not _has_upstream():
        return
    offline_since: float | None = None
    while True:
        try:
            _run("pull", "--rebase", "--autostash", "--quiet")
            break
        except GitError as error:
            if any(_git_path(name).exists() for name in ("rebase-merge", "rebase-apply")):
                _run("rebase", "--abort")
            if OFFLINE_ERROR not in str(error):
                raise
            now = time.monotonic()
            if offline_since is None:
                offline_since = now
                log.warning("No connection to the Git remote, trying again for some minutes")
            if now - offline_since > MAX_OFFLINE_SECONDS:
                raise
            time.sleep(OFFLINE_PAUSE)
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


def commits_behind() -> int:
    """Ask the remote, and return the number of its commits that aren't here."""
    if not _has_upstream():
        return 0
    _run("fetch", "--quiet")
    return int(_text(_run("rev-list", "--count", "HEAD..@{upstream}")))


def last_change() -> datetime | None:
    """Return the time of the last commit of the tool, or None if there's none yet."""
    command = (
        "log",
        "-1",
        "--format=%cI",
        f"--grep=^{COMMIT_PREFIX} ",
        "--regexp-ignore-case",  # Older commits say “Notion mirror”.
    )
    result = _run(*command, check=False)  # Without any commit, Git fails.
    return datetime.fromisoformat(text) if (text := _text(result)) else None


def public_url() -> str | None:
    """Return the address of `origin` if anyone can read it. If that's unknown, return None."""
    remote = _text(_run("config", "--get", "remote.origin.url", check=False))
    if not (match := _REMOTE_URL.fullmatch(remote)):
        return None
    url = f"https://{match['host'] or match['ssh_host']}/{match['path']}"
    try:
        # What Git asks first when it reads a repo, but without any login.
        response = httpx.get(
            f"{url}.git/info/refs?service=git-upload-pack", follow_redirects=True, timeout=10
        )
    except httpx.HTTPError:
        return None
    is_repo = "git-upload-pack" in response.headers.get("Content-Type", "")
    return url if response.is_success and is_repo else None


def is_ignored(path: Path) -> bool:
    """Say if a `.gitignore` keeps a file out of the commits."""
    # This command refuses the literal paths of `_run`.
    env = {"GIT_LITERAL_PATHSPECS": "0"}
    return _run("check-ignore", "--quiet", str(path), env=env, check=False).returncode == 0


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
