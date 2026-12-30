import posixpath
import sys
from collections.abc import Iterable

from alviss_backup.util import PathPattern


class RestoreSelection:
    """The files to restore, by their path relative to the source. Everything if neither patterns nor files are given."""

    def __init__(self, patterns: Iterable[str] | None = None, files: Iterable[str] | None = None):
        """
        Either patterns or files, not both.
        patterns select files, and directories with all of their content. Each part may use the wildcards *, ? and [...],
        and ** stands for any number of directories.
        files are taken literally. Directories do not select their content, so that a list may contain them.
        """
        self.patterns: set[str] = {RestoreSelection._normalize(pattern) for pattern in patterns or []}
        if "" in self.patterns:
            self.patterns = set()  # the source itself
        self.files: set[str] = {RestoreSelection._normalize(file) for file in files or []}
        self.is_everything: bool = not self.patterns and files is None
        self._path_patterns = [(pattern, PathPattern(pattern)) for pattern in self.patterns]

    def matching(self, path: str) -> set[str] | None:
        """The patterns and files which select the path, None if it is not selected."""
        if self.is_everything:
            return set()
        if path in self.files:
            return {path}
        return {pattern for pattern, parsed in self._path_patterns if parsed.matches_path_or_parent(path)} or None

    @staticmethod
    def _normalize(path: str) -> str:
        if sys.platform == "win32":
            path = path.replace("\\", "/")
        path = posixpath.normpath(path.lstrip("/"))  # also removes a leading ./ and a trailing /
        return "" if path == "." else path
