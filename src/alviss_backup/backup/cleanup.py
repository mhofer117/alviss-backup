import logging
import posixpath
from typing import List

from alviss_backup.constants import copy_staging_prefix
from alviss_backup.state import BackupTarget
from alviss_backup.util import remove_directory, remove_file
from .permissions import make_parent_writable

log = logging.getLogger("rich")


def remove_incomplete_copies(targets: List[BackupTarget], dry_run: bool = False):
    """Removes leftovers of copies which were killed before they could clean up themselves."""
    for target in targets:
        if not target.is_available():
            continue
        for file in target.all_files():
            if posixpath.basename(file.path).startswith(copy_staging_prefix):
                log.info(f'removing incomplete copy "{file.path}" in {target.name}')
                if not dry_run:
                    make_parent_writable(target, file.path)
                    remove_file(target.absolute(file.path))
                    target.remove_node(file)


def clean_old_files(targets: List[BackupTarget], dry_run: bool = False):
    for target in targets:
        if not target.is_available():
            continue
        obsolete_files = target.get_obsolete()
        if not obsolete_files:
            continue
        log.info(f'removing old files in {target.name}')
        for file in target.get_obsolete():
            path = target.absolute(file.path)
            log.debug(f'removing file "{file.path}" in {target.name}')
            if not dry_run:
                make_parent_writable(target, file.path)
                remove_file(path)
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
            if any(skipped.startswith(node.path + '/') for skipped in target.skipped | target.junctions):
                continue  # not empty on disk, contains an ignored directory or junction
            log.debug(f'removing {node.path} in {target.name}')
            if not dry_run:
                make_parent_writable(target, node.path)
                remove_directory(target.absolute(node.path))
                target.remove_node(node)
