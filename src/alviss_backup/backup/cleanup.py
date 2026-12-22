import logging
import os
from typing import List

from alviss_backup.state import BackupTarget
from .permissions import make_parent_writable

log = logging.getLogger("rich")


def clean_old_files(targets: List[BackupTarget], dry_run: bool = False):
    for target in targets:
        if not target.is_available():
            continue
        obsolete_files = target.get_obsolete()
        if not obsolete_files:
            continue
        log.info(f'removing old files in {target.name}')
        for file in target.get_obsolete():
            path = os.path.join(target.root, file.path)
            log.debug(f'removing file "{file.path}" in {target.name}')
            if not dry_run:
                make_parent_writable(target, file.path)
                os.remove(path)
                target.remove_node(file)


def clean_obsolete_dirs(targets: List[BackupTarget], dry_run: bool = False):
    for target in targets:
        if not target.is_available():
            continue
        for node in sorted(target.all_dirs(), key=lambda d: d.depth, reverse=True):
            if len(node.children) > 0:
                continue
            if node.path == "":
                continue  # do not remove root path...
            if any(skipped.startswith(node.path + os.sep) for skipped in target.skipped):
                continue  # not empty on disk, contains an ignored directory
            log.debug(f'removing {node.path} in {target.name}')
            if not dry_run:
                make_parent_writable(target, node.path)
                os.rmdir(os.path.join(target.root, node.path))
                target.remove_node(node)
