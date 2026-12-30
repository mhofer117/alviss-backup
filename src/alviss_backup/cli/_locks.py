import os
from pathlib import Path
from typing import Self

import typer

from alviss_backup.constants import target_id_file
from alviss_backup.logging import log
from alviss_backup.state import BackupTarget
from alviss_backup.util import DirectoryLock, FileLock


class Locks:
    """Prevents that multiple processes modify the same state file, target or source. Released when the context is left."""

    def __init__(self):
        self._locks: dict[str, FileLock] = {}

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_):
        for lock in self._locks.values():
            lock.release()
        self._locks = {}

    def add_state_file(self, state_file: Path):
        """To be called before the state is loaded, or it may be outdated."""
        # the state file itself is replaced when saving, which would detach the lock
        path = f"{state_file.absolute()}.lock"
        try:
            self._add(path, f"state file {state_file}")
        except OSError as error:
            log.error(f"cannot create lock file {path}: {error}")
            raise typer.Exit(1) from error

    def add_targets(self, targets: list[BackupTarget]):
        for target in targets:
            if target.is_available():
                self.add_target(target)

    def add_target(self, target: BackupTarget):
        try:
            self._add(target.absolute(target_id_file), f"target {target.name} at {target.root}")
        except OSError as error:
            log.warning(f"cannot lock target {target.name} at {target.root}: {error}")

    def add_source(self, root: str):
        """Files which are not restored yet must not be taken as deleted. Multiple backups may read the source, however."""
        self._add_directory(DirectoryLock(root, is_shared=True), f"source {root}")

    def add_destination(self, root: str):
        """Also excludes a backup of this directory which uses another state file and other targets."""
        self._add_directory(DirectoryLock(root), f"destination {root}")

    def _add_directory(self, lock: DirectoryLock, description: str):
        try:
            self._acquire(lock, description)
        except OSError as error:
            log.warning(f"cannot lock {description}: {error}")

    def _add(self, path: str, description: str):
        path = os.path.realpath(path)
        if path not in self._locks:
            self._acquire(FileLock(path), description)

    def _acquire(self, lock: FileLock, description: str):
        try:
            lock.acquire()
        except BlockingIOError as error:
            log.error(f"{description} is in use by another alviss process")
            raise typer.Exit(1) from error
        self._locks[lock.path] = lock
