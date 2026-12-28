import os
import stat
import sys


def remove_file(path: str):
    """Like os.remove, but also removes read-only files on windows."""
    try:
        os.remove(path)
    except PermissionError:
        if sys.platform != "win32":
            raise
        # never follow symlinks, their target must not be changed. Not all versions support the argument on windows
        os.chmod(path, stat.S_IWRITE, follow_symlinks=os.chmod not in os.supports_follow_symlinks)
        os.remove(path)
