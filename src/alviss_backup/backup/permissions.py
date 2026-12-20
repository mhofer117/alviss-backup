import logging
import os
import stat
from typing import List, Optional

from alviss_backup.state import Tree, BackupTarget

log = logging.getLogger("rich")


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
                    _set_permissions(dst, source.mode, source.uid, source.gid)


def _set_permissions(dst: str, mode: int, uid: Optional[int], gid: Optional[int]):
    # os implementation of chmod is buggy and will error if follow_symlinks is false but not supported,
    # even if src is a file, so the error is useless...
    # for this reason, set follow_symlinks to True unless the file is actually a symlink
    follow_symlinks = True
    if os.path.islink(dst):
        follow_symlinks = False
    # ignore flags and extended filesystem attributes (for now), see shutil.copystat/shutil._copyxattr
    try:
        # copy mode (as far as possible)
        os.chmod(dst, stat.S_IMODE(mode), follow_symlinks=follow_symlinks)
    except NotImplementedError:
        # chmod not supported for symlinks on this platform, ignore
        pass
    if getattr(os, 'chown', False) and (uid or gid):
        # copy ownership if possible
        if uid is None:
            uid = -1
        if gid is None:
            gid = -1
        os.chown(dst, uid, gid, follow_symlinks=False)
