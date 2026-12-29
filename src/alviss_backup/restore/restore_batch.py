import errno
import logging
import os
import posixpath
import shutil
import sys
import time
import uuid
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass

from alviss_backup.backup.copy_batch import batch_max_files, batch_max_seconds
from alviss_backup.constants import copy_staging_prefix
from alviss_backup.state import Tree
from alviss_backup.util import copy_file, format_size, remove_file, set_permissions, sync_files

from .content import Content
from .directories import Directories
from .plan import RestoreFile, Version

log = logging.getLogger("rich")


@dataclass
class _PendingFile:
    """A copied file which still has its temporary name."""

    temporary: str
    dst: str
    file: RestoreFile


class RestoreBatch:
    """Copies files from targets under temporary names, like CopyBatch. A file with its final name is always complete.
    Otherwise, a truncated one could be taken for the original and replace the good copy in the next backup."""

    def __init__(
        self,
        destination: Tree,
        directories: Directories,
        overwrite: bool,
        restored: list[RestoreFile],
        failed: list[str],
    ):
        self.destination = destination
        self.directories = directories
        self.overwrite = overwrite
        self.restored = restored
        self.failed = failed
        self.pending: list[_PendingFile] = []
        self.started: float = 0
        self._written: set[tuple[int, int]] = set()  # device and inode of the restored files

    def add(self, file: RestoreFile, version: Version, progress: Callable[[int], None] | None = None):
        """Copies the version to the destination, it gets its final name with the next commit."""
        src = version.target.absolute(version.node.path)
        dst = self.destination.absolute(file.path)
        # the name is kept short, windows limits the length of the whole path
        temporary = os.path.join(os.path.dirname(dst), f"{copy_staging_prefix}{uuid.uuid4().hex[:8]}")
        try:
            content = Content.on_disk(src)
            if not content:
                raise OSError(f'"{src}" is not a file or symlink')
            if content.is_copy_of(Content.of_node(version.node)):
                content = Content.of_node(file.metadata)  # the target may only store coarse times
            else:
                log.warning(f'"{src}" is not in the state which was last seen, restoring it as it is now')
            self.directories.prepare(posixpath.dirname(file.path), version)
            self._check_replaceable(dst, file)
            free = shutil.disk_usage(os.path.dirname(dst)).free
            if content.size > free:
                raise OSError(errno.ENOSPC, f"needs {format_size(content.size)}, only {format_size(free)} are available")
            copy_file(src, temporary, content.size, content.mtime, progress)
        except OSError as error:
            self._add_failed(file, error)
            return
        if not self.pending:
            self.started = time.monotonic()
        self.pending.append(_PendingFile(temporary, dst, file))
        if len(self.pending) >= batch_max_files or time.monotonic() - self.started >= batch_max_seconds:
            self.commit()

    def commit(self):
        errors = sync_files([p.temporary for p in self.pending if not os.path.islink(p.temporary)])
        # if the destination was unmounted, the files may have been written to the disk below its mount point
        is_available = not self.pending or self.destination.is_still_available()
        # entries are removed one by one, so that an interrupted commit can be repeated
        while self.pending:
            pending = self.pending.pop(0)
            metadata = pending.file.metadata
            try:
                if pending.temporary in errors:
                    raise errors[pending.temporary]
                if not is_available:
                    raise OSError("destination went offline")
                self._check_replaceable(pending.dst, pending.file)
                set_permissions(pending.temporary, metadata.mode, metadata.uid, metadata.gid)
                RestoreBatch._replace(pending.temporary, pending.dst)
                info = os.lstat(pending.dst)
                self._written.add((info.st_dev, info.st_ino))
                self.restored.append(pending.file)
            except OSError as error:
                self._add_failed(pending.file, error)
                with suppress(OSError):
                    remove_file(pending.temporary)

    def _check_replaceable(self, dst: str, file: RestoreFile):
        """Raises an OSError if something exists at dst which must not be overwritten."""
        try:
            info = os.lstat(dst)
        except FileNotFoundError:
            return
        if os.path.isdir(dst) and not os.path.islink(dst):
            raise IsADirectoryError(errno.EISDIR, "not replacing a directory", dst)
        if not self.overwrite or file.newer or (info.st_dev, info.st_ino) in self._written:
            raise FileExistsError(
                errno.EEXIST,
                "not overwriting an existing file, the file system may not distinguish upper and lower case "
                "or different forms of accented characters",
                dst,
            )

    @staticmethod
    def _replace(src: str, dst: str):
        try:
            os.replace(src, dst)
        except PermissionError:
            if sys.platform != "win32" or not os.path.lexists(dst):
                raise
            remove_file(dst)  # windows does not replace read-only files
            os.replace(src, dst)

    def _add_failed(self, file: RestoreFile, error: OSError):
        log.error(f"restoring {file.path} failed: {error}")
        self.failed.append(file.path)
