import filecmp
import logging
import os
import posixpath
import shutil
import uuid

from alviss_backup.constants import move_staging_prefix
from alviss_backup.state import BackupState, BackupTarget, FileNode, Tree

from .cleanup import clean_obsolete_dirs
from .paths import create_path_for_file
from .permissions import make_parent_writable

log = logging.getLogger("rich")

# keeps temporary names well below the usual limit of 255 bytes, including prefix and id
max_staged_name_bytes = 80


def verify_moves(targets: list[BackupTarget], source_tree: Tree):
    """
    Turns MOVED files which do not match the source into OBSOLETE files, or into ARCHIVED ones if they are in the archive.
    Must run before obsolete files are removed.
    """
    for target in targets:
        if not target.is_available():
            continue
        for file in target.get_moved():
            if file.moved_to is None:
                log.warning(f"missing moved_to in MOVED file, skipping: {file.path} in {target.name}")
                continue
            original = source_tree.get_file(file.moved_to)
            if not original:
                log.warning(f"source file not found in tree: {file.moved_to}")
                continue
            source_path = source_tree.absolute(file.moved_to)
            try:
                matches = _same_content(source_path, target.absolute(file.path))
            except FileNotFoundError:
                if os.path.lexists(source_path):
                    raise
                matches = False
            if matches:
                continue
            if not os.path.lexists(source_path):
                # neither move nor remove the copy, the next run decides with a new scan
                log.warning(f"source file was deleted, not moving: {file.path} to {file.moved_to} in {target.name}")
                file.state = BackupState.ARCHIVED if BackupTarget.is_archive_path(file.path) else BackupState.IGNORE
                file.moved_to = None
                original.state = BackupState.IGNORE
                continue
            log.info(f"file does not match source, not moving: {file.path} to {file.moved_to} in {target.name}")
            _reject_move(file, original)


def stage_moves(targets: list[BackupTarget], source_tree: Tree, dry_run: bool):
    """
    Moves the files accepted by verify_moves out of the way, to temporary names. Destinations may be occupied by other
    moved files (chains, swaps). Must run before obsolete files are archived, those may take the place of a file which is
    moved out of the archive.
    """
    for target in targets:
        if not target.is_available():
            continue
        moved_files = [file for file in target.get_moved() if _is_movable(file, source_tree)]
        if not moved_files:
            continue
        log.info(f"moving files in {target.name}")
        for file in moved_files:
            log.debug(f'moving file from "{file.path}" to "{file.moved_to}" in "{target.name}"')
        if dry_run:
            continue
        for file in moved_files:
            _move(target, file, _staging_name(file.path))


def complete_moves(targets: list[BackupTarget], source_tree: Tree, dry_run: bool):
    """Moves the files from stage_moves to their destination. Must run after obsolete files are removed, never overwrites."""
    if dry_run:
        return
    for target in targets:
        if not target.is_available():
            continue
        moved_files = [file for file in target.get_moved() if _is_movable(file, source_tree)]
        if not moved_files:
            continue
        # a destination may be a directory which is empty now, the cleanup in the backup command runs too late for that
        clean_obsolete_dirs([target])
        for file in moved_files:
            # moved_to has already been verified by calling is_movable above, so it is safe to use it here
            moved_to: str = file.moved_to  # type: ignore[assignment]
            try:
                create_path_for_file(target, moved_to, source_tree)
                _move(target, file, moved_to)
            except FileExistsError as error:
                # e.g. names which only differ in upper and lower case, if the target ignores that
                log.error(f"cannot move file to {moved_to} in {target.name}: {error}")
                _reject_move(file, source_tree.get_file(moved_to))
                continue
            file.state = BackupState.BACKED_UP
            file.removed_at = None
            file.moved_to = None


def _same_content(first: str, second: str) -> bool:
    """Symlinks are compared by their link target, without following them."""
    if os.path.islink(first) or os.path.islink(second):
        return os.path.islink(first) and os.path.islink(second) and os.readlink(first) == os.readlink(second)
    return filecmp.cmp(first, second, shallow=False)


def _reject_move(file: FileNode, original: FileNode | None):
    # archived files must not be removed or archived again
    file.state = BackupState.ARCHIVED if BackupTarget.is_archive_path(file.path) else BackupState.OBSOLETE
    file.moved_to = None
    if original:
        original.state = BackupState.NOT_BACKED_UP


def _is_movable(file: FileNode, source_tree: Tree) -> bool:
    return file.moved_to is not None and source_tree.get_file(file.moved_to) is not None


def _staging_name(path: str) -> str:
    """Temporary name which keeps the file recognisable in case it is left behind."""
    name = posixpath.basename(path)
    if name.startswith(move_staging_prefix):
        name = name[len(move_staging_prefix) + 33 :]  # leftover of an earlier run, drop its prefix and id
    while len(os.fsencode(name)) > max_staged_name_bytes:
        middle = len(name) // 2
        name = name[:middle] + name[middle + 1 :]  # truncate in the middle to keep the extension
    return f"{move_staging_prefix}{uuid.uuid4().hex}-{name}"


def _move(target: BackupTarget, file: FileNode, new_path: str):
    src = target.absolute(file.path)
    dst = target.absolute(new_path)
    # the tree does not know about e.g. case-insensitive filesystems, so check the disk as well
    if os.path.lexists(dst):
        raise FileExistsError(f'not overwriting "{dst}" with "{src}"')
    make_parent_writable(target, file.path)
    make_parent_writable(target, new_path)
    shutil.move(src, dst)
    target.move_file(file, new_path, replace=False)
