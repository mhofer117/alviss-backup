import errno
import logging
import os
import posixpath
import shutil
import sys
from collections.abc import Callable

from alviss_backup.state import Tree
from alviss_backup.util import CopyBatch, format_size, remove_file, set_permissions

from .content import Content
from .directories import Directories
from .plan import RestoreFile, Version

log = logging.getLogger("rich")


class RestoreBatch(CopyBatch[RestoreFile]):
    """Copies files from targets to the destination. A truncated file with its final name could be taken for the original
    and replace the good copy in the next backup."""

    def __init__(
        self,
        destination: Tree,
        directories: Directories,
        overwrite: bool,
        restored: list[RestoreFile],
        failed: list[str],
    ):
        super().__init__()
        self.destination = destination
        self.directories = directories
        self.overwrite = overwrite
        self.restored = restored
        self.failed = failed
        self._written: set[tuple[int, int]] = set()  # device and inode of the restored files

    def add(self, file: RestoreFile, version: Version, progress: Callable[[int], None] | None = None):
        """Copies the version to the destination, it gets its final name with the next commit."""
        src = version.target.absolute(version.node.path)
        dst = self.destination.absolute(file.path)
        try:
            content = Content.on_disk(src)
            if not content:
                raise OSError(f'"{src}" is not a file or symlink')
            if content.is_copy_of(Content.of_node(version.node)):
                content = Content.of_node(file.metadata)  # the target may only store coarse times
            else:
                log.warning(f'"{src}" is not in the state which was last seen, restoring it as it is now')
            self.directories.prepare(posixpath.dirname(file.path), version)
            self._check_replaceable(dst)
            free = shutil.disk_usage(os.path.dirname(dst)).free
            if content.size > free:
                raise OSError(errno.ENOSPC, f"needs {format_size(content.size)}, only {format_size(free)} are available")
            self._copy(src, dst, file, content.size, content.mtime, progress)
        except OSError as error:
            self._on_error(file, error)
            return
        self._commit_if_full()

    def _is_available(self) -> bool:
        return self.destination.is_still_available()

    def _complete(self, temporary: str, dst: str, item: RestoreFile):
        self._check_replaceable(dst)
        set_permissions(temporary, item.metadata.mode, item.metadata.uid, item.metadata.gid)
        RestoreBatch._replace(temporary, dst)
        info = os.lstat(dst)
        self._written.add((info.st_dev, info.st_ino))
        self.restored.append(item)

    def _check_replaceable(self, dst: str):
        """Raises an OSError if something exists at dst which must not be overwritten."""
        try:
            info = os.lstat(dst)
        except FileNotFoundError:
            return
        if os.path.isdir(dst) and not os.path.islink(dst):
            raise IsADirectoryError(errno.EISDIR, "not replacing a directory", dst)
        if not self.overwrite or (info.st_dev, info.st_ino) in self._written:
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

    def _on_error(self, item: RestoreFile, error: OSError):
        log.error(f"restoring {item.path} failed: {error}")
        self.failed.append(item.path)
