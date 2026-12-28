import os
import sys

_prefix = "\\\\?\\"


def long_path(path: str) -> str:
    """The extended form of a path on windows, paths in the normal form are limited to 260 characters."""
    if sys.platform != "win32" or path.startswith(_prefix):
        return path
    path = os.path.abspath(path)
    if path.startswith("\\\\"):  # network share
        return _prefix + "UNC\\" + path[2:]
    return _prefix + path
