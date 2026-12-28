import os
import stat
import sys


def remove_directory(path: str):
    """Like os.rmdir, but also removes read-only directories on windows."""
    try:
        os.rmdir(path)
    except PermissionError:
        if sys.platform != "win32":
            raise
        os.chmod(path, stat.S_IWRITE)
        os.rmdir(path)
