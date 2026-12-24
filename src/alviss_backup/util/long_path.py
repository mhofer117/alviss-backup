import os
import sys

_prefix = '\\\\?\\'
_unc_prefix = _prefix + 'UNC\\'


def long_path(path: str) -> str:
    """The extended form of a path on windows, paths in the normal form are limited to 260 characters."""
    if sys.platform != 'win32' or path.startswith(_prefix):
        return path
    path = os.path.abspath(path)
    if path.startswith('\\\\'):  # network share
        return _unc_prefix + path[2:]
    return _prefix + path


def short_path(path: str) -> str:
    """The reverse of long_path, for storage."""
    if path.startswith(_unc_prefix):
        return '\\\\' + path[len(_unc_prefix):]
    return path.removeprefix(_prefix)
