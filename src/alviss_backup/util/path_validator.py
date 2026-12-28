import os
import stat

from pathlib import Path


class PathValidator:
    def __init__(
        self,
        exists: bool = False,
        file_okay: bool = True,
        dir_okay: bool = True,
        writable: bool = False,
        readable: bool = True,
        resolve_path: bool = False,
    ):
        self.exists = exists
        self.file_okay = file_okay
        self.dir_okay = dir_okay
        self.writable = writable
        self.readable = readable
        self.resolve_path = resolve_path

    def validate(
        self,
        value: str | os.PathLike[str],
    ) -> Path:
        rv: Path = Path(value)
        if self.resolve_path:
            rv = Path(os.path.realpath(rv))

        try:
            st = os.stat(rv)
        except OSError as error:
            if not self.exists:
                return rv
            raise ValueError("Path must already exist.") from error

        if not self.file_okay and stat.S_ISREG(st.st_mode):
            raise ValueError("Path must not be a file.")

        if not self.dir_okay and stat.S_ISDIR(st.st_mode):
            raise ValueError("Path must not be a directory.")

        if self.readable and not os.access(rv, os.R_OK):
            raise ValueError("Path is not readable.")

        if self.writable and not os.access(rv, os.W_OK):
            raise ValueError("Path is not writable.")

        return rv
