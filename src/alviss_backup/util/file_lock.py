import errno
import hashlib
import logging
import os
import sys
import tempfile
from contextlib import suppress

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

log = logging.getLogger("rich")

# windows denies access to locked bytes, so lock one which is far behind the actual content
_win32_lock_offset = 1 << 30
# msvcrt has no shared locks: each one takes another one of these bytes, and an exclusive lock takes all of them
_win32_lock_length = 16


class FileLock:
    """
    A lock on a file, which is created if necessary. The system releases it if the process dies.
    Any number of shared locks can be held at the same time, but not together with an exclusive one.
    """

    def __init__(self, path: str, *, is_shared: bool = False):
        self.path = path
        self.is_shared = is_shared
        self._fd: int | None = None

    def acquire(self):
        """Raises BlockingIOError if the file is locked already."""
        fd = self._open()
        try:
            self._lock(fd)
        except BlockingIOError:
            os.close(fd)
            raise
        except OSError as error:
            log.warning(f'could not lock "{self.path}", do not run multiple instances at the same time: {error}')
        self._fd = fd

    def release(self):
        # the file is left behind, another process may already be about to lock it
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def _open(self) -> int:
        try:
            # nothing in the file lock is secret. use permissive mask so other users can not back up after root did
            return os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        except OSError:
            # e.g. the file of another user, reading is enough to lock it on most file systems
            return os.open(self.path, os.O_RDONLY)

    def _lock(self, fd: int):
        if sys.platform == "win32":
            length = 1 if self.is_shared else _win32_lock_length
            for offset in range(0, _win32_lock_length, length):
                os.lseek(fd, _win32_lock_offset + offset, os.SEEK_SET)
                with suppress(PermissionError):  # locked by another process
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, length)
                    return
            raise BlockingIOError(errno.EAGAIN, "locked by another process")
        else:
            fcntl.flock(fd, (fcntl.LOCK_SH if self.is_shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)


class DirectoryLock(FileLock):
    """A lock on a directory which does not leave a file in it."""

    def __init__(self, path: str, *, is_shared: bool = False):
        if sys.platform == "win32":
            # directories cannot be locked, use a file in the temporary directory of the user
            name = hashlib.sha256(os.path.normcase(os.path.realpath(path)).encode("utf-8", "surrogatepass")).hexdigest()
            path = os.path.join(tempfile.gettempdir(), f"alviss-{name[:16]}.lock")
        super().__init__(path, is_shared=is_shared)

    def _open(self) -> int:
        if sys.platform == "win32":
            return super()._open()
        return os.open(self.path, os.O_RDONLY | os.O_DIRECTORY)  # never creates it, it may be an unmounted disk
