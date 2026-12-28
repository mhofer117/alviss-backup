import errno
import logging
import os
import sys
from typing import Optional

if sys.platform == 'win32':
    import msvcrt
else:
    import fcntl

log = logging.getLogger("rich")

# windows denies access to locked bytes, so lock one which is far behind the actual content
_win32_lock_offset = 1 << 30


class FileLock:
    """An exclusive lock on a file, which is created if necessary. The system releases it if the process dies."""

    def __init__(self, path: str):
        self.path = path
        self._fd: Optional[int] = None

    def acquire(self):
        """Raises BlockingIOError if the file is locked already."""
        fd = FileLock._open(self.path)
        try:
            FileLock._lock(fd)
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

    @staticmethod
    def _open(path: str) -> int:
        try:
            # nothing in the file lock is secret. use permissive mask so other users can not back up after root did
            return os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
        except OSError:
            # e.g. the file of another user, reading is enough to lock it on most file systems
            return os.open(path, os.O_RDONLY)

    @staticmethod
    def _lock(fd: int):
        if sys.platform == 'win32':
            os.lseek(fd, _win32_lock_offset, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            except PermissionError as error:
                raise BlockingIOError(errno.EAGAIN, 'locked by another process') from error
        else:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
