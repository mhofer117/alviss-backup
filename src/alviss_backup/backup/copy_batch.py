import logging
import os
import stat
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from copy import copy
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from alviss_backup.constants import copy_staging_prefix
from alviss_backup.state import BackupState, BackupTarget, FileNode
from alviss_backup.util import flush_drive_cache, remove_directory, remove_file, set_permissions

log = logging.getLogger("rich")

# a batch is completed after this many files or seconds, whatever comes first
batch_max_files = 1000
batch_max_seconds = 10
# syncing many files at once is much faster than one after another
sync_threads = 64


@dataclass
class PendingCopy:
    """A copied file which still has its temporary name."""
    temporary: str
    dst: str
    file: FileNode
    original: FileNode  # the node in the source tree


class CopyBatch:
    """Copies files to a target under temporary names. They are only renamed once they are safely on disk,
    so that a file with its final name is always complete, even after a power loss."""

    def __init__(self, target: BackupTarget, failed: List[str], check_source: Callable[[], None]):
        """check_source has to abort if the source is offline, it is called if a source file is missing."""
        self.target = target
        self.check_source = check_source
        self.failed = failed
        self.pending: List[PendingCopy] = []
        self.started: float = 0

    def add(self, src: str, file: FileNode, original: FileNode, progress: Optional[Callable[[int], None]] = None):
        """Copies src to the target, it gets its final name with the next commit."""
        if self._is_vanished(src):
            log.warning(f'deleted since the scan, skipping: {src}')
            return
        if os.path.lexists(src) and not os.path.isfile(src) and not os.path.islink(src):
            # not a failure, it is a special file like a pipe
            log.warning(f'not a file or symlink, skipping: {src}')
            return
        dst = self.target.absolute(file.path)
        if os.path.isdir(dst) and not os.path.islink(dst):
            if os.listdir(dst):
                log.warning(f'dst is a directory with content, cannot copy file to: {dst}')
                self._add_failed(file)
                return
            remove_directory(dst)
        if self._is_occupied(dst):
            self._add_failed(file)
            return
        # the name is kept short, windows limits the length of the whole path
        temporary = os.path.join(os.path.dirname(dst), f'{copy_staging_prefix}{uuid.uuid4().hex[:8]}')
        try:
            CopyBatch._copy(src, temporary, file, progress)
        except OSError as error:
            log.error(f'copy failed for {src}: {error}', exc_info=False)
            if not self._is_vanished(src):  # not a failure if it vanished in the meantime
                self._add_failed(file)
            return
        if not self.pending:
            self.started = time.monotonic()
        self.pending.append(PendingCopy(temporary, dst, file, original))
        if len(self.pending) >= batch_max_files or time.monotonic() - self.started >= batch_max_seconds:
            self.commit()

    def commit(self):
        errors = CopyBatch._sync([p.temporary for p in self.pending if not os.path.islink(p.temporary)])
        # if the target was unmounted, the files may have been written to the disk below its mount point
        is_available = not self.pending or self.target.is_available()
        # entries are removed one by one, so that an interrupted commit can be repeated
        while self.pending:
            pending = self.pending.pop(0)
            try:
                if pending.temporary in errors:
                    raise errors[pending.temporary]
                if not is_available:
                    raise OSError('target went offline')
                if self._is_occupied(pending.dst):
                    raise FileExistsError('not overwriting an existing file')
                set_permissions(pending.temporary, pending.file.mode, pending.file.uid, pending.file.gid)
                os.replace(pending.temporary, pending.dst)
                pending.original.state = BackupState.BACKED_UP
                pending.file.state = BackupState.BACKED_UP
                self.target.add_node(copy(pending.file))
            except OSError as error:
                log.error(f'copy failed for {pending.file.path}: {error}', exc_info=False)
                self._add_failed(pending.file)
                with suppress(OSError):
                    remove_file(pending.temporary)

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
            f'Its file system may not distinguish upper and lower case or different forms of accented characters'
        )
        return True

    def _add_failed(self, file: FileNode):
        self.failed.append(f'{file.path} ({self.target.name})')

    @staticmethod
    def _copy(src: str, dst: str, file: FileNode, progress: Optional[Callable[[int], None]]):
        """Copies a file or symlink including its modification time. Nothing is left behind if this fails."""
        try:
            if os.path.islink(src):
                # windows distinguishes links to directories, which is not detected if the target is not copied yet
                attributes = getattr(os.lstat(src), 'st_file_attributes', 0)
                os.symlink(os.readlink(src), dst, target_is_directory=bool(attributes & stat.FILE_ATTRIBUTE_DIRECTORY))
                if progress:
                    progress(file.size)
            else:
                # use 512 bytes up to 10MiB buffer size, depending on file size
                buffer_size = max(512, min(file.size, 10_485_760))
                with open(src, 'rb') as fin, open(dst, 'xb', opener=CopyBatch._open_private) as fout:
                    while chunk := fin.read(buffer_size):
                        fout.write(chunk)
                        if progress:
                            progress(len(chunk))
            # permissions are applied after committing
            if not os.path.islink(dst):
                os.utime(dst, (file.mtime, file.mtime))  # should be (atime, mtime), but I don't care about atime
            elif os.utime in os.supports_follow_symlinks:
                os.utime(dst, (file.mtime, file.mtime), follow_symlinks=False)
        except BaseException:  # including interrupts
            if os.path.lexists(dst):
                os.remove(dst)
            raise

    @staticmethod
    def _open_private(path: str, flags: int) -> int:
        # not readable by others until the permissions of the source are applied
        return os.open(path, flags, 0o600)

    @staticmethod
    def _sync(paths: List[str]) -> Dict[str, OSError]:
        """Writes the files to disk, returns the errors of the ones for which this failed."""
        if not paths:
            return {}
        with ThreadPoolExecutor(sync_threads) as pool:
            errors = {path: error for path, error in zip(paths, pool.map(CopyBatch._fsync, paths), strict=True) if error}
        synced = [path for path in paths if path not in errors]
        if synced:
            flush_drive_cache(synced[-1])
        return errors

    @staticmethod
    def _fsync(path: str) -> Optional[OSError]:
        try:
            with open(path, 'r+b') as f:  # windows requires write access
                os.fsync(f.fileno())
        except OSError as error:
            return error
        return None
