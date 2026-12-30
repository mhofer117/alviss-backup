import fnmatch

any_depth = "**"


class PathPattern:
    """
    A path of which each part may use the wildcards *, ? and [...]. The part ** stands for any number of directories,
    including none. Paths are matched part by part, so that a tree can be searched without visiting all of it.
    """

    def __init__(self, pattern: str):
        self.parts: list[str] = pattern.split("/")

    def start(self) -> frozenset[int]:
        """The progress before the first part of a path. It contains the positions of the parts which may come next."""
        return self._skip_any_depth({0})

    def advance(self, progress: frozenset[int], name: str) -> frozenset[int]:
        """The progress after the next part of the path. Empty if nothing below can match anymore."""
        positions: set[int] = set()
        for position in progress:
            if position == len(self.parts):
                continue
            part = self.parts[position]
            if part == any_depth:
                positions.add(position)
            # names may contain wildcard characters themselves, e.g. "[2020]"
            elif name == part or fnmatch.fnmatch(name, part):
                positions.add(position + 1)
        return self._skip_any_depth(positions)

    def is_match(self, progress: frozenset[int]) -> bool:
        return len(self.parts) in progress

    def matches_path_or_parent(self, path: str) -> bool:
        progress = self.start()
        for name in path.split("/"):
            progress = self.advance(progress, name)
            if self.is_match(progress):
                return True
        return False

    def _skip_any_depth(self, positions: set[int]) -> frozenset[int]:
        """Adds the positions after each **, which may also stand for no directory at all."""
        result: set[int] = set()
        for start in positions:
            position = start
            result.add(position)
            while position < len(self.parts) and self.parts[position] == any_depth:
                position += 1
                result.add(position)
        return frozenset(result)
