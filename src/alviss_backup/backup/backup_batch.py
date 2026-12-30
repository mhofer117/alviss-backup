import logging
import os
from collections.abc import Callable
from copy import copy

from alviss_backup.state import BackupState, BackupTarget, FileNode
from alviss_backup.util import CopyBatch, remove_directory, set_permissions

log = logging.getLogger("rich")


class BackupBatch(CopyBatch[tuple[FileNode, FileNode]]):
    """Copies files to a target and adds them to its tree. Each file comes with its original in the source tree."""

    def __init__(self, target: BackupTarget, failed: list[str], check_source: Callable[[], None]):
        """check_source has to abort if the source is offline, it is called if a source file is missing."""
        super().__init__()
        self.target = target
        self.check_source = check_source
        self.failed = failed

    def add(self, src: str, file: FileNode, original: FileNode, progress: Callable[[int], None] | None = None):
        """Copies src to the target, it gets its final name with the next commit."""
        if self._is_vanished(src):
            log.warning(f"deleted since the scan, skipping: {src}")
            return
        if os.path.lexists(src) and not os.path.isfile(src) and not os.path.islink(src):
            # not a failure, it is a special file like a pipe
            log.warning(f"not a file or symlink, skipping: {src}")
            return
        dst = self.target.absolute(file.path)
        if os.path.isdir(dst) and not os.path.islink(dst):
            if os.listdir(dst):
                log.warning(f"dst is a directory with content, cannot copy file to: {dst}")
                self._add_failed(file)
                return
            remove_directory(dst)
        if self._is_occupied(dst):
            self._add_failed(file)
            return
        try:
            self._copy(src, dst, (file, original), file.size, file.mtime, progress)
        except OSError as error:
            log.error(f"copy failed for {src}: {error}", exc_info=False)
            if not self._is_vanished(src):  # not a failure if it vanished in the meantime
                self._add_failed(file)
            return
        self._commit_if_full()

    def _is_available(self) -> bool:
        return self.target.is_available()

    def _complete(self, temporary: str, dst: str, item: tuple[FileNode, FileNode]):
        file, original = item
        if self._is_occupied(dst):
            raise FileExistsError("not overwriting an existing file")
        set_permissions(temporary, file.mode, file.uid, file.gid)
        os.replace(temporary, dst)
        original.state = BackupState.BACKED_UP
        file.state = BackupState.BACKED_UP
        self.target.add_node(copy(file))

    def _on_error(self, item: tuple[FileNode, FileNode], error: OSError):
        file, _ = item
        log.error(f"copy failed for {file.path}: {error}", exc_info=False)
        self._add_failed(file)

    def _is_vanished(self, src: str) -> bool:
        """Whether a source file was deleted. Aborts if it is missing because the source is offline."""
        try:
            os.lstat(src)
            return False
        except (FileNotFoundError, NotADirectoryError):
            self.check_source()
            return True
        except OSError:
            return False  # e.g. a disk error, copying it will fail

    def _is_occupied(self, dst: str) -> bool:
        """Old versions are removed before, so nothing exists at dst unless the target cannot distinguish the names."""
        if not os.path.lexists(dst):
            return False
        log.error(
            f'"{dst}" already exists in target {self.target.name}. '
            f"Its file system may not distinguish upper and lower case or different forms of accented characters"
        )
        return True

    def _add_failed(self, file: FileNode):
        self.failed.append(f"{file.path} ({self.target.name})")
