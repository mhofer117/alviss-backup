import logging
import os
import posixpath
import re
import shutil
from datetime import date
from typing import List, Optional

from alviss_backup.constants import archive_directory
from alviss_backup.state import BackupState, BackupTarget, TreeNode, DirNode
from alviss_backup.util import remove_directory, remove_file
from .paths import create_path_for_file
from .permissions import make_parent_writable

log = logging.getLogger("rich")


def archive_old_files(targets: List[BackupTarget], excludes: Optional[List[str]], dry_run: bool):
    exclude_patterns: List[re.Pattern] = list(map(re.compile, excludes or []))
    for target in targets:
        if not target.is_available():
            continue
        obsolete_files = target.get_obsolete()
        if obsolete_files:
            log.info(f'archiving old files in {target.name}')
            for file in obsolete_files:
                if any(pattern.search(file.path) for pattern in exclude_patterns):
                    path = target.absolute(file.path)
                    log.debug(f'removing file (excluded from archiving) "{file.path}" in {target.name}')
                    if not dry_run:
                        make_parent_writable(target, file.path)
                        remove_file(path)
                        target.remove_node(file)
                    continue
                removed_at = date.today()
                if file.removed_at:
                    removed_at = date.fromtimestamp(file.removed_at)
                archive_path = posixpath.join(archive_directory, removed_at.strftime("%Y-%m-%d"))
                src = target.absolute(file.path)
                dst = target.absolute(posixpath.join(archive_path, file.path))
                log.debug(f'archiving {file.path} in {target.name}')
                if not dry_run:
                    _make_room(target, posixpath.join(archive_path, file.path))
                    create_path_for_file(
                        target, file.path, source_tree=target,
                        target_archive_prefix=archive_path, dry_run=dry_run
                    )
                    make_parent_writable(target, file.path)
                    make_parent_writable(target, posixpath.join(archive_path, file.path))
                    shutil.move(src, dst)
                    file.state = BackupState.ARCHIVED
                    target.move_file(file, posixpath.join(archive_path, file.path))

        archive_root = target.absolute(archive_directory)
        archives: List[str]
        if os.path.isdir(archive_root):
            archives = [
                a.name for a in
                filter(lambda a: a.is_dir(follow_symlinks=False), os.scandir(archive_root))
            ]
            dailies: List[str] = sorted(
                filter(lambda a: re.fullmatch(r'\d\d\d\d-\d\d-\d\d', a), archives),
                reverse=False
            )
            # keep 7 dailies and move the remaining into monthlies
            for daily in dailies[:-7]:
                monthly = daily[:7]  # extract first 7 chars (YYYY-mm)
                _move_archive_into(
                    posixpath.join(archive_directory, daily),
                    posixpath.join(archive_directory, monthly),
                    target,
                    dry_run
                )
            archives = [
                a.name for a in
                filter(lambda a: a.is_dir(follow_symlinks=False), os.scandir(archive_root))
            ]
            monthlies: List[str] = sorted(
                filter(lambda a: re.fullmatch(r'\d\d\d\d-\d\d', a), archives),
                reverse=False
            )
            # keep 6 monthlies and move the remaining into yearlies
            for monthly in monthlies[:-6]:
                yearly = monthly[:4]  # extract first 4 chars (YYYY)
                _move_archive_into(
                    posixpath.join(archive_directory, monthly),
                    posixpath.join(archive_directory, yearly),
                    target,
                    dry_run
                )


def _move_archive_into(from_archive, to_archive, target: BackupTarget, dry_run: bool):
    log.debug(f'moving archive {from_archive} to {to_archive} in {target.name}')
    old_archive = target.get_dir(from_archive)
    for file in target.all_files_below([old_archive]):
        file_relative_path = posixpath.relpath(file.path, from_archive)
        src = target.absolute(file.path)
        dst = target.absolute(posixpath.join(to_archive, file_relative_path))
        if not dry_run:
            _make_room(target, posixpath.join(to_archive, file_relative_path))
            create_path_for_file(
                target, file.path, source_tree=target,
                target_archive_prefix=to_archive, source_archive_prefix=from_archive, dry_run=dry_run
            )
            make_parent_writable(target, file.path)
            make_parent_writable(target, posixpath.join(to_archive, file_relative_path))
            shutil.move(src, dst)
            target.move_file(file, posixpath.join(to_archive, file_relative_path))


def _make_room(target: BackupTarget, path: str):
    """The newer entry wins: deletes what is at path, and files where a parent directory of path is needed."""
    parent = posixpath.dirname(path)
    while parent:
        file = target.get_file(parent)
        if file:
            _delete(target, file)
        parent = posixpath.dirname(parent)
    existing = target.get(path)
    if existing:
        _delete(target, existing)


def _delete(target: BackupTarget, node: TreeNode):
    path = target.absolute(node.path)
    log.debug(f'deleting "{node.path}" in {target.name}, replaced by a newer entry')
    if isinstance(node, DirNode):
        for child in target.children(node):
            _delete(target, child)
        make_parent_writable(target, node.path)
        remove_directory(path)
    else:
        make_parent_writable(target, node.path)
        remove_file(path)
    target.remove_node(node)
