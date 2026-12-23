import logging
import os
import stat
from typing import Optional

log = logging.getLogger("rich")

_permission_error_logged = False


def set_permissions(dst: str, mode: int, uid: Optional[int], gid: Optional[int]):
    # os implementation of chmod is buggy and will error if follow_symlinks is false but not supported,
    # even if src is a file, so the error is useless...
    # for this reason, set follow_symlinks to True unless the file is actually a symlink
    follow_symlinks = True
    if os.path.islink(dst):
        follow_symlinks = False
    # ignore flags and extended filesystem attributes (for now), see shutil.copystat/shutil._copyxattr
    if getattr(os, 'chown', False) and (uid is not None or gid is not None):
        # copy ownership if possible, before the mode because changing the owner clears the setuid and setgid bits
        if uid is None:
            uid = -1  # leave unchanged
        if gid is None:
            gid = -1  # leave unchanged
        try:
            os.chown(dst, uid, gid, follow_symlinks=False)
        except OSError as e:
            _log_permission_error(dst, e)
            # like "cp -p": do not grant the special bits to another owner, but keep at least the group
            mode &= ~(stat.S_ISUID | stat.S_ISGID | stat.S_ISVTX)
            try:
                os.chown(dst, -1, gid, follow_symlinks=False)
            except OSError:
                pass
    # skip symlink permissions if the os does not support it (according to python..)
    if follow_symlinks or os.chmod in os.supports_follow_symlinks:
        try:
            # copy mode (as far as possible)
            os.chmod(dst, stat.S_IMODE(mode), follow_symlinks=follow_symlinks)
        except OSError as e:
            _log_permission_error(dst, e)


def _log_permission_error(dst: str, e: OSError):
    # only warn once per process to avoid spam on filesystems without permission support
    global _permission_error_logged
    level = logging.DEBUG if _permission_error_logged else logging.WARNING
    _permission_error_logged = True
    log.log(level, f'could not set permissions of "{dst}": {e}')
