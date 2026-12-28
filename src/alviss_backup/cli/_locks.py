import os
from pathlib import Path
from typing import Dict, List

import typer

from alviss_backup.constants import target_id_file
from alviss_backup.logging import log
from alviss_backup.state import BackupTarget
from alviss_backup.util import FileLock


class Locks:
    """Prevents that multiple processes modify the same state file or target. Released when the context is left."""

    def __init__(self):
        self._locks: Dict[str, FileLock] = {}

    def __enter__(self) -> 'Locks':
        return self

    def __exit__(self, *_):
        for lock in self._locks.values():
            lock.release()
        self._locks = {}

    def add_state_file(self, state_file: Path):
        """To be called before the state is loaded, or it may be outdated."""
        # the state file itself is replaced when saving, which would detach the lock
        path = f'{state_file.absolute()}.lock'
        try:
            self._add(path, f'state file {state_file}')
        except OSError as error:
            log.error(f'cannot create lock file {path}: {error}')
            raise typer.Exit(1) from error

    def add_targets(self, targets: List[BackupTarget]):
        for target in targets:
            if target.is_available():
                self.add_target(target)

    def add_target(self, target: BackupTarget):
        try:
            self._add(target.absolute(target_id_file), f'target {target.name} at {target.root}')
        except OSError as error:
            log.warning(f'cannot lock target {target.name} at {target.root}: {error}')

    def _add(self, path: str, description: str):
        path = os.path.realpath(path)
        if path in self._locks:
            return
        lock = FileLock(path)
        try:
            lock.acquire()
        except BlockingIOError as error:
            log.error(f'{description} is in use by another alviss-backup process')
            raise typer.Exit(1) from error
        self._locks[path] = lock
