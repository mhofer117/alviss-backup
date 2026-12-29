import fnmatch
import posixpath
import sys
from collections.abc import Iterable


class RestoreSelection:
    """The files to restore, by their path relative to the source. Everything if neither patterns nor files are given."""

    def __init__(self, patterns: Iterable[str] | None = None, files: Iterable[str] | None = None):
        """
        patterns select files, and directories with all of their content. Each part may use the wildcards *, ? and [...]
        files are taken literally. Directories do not select their content, so that a list may contain them.
        """
        self.patterns: set[str] = {RestoreSelection._normalize(pattern) for pattern in patterns or []}
        self.files: set[str] = {RestoreSelection._normalize(file) for file in files or []}
        self.is_everything: bool = "" in self.patterns or (not self.patterns and files is None)
        self._pattern_parts = [(pattern, pattern.split("/")) for pattern in self.patterns]

    def matching(self, path: str) -> set[str] | None:
        """The patterns and files which select the path, None if it is not selected."""
        if self.is_everything:
            return {"", path}
        matching = {pattern for pattern, parts in self._pattern_parts if RestoreSelection._matches(path, pattern, parts)}
        if path in self.files:
            matching.add(path)
        return matching or None

    @staticmethod
    def _matches(path: str, pattern: str, pattern_parts: list[str]) -> bool:
        # names may contain wildcard characters themselves, e.g. "[2020]"
        if path == pattern or path.startswith(pattern + "/"):
            return True
        parts = path.split("/")
        return len(parts) >= len(pattern_parts) and all(
            fnmatch.fnmatch(part, pattern_part) for part, pattern_part in zip(parts, pattern_parts, strict=False)
        )

    @staticmethod
    def _normalize(path: str) -> str:
        if sys.platform == "win32":
            path = path.replace("\\", "/")
        path = posixpath.normpath(path.lstrip("/"))  # also removes a leading ./ and a trailing /
        return "" if path == "." else path
