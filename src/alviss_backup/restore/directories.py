import errno
import logging
import os
import posixpath
import re
import stat
from dataclasses import dataclass

from alviss_backup.constants import copy_staging_prefix
from alviss_backup.state import Tree
from alviss_backup.util import remove_file, set_permissions

from .plan import Version

log = logging.getLogger("rich")

_incomplete_copy = re.compile(re.escape(copy_staging_prefix) + r"[0-9a-f]{8}")


@dataclass
class _Pending:
    """What is applied to a directory after the last file was added to it."""

    mtime: float
    mode: int | None = None  # None if it does not have to be changed
    uid: int | None = None
    gid: int | None = None


class Directories:
    """Creates the directories for restored files. Existing ones keep their times and permissions."""

    def __init__(self, destination: Tree, source_tree: Tree):
        self.destination = destination
        self.source_tree = source_tree
        self._existing: set[str] = {""}
        self._prepared: set[str] = set()
        self._pending: dict[str, _Pending] = {}

    def prepare(self, path: str, version: Version):
        """To be called before files are added to the directory, creates it if necessary. Raises an OSError if this fails."""
        if path in self._prepared:
            return
        self._require(path, version)
        self._make_writable(path)
        self._remove_incomplete_copies(path)
        self._prepared.add(path)

    def finish(self):
        """Applies the original times and permissions."""
        # children first, they are not reachable anymore once a parent loses its permissions
        for path, pending in sorted(self._pending.items(), key=lambda item: item[0], reverse=True):
            disk_path = self.destination.absolute(path)
            try:
                os.utime(disk_path, (pending.mtime, pending.mtime))
            except OSError as error:
                log.warning(f'could not set the time of "{disk_path}": {error}')
            if pending.mode is not None:
                set_permissions(disk_path, pending.mode, pending.uid, pending.gid)
        self._pending = {}
        self._prepared = set()

    def _require(self, path: str, version: Version):
        if path in self._existing:
            return
        parent = posixpath.dirname(path)
        self._require(parent, version)
        disk_path = self.destination.absolute(path)
        if not os.path.lexists(disk_path):
            self._make_writable(parent)
            self._create(path, version)
        elif os.path.islink(disk_path) or not os.path.isdir(disk_path):
            # a link may lead out of the destination
            raise NotADirectoryError(errno.ENOTDIR, "a directory is needed here", disk_path)
        self._existing.add(path)

    def _create(self, path: str, version: Version):
        disk_path = self.destination.absolute(path)
        original = self.source_tree.get_dir(path) or version.target.get_dir(posixpath.join(version.prefix, path))
        if not original:
            os.mkdir(disk_path)
            return
        os.mkdir(disk_path, 0o700)
        self._pending[path] = _Pending(original.mtime, original.mode, original.uid, original.gid)
        set_permissions(disk_path, original.mode | stat.S_IRWXU, original.uid, original.gid)

    def _make_writable(self, path: str):
        if path == "" or path in self._pending:
            return  # the root is not managed
        disk_path = self.destination.absolute(path)
        info = os.stat(disk_path)
        mode = stat.S_IMODE(info.st_mode)
        self._pending[path] = _Pending(info.st_mtime)
        if mode & stat.S_IRWXU != stat.S_IRWXU:
            self._pending[path].mode = mode
            set_permissions(disk_path, mode | stat.S_IRWXU, None, None)

    def _remove_incomplete_copies(self, path: str):
        """Leftovers of a restore which was killed."""
        with os.scandir(self.destination.absolute(path)) as scan:
            leftovers = [entry.path for entry in scan if _incomplete_copy.fullmatch(entry.name)]
        for leftover in leftovers:
            log.info(f'removing incomplete copy "{leftover}"')
            remove_file(leftover)
