import logging
import os
import stat
from contextlib import contextmanager
from typing import Iterator, List

from alviss_backup.state import Tree, BackupTarget
from alviss_backup.util import set_permissions

log = logging.getLogger("rich")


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
                    set_permissions(os.path.join(target.root, path), mode, None, None)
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
        set_permissions(directory, mode | stat.S_IRWXU, None, None)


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
                    set_permissions(dst, source.mode, source.uid, source.gid)
