import logging
import os
import stat
from contextlib import contextmanager
from typing import Iterator, List, Optional

from alviss_backup.state import Tree, BackupTarget

log = logging.getLogger("rich")

_permission_error_logged = False


@contextmanager
def restore_directory_permissions(targets: List[BackupTarget]) -> Iterator[None]:
    """Reverts the changes of make_parent_writable() when the block is left."""
    try:
        yield
    finally:
        # also after errors and interrupts, directories in the archive are not fixed by a later sync_permissions
        for target in targets:
            if not target.is_available():
                continue
            # children first, they are not reachable anymore once a parent loses its permissions
            for path, mode in sorted(target.dirs_pending_mode.items(), reverse=True):
                if target.get_dir(path):
                    _set_permissions(os.path.join(target.root, path), mode, None, None)
            target.dirs_pending_mode = {}


def make_parent_writable(target: BackupTarget, path: str):
    """To be called before adding or removing path within restore_directory_permissions()."""
    parent = os.path.dirname(path)
    if parent == "":
        return  # the permissions of the target root are not managed
    directory = os.path.join(target.root, parent)
    # read from disk, the tree does not reflect permissions which were changed during this run
    mode = stat.S_IMODE(os.stat(directory).st_mode)
    if mode & stat.S_IRWXU != stat.S_IRWXU:
        target.dirs_pending_mode[parent] = mode
        _set_permissions(directory, mode | stat.S_IRWXU, None, None)


def sync_permissions(targets: List[BackupTarget], source_tree: Tree, dry_run: bool):
    for target in targets:
        if not target.is_available():
            continue
        backed_up_paths = target.paths_with_backed_up_files()
        for node in target.all():
            if node.path == "":
                continue  # ignore root node
            if node.path not in backed_up_paths:
                continue
            source = source_tree.get(node.path)
            if not source:
                log.warning(f"source not found in tree: {node.path}")
                continue
            if not node.permissions_equal(source):
                log.debug(f'updating permissions of {node.path} in {target.name}')
                dst = os.path.join(target.root, node.path)
                if not dry_run:
                    target.dirs_pending_mode.pop(node.path, None)  # superseded by the new permissions
                    _set_permissions(dst, source.mode, source.uid, source.gid)


def _set_permissions(dst: str, mode: int, uid: Optional[int], gid: Optional[int]):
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
