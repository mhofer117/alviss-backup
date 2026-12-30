import logging
import os
import posixpath
import stat
from contextlib import suppress
from datetime import datetime

from alviss_backup.restore.content import Content
from alviss_backup.state import BackupState, BackupTarget, FileNode, State, Tree
from alviss_backup.util import format_size, remove_directory, remove_file

from .modification_times import sync_pending_directory_times
from .permissions import make_parent_writable, restore_directory_permissions

log = logging.getLogger("rich")


def prune_old_files(state: State, before: datetime, dry_run: bool) -> list[str]:
    """
    Deletes files which were removed from the source at or before the given local time: archived ones, and obsolete ones
    which the next backup would archive or delete.
    Only relies on the state, which is not saved. Returns the files which could not be deleted.
    """
    failed: list[str] = []
    with restore_directory_permissions(state.targets):
        for target in state.targets:
            files = _get_prunable(target, before)
            if not target.is_available():
                if files:
                    log.warning(
                        f"target {target.name} is offline, not pruning {len(files)} files "
                        f"({format_size(_total_size(files))}). Mount it and run the command again"
                    )
                continue
            if not dry_run:
                _check_complete_backup(state, files)
            pruned = _prune_files(target, files, failed, dry_run)
            log.info(
                f"{len(pruned)} old files {'would be ' if dry_run else ''}deleted in {target.name}, "
                f"size: {format_size(_total_size(pruned))}"
            )
        sync_pending_directory_times(state.targets, dry_run)
    return failed


def _get_prunable(target: BackupTarget, before: datetime) -> list[FileNode]:
    files: list[FileNode] = []
    for file in target.all_files():
        removed_at = _removal_time(file)
        if removed_at and removed_at <= before:
            files.append(file)
    return files


def _removal_time(file: FileNode) -> datetime | None:
    """None for files which must not be deleted, or if the time is not known."""
    # MOVED files are a current backup, also the ones in the archive: they were restored, and the next run moves them back.
    # IGNORE is the state of the files alviss needs itself, and of all which are matched by --exclude
    if file.state == BackupState.ARCHIVED:
        return BackupTarget.archived_removal_time(file)
    if file.state == BackupState.OBSOLETE and file.removed_at:
        return datetime.fromtimestamp(file.removed_at)
    return None


def _total_size(files: list[FileNode]) -> int:
    return sum(file.size for file in files)


def _check_complete_backup(state: State, files: list[FileNode]):
    """The time of the last complete backup is of no use anymore if files are deleted which still existed then."""
    if state.is_complete or not state.last_complete_backup:
        return
    last_complete = datetime.fromisoformat(state.last_complete_backup).astimezone().replace(tzinfo=None)
    for file in files:
        removed_at = _removal_time(file)
        if removed_at and removed_at > last_complete:
            state.forget_complete_backup()
            return


def _prune_files(target: BackupTarget, files: list[FileNode], failed: list[str], dry_run: bool) -> list[FileNode]:
    """Returns the deleted files. The ones which could not be deleted are added to failed."""
    pruned: list[FileNode] = []
    directories: set[str] = set()
    for index, file in enumerate(files):
        path = target.absolute(file.path)
        try:
            content = Content.on_disk(path) if _is_directory(target, posixpath.dirname(file.path)) else None
            # a backup which was killed may have replaced it by a newer version without saving the state
            if not content or not content.is_copy_of(Content.of_node(file)):
                log.warning(f'"{path}" is not in the state which was last seen, keeping it. Run "refresh" first')
                continue
            log.debug(f'deleting "{file.path}" in {target.name}')
            if not dry_run:
                make_parent_writable(target, file.path)
                remove_file(path)
            pruned.append(file)
        except OSError as error:
            if not target.is_available():
                # the files are only missing here, not on the disk
                log.error(f"target {target.name} at {target.root} went offline, skipping its remaining files")
                failed.extend(f"{remaining.path} ({target.name})" for remaining in files[index:])
                return pruned
            if not isinstance(error, (FileNotFoundError, NotADirectoryError)):
                log.error(f"cannot delete {file.path} in {target.name}: {error}")
                failed.append(f"{file.path} ({target.name})")
                continue
            log.debug(f'"{file.path}" does not exist anymore in {target.name}')
        if not dry_run:
            target.remove_node(file)
            directories.add(posixpath.dirname(file.path))
    for directory in directories:
        _remove_empty_directories(target, directory)
    # they may be missing as well if the state is outdated
    target.dirs_pending_mtime = {path for path in target.dirs_pending_mtime if _exists_as_directory(target, path)}
    return pruned


def _is_directory(target: BackupTarget, path: str) -> bool:
    """
    Whether the directory and all of its parents are neither links nor junctions, which may lead out of the target.
    One of them may have been replaced since the last scan. Raises an OSError if they do not exist.
    """
    if path:
        # from the top, or the check itself would follow links
        if not _is_directory(target, posixpath.dirname(path)):
            return False
        info = os.lstat(target.absolute(path))
        return stat.S_ISDIR(info.st_mode) and not Tree.is_junction(info)
    return True


def _exists_as_directory(target: BackupTarget, path: str) -> bool:
    with suppress(OSError):
        return _is_directory(target, path)
    return False


def _remove_empty_directories(target: BackupTarget, path: str):
    """Removes the directory and its parents as far as they are empty, but not the root of the target."""
    while path:
        node = target.get_dir(path)
        if not node or node.children:
            return
        try:
            if not _is_directory(target, path):
                return
            make_parent_writable(target, path)
            remove_directory(target.absolute(path))
        except (FileNotFoundError, NotADirectoryError):
            if not target.is_available():
                return
        except OSError as error:
            # it may contain something which is not in the state, e.g. an excluded directory which is not readable
            log.info(f'keeping directory "{path}" in {target.name}: {error}')
            return
        target.remove_node(node)
        path = posixpath.dirname(path)
