"""Back to the initial state of a data repo."""

import shutil
from pathlib import Path

from notion_mirror.export import check_data, create_folders, unknown_files
from notion_mirror.render.links import DATA_DIR
from notion_mirror.repo import git
from notion_mirror.repo.cache import IGNORE_FILE, LOCK_FILE, RAW_DIR, lock
from notion_mirror.repo.files import FILES_DIR
from notion_mirror.repo.quarantine import move_to_quarantine
from notion_mirror.repo.state import STATE_FILE, load_state, tool_version


def wipe() -> list[str]:
    """Delete the mirror. Return the files that aren't from Notion, moved to `quarantine/`."""
    git.check()
    with lock():
        git.pull()
        state = load_state()
        check_data(state)
        unknown = sorted(unknown_files(state or {}))
        move_to_quarantine(unknown)
        for folder in (Path(DATA_DIR), FILES_DIR):
            _empty(folder, keep={git.GITKEEP})
        _empty(RAW_DIR, keep={LOCK_FILE.name, IGNORE_FILE.name})
        # Last: after an interruption, the state still says which files the tool wrote.
        STATE_FILE.unlink(missing_ok=True)
        create_folders()
        note = f", {len(unknown)} unknown" if unknown else ""
        git.commit(f"{git.COMMIT_PREFIX} {tool_version()}: wiped{note}")
        git.push()
    return unknown


def _empty(folder: Path, keep: set[str]) -> None:
    """Delete everything in a folder, except the files with these names."""
    if not folder.exists():
        return
    for path in folder.iterdir():
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        elif path.name not in keep:
            path.unlink()
