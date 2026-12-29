import os
import stat
from dataclasses import dataclass
from typing import Self

from alviss_backup.state import FileNode
from alviss_backup.util import mtimes_equal


@dataclass(frozen=True)
class Content:
    """What identifies the content of a file or symlink without reading it."""

    size: int
    mtime: float
    link_target: str | None  # None for files

    @classmethod
    def of_node(cls, node: FileNode) -> Self:
        return cls(node.size, node.mtime, node.link_target)

    @classmethod
    def on_disk(cls, path: str) -> Self | None:
        """Returns None if it is something else, like a directory. Raises an OSError if it does not exist."""
        info = os.lstat(path)
        if stat.S_ISLNK(info.st_mode):
            return cls(info.st_size, info.st_mtime, os.readlink(path))
        return cls(info.st_size, info.st_mtime, None) if stat.S_ISREG(info.st_mode) else None

    def is_copy_of(self, original: "Content") -> bool:
        if self.link_target is not None or original.link_target is not None:
            return self.link_target == original.link_target  # not all systems can set the times of links
        return self.size == original.size and mtimes_equal(self.mtime, original.mtime)
