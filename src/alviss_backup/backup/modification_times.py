import logging
import os
from typing import List

from alviss_backup.constants import archive_directory
from alviss_backup.state import Tree, BackupTarget
from alviss_backup.util import mtimes_equal

log = logging.getLogger("rich")


def sync_pending_directory_times(targets: List[BackupTarget], dry_run):
    for target in targets:
        if not target.is_available():
            continue
        for dir_pending_mtime in target.dirs_pending_mtime:
            node = target.get(dir_pending_mtime)
            if not node:
                continue
            if node.path == "":
                # do not sync mtime of root path
                continue
            elif node.path.startswith(archive_directory) and node.depth < 2:
                # do not sync mtime of archive directories itself
                continue
            log.debug(f'updating mtime of {node.path} in {target.name}')
            dst = target.absolute(node.path)
            if not dry_run:
                os.utime(dst, (node.mtime, node.mtime))
        target.dirs_pending_mtime = set()


def sync_directory_times_from_source(targets: List[BackupTarget], source_tree: Tree, dry_run):
    for target in targets:
        if not target.is_available():
            continue
        backed_up_paths = target.paths_with_backed_up_files()
        for node in target.all_dirs():
            if node.path not in backed_up_paths:
                continue
            if node.path == "":
                # do not sync mtime of root path
                continue
            source = source_tree.get(node.path)
            if not source:
                log.warning(f"source not found in tree: {node.path}")
                continue
            if not mtimes_equal(node.mtime, source.mtime):
                log.debug(f'updating mtime of {node.path} in {target.name}')
                dst = target.absolute(node.path)
                if not dry_run:
                    os.utime(dst, (source.mtime, source.mtime))
                target.dirs_pending_mtime.discard(node.path)
