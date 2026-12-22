import filecmp
import logging
import os
import shutil
import time
import uuid
from typing import List

from alviss_backup.constants import move_staging_prefix
from alviss_backup.state import Tree, BackupState, BackupTarget, FileNode
from .cleanup import clean_obsolete_dirs
from .paths import create_path_for_file

log = logging.getLogger("rich")

# keeps temporary names well below the usual limit of 255 bytes, including prefix and id
max_staged_name_bytes = 80


def verify_moves(targets: List[BackupTarget], source_tree: Tree):
    """Turns MOVED files which cannot be moved into OBSOLETE files. Must run before obsolete files are removed."""
    for target in targets:
        if not target.is_available():
            continue
        for file in target.get_moved():
            if file.moved_to is None:
                log.warning(f'missing moved_to in MOVED file, skipping: {file.path} in {target.name}')
                continue
            original = source_tree.get_file(file.moved_to)
            if not original:
                log.warning(f"source file not found in tree: {file.moved_to}")
                continue
            source_path = os.path.join(source_tree.root, file.moved_to)
            if not filecmp.cmp(source_path, os.path.join(target.root, file.path), shallow=False):
                log.info(f"file does not match source, not moving: {file.path} to {file.moved_to} in {target.name}")
            elif _is_blocked(target, file.moved_to, source_tree):
                log.warning(f"destination is occupied, not moving: {file.path} to {file.moved_to} in {target.name}")
            else:
                continue
            file.state = BackupState.OBSOLETE
            file.removed_at = time.time()
            file.moved_to = None
            original.state = BackupState.NOT_BACKED_UP


def perform_moves(targets: List[BackupTarget], source_tree: Tree, dry_run: bool):
    """Moves the files accepted by verify_moves. Must run after obsolete files are removed, never overwrites."""
    for target in targets:
        if not target.is_available():
            continue
        moved_files = [file for file in target.get_moved() if _is_movable(file, source_tree)]
        if not moved_files:
            continue
        log.info(f'moving files in {target.name}')
        for file in moved_files:
            log.debug(f'moving file from "{file.path}" to "{file.moved_to}" in "{target.name}"')
        if dry_run:
            continue
        # move all files out of the way first, destinations may be occupied by other moved files (chains, swaps)
        for file in moved_files:
            _move(target, file, _staging_name(file.path))
        # a destination may be a directory which is empty now, the cleanup in the backup command runs too late for that
        clean_obsolete_dirs([target])
        for file in moved_files:
            create_path_for_file(target, file.moved_to, source_tree)
            _move(target, file, file.moved_to)
            file.state = BackupState.BACKED_UP
            file.moved_to = None


def _is_movable(file: FileNode, source_tree: Tree) -> bool:
    return file.moved_to is not None and source_tree.get_file(file.moved_to) is not None


def _is_blocked(target: BackupTarget, path: str, source_tree: Tree) -> bool:
    """Whether a file stays in place during this run which is at path, below it, or where a parent directory is needed."""
    node = target.get(path)
    occupants: List[FileNode] = target.all_files_below([node]) if node else []
    parent = os.path.dirname(path)
    while parent:
        # get possible conflicting files (not directories)
        ancestor = target.get_file(parent)
        if ancestor:
            occupants.append(ancestor)
        parent = os.path.dirname(parent)
    return any(
        file.state != BackupState.OBSOLETE and not (file.state == BackupState.MOVED and _is_movable(file, source_tree))
        for file in occupants
    )


def _staging_name(path: str) -> str:
    """Temporary name which keeps the file recognisable in case it is left behind."""
    name = os.path.basename(path)
    if name.startswith(move_staging_prefix):
        name = name[len(move_staging_prefix) + 33:]  # leftover of an earlier run, drop its prefix and id
    while len(os.fsencode(name)) > max_staged_name_bytes:
        middle = len(name) // 2
        name = name[:middle] + name[middle + 1:]  # truncate in the middle to keep the extension
    return f'{move_staging_prefix}{uuid.uuid4().hex}-{name}'


def _move(target: BackupTarget, file: FileNode, new_path: str):
    src = os.path.join(target.root, file.path)
    dst = os.path.join(target.root, new_path)
    # the tree does not know about e.g. case-insensitive filesystems, so check the disk as well
    if os.path.lexists(dst):
        raise FileExistsError(f'not overwriting "{dst}" with "{src}"')
    shutil.move(src, dst)
    target.move_file(file, new_path, replace=False)
