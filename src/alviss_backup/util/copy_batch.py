import os
import re
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from typing import Generic, TypeVar

from alviss_backup.constants import copy_staging_prefix

from .copy_file import copy_file
from .remove_file import remove_file
from .sync_files import sync_files

# a batch is completed after this many files or seconds, whatever comes first
batch_max_files = 1000
batch_max_seconds = 10

_incomplete_copy = re.compile(re.escape(copy_staging_prefix) + r"[0-9a-f]{8}")

T = TypeVar("T")


@dataclass
class _PendingCopy(Generic[T]):
    """A copied file which still has its temporary name."""

    temporary: str
    dst: str
    item: T


class CopyBatch(ABC, Generic[T]):
    """Copies files under temporary names. They are only renamed once they are safely on disk, so that a file with its
    final name is always complete, even after a power loss. T is what the subclass has to know about a file."""

    def __init__(self) -> None:
        self._pending: list[_PendingCopy[T]] = []
        self._started: float = 0

    @staticmethod
    def is_incomplete_copy(name: str) -> bool:
        """Whether a file name was given by a batch which did not complete the file."""
        return _incomplete_copy.fullmatch(name) is not None

    def commit(self):
        """Gives all copied files their final names."""
        errors = sync_files([p.temporary for p in self._pending if not os.path.islink(p.temporary)])
        # if the disk was unmounted, the files may have been written to the disk below its mount point
        is_available = not self._pending or self._is_available()
        # entries are removed one by one, so that an interrupted commit can be repeated
        while self._pending:
            pending = self._pending.pop(0)
            try:
                if pending.temporary in errors:
                    raise errors[pending.temporary]
                if not is_available:
                    raise OSError("the disk it was copied to went offline")
                self._complete(pending.temporary, pending.dst, pending.item)
            except OSError as error:
                self._on_error(pending.item, error)
                with suppress(OSError):
                    remove_file(pending.temporary)

    def _copy(self, src: str, dst: str, item: T, size: int, mtime: float, progress: Callable[[int], None] | None):
        """Raises an OSError if this fails, nothing is left behind then."""
        # the name is kept short, windows limits the length of the whole path
        temporary = os.path.join(os.path.dirname(dst), f"{copy_staging_prefix}{uuid.uuid4().hex[:8]}")
        copy_file(src, temporary, size, mtime, progress)
        if not self._pending:
            self._started = time.monotonic()
        self._pending.append(_PendingCopy(temporary, dst, item))

    def _commit_if_full(self):
        if len(self._pending) >= batch_max_files or time.monotonic() - self._started >= batch_max_seconds:
            self.commit()

    @abstractmethod
    def _is_available(self) -> bool:
        """Whether the disk the files are copied to is still online."""

    @abstractmethod
    def _complete(self, temporary: str, dst: str, item: T):
        """Renames temporary to dst. Raises an OSError if this fails or dst must not be replaced."""

    @abstractmethod
    def _on_error(self, item: T, error: OSError):
        """Called for each file which could not be completed."""
