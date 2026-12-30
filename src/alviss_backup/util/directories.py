import os
import stat
import sys
from collections.abc import Callable

from .set_permissions import set_permissions


def create_directory(path: str, mode: int, uid: int | None, gid: int | None):
    """The parent has to exist and to be writable."""
    if sys.platform == "win32":
        os.mkdir(path)  # with a mode of 0o700, it would not inherit the access rights of its parent
    else:
        os.mkdir(path, 0o700)  # not accessible by others until the permissions are applied
    set_permissions(path, mode, uid, gid)


def make_writable(path: str, remember: Callable[[int], None]):
    """Allows the owner to add and remove files in a directory. If it has to be changed for this, remember is called with
    its mode before, so that the mode can be reverted even if this is interrupted."""
    mode = stat.S_IMODE(os.stat(path).st_mode)
    if mode & stat.S_IRWXU != stat.S_IRWXU:
        remember(mode)
        set_permissions(path, mode | stat.S_IRWXU, None, None)
