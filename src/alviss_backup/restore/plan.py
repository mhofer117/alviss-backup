import posixpath
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from alviss_backup.constants import (
    archive_directory,
    copy_staging_prefix,
    move_staging_prefix,
    state_staging_suffix,
    target_id_file,
    target_state_file,
)
from alviss_backup.state import BackupState, BackupTarget, FileNode, State

from .selection import RestoreSelection

_own_files = (target_state_file, target_state_file + state_staging_suffix, target_id_file)


@dataclass(frozen=True)
class Version:
    """A copy of a file on a target, in the version which was backed up until it was removed or replaced."""

    target: BackupTarget
    node: FileNode
    path: str  # in the source (relative to prefix), may be different from node.path if it was moved or archived
    prefix: str  # directory on the target which contains the path, empty unless archived
    removed_at: datetime | None  # the latest possible time, None if it is still current


@dataclass
class RestoreFile:
    path: str
    metadata: FileNode  # from the source if possible, a target may not support exact times and permissions
    copies: list[Version]  # all of the same version, at least one
    newer: FileNode | None  # the last known version in the source, if that one is not backed up


@dataclass
class RestorePlan:
    files: list[RestoreFile] = field(default_factory=list)
    # known files without any version which may be restored
    skipped: list[str] = field(default_factory=list)  # deleted, or not existing at the requested date
    not_backed_up: list[str] = field(default_factory=list)
    unmatched: list[str] = field(default_factory=list)  # parts of the selection for which there is nothing to restore


def create_plan(state: State, selection: RestoreSelection, at_date: datetime | None = None) -> RestorePlan:
    """Only relies on the state. Scanning the source would mark the lost files as removed."""
    plan = RestorePlan()
    unmatched = selection.files if selection.is_everything else selection.files | selection.patterns
    unmatched = {path for path in unmatched if path in selection.patterns or not _is_directory(state, path)}
    versions = _find_versions(state, selection)
    for path, path_versions in versions.items():
        source = state.tree.get_file(path)
        copies = _choose(path_versions, source, at_date)
        if not copies:
            plan.skipped.append(path)
            continue
        unmatched -= selection.matching(path) or set()
        metadata, newer = copies[0].node, None
        if source and any(copy.node.size_mtime_equals(source) for copy in copies):
            metadata = source
        elif source and not at_date and copies[0].removed_at:
            newer = source
        plan.files.append(RestoreFile(path, metadata, copies, newer))
    if not at_date:
        for file in state.tree.all_files():
            if file.state == BackupState.IGNORE or file.path in versions:
                continue
            matching = selection.matching(file.path)
            if matching is not None:
                unmatched -= matching
                plan.not_backed_up.append(file.path)
    plan.unmatched = sorted(unmatched)
    return plan


def _find_versions(state: State, selection: RestoreSelection) -> dict[str, list[Version]]:
    """The versions of all selected files, by path in the source."""
    versions: dict[str, list[Version]] = {}
    for target in state.targets:
        for node in target.all_files():
            # files which are excluded from the backup are only restored on explicit request
            if node.state == BackupState.IGNORE and selection.is_everything:
                continue
            version = _get_version(target, node)
            if version and selection.matching(version.path) is not None:
                versions.setdefault(version.path, []).append(version)
    return versions


def _get_version(target: BackupTarget, node: FileNode) -> Version | None:
    """Returns None for files which are no usable copy."""
    if node.state == BackupState.MOVED:
        # still at its old path on the target
        return Version(target, node, node.moved_to, "", None) if node.moved_to else None
    if (
        node.path in _own_files
        or node.path.startswith(move_staging_prefix)
        or posixpath.basename(node.path).startswith(copy_staging_prefix)
    ):
        return None
    if BackupTarget.is_archive_path(node.path):
        archived = BackupTarget.split_archive_path(node.path)
        end_of_period = _end_of_period(archived[0]) if archived else None
        if not archived or not end_of_period:
            return None
        period, path = archived
        # not known if the file was archived by an older version or found on the target by a scan
        removed_at = datetime.fromtimestamp(node.removed_at) if node.removed_at else end_of_period
        return Version(target, node, path, posixpath.join(archive_directory, period), removed_at)
    if node.state in (BackupState.BACKED_UP, BackupState.IGNORE):
        return Version(target, node, node.path, "", None)
    if node.state == BackupState.OBSOLETE:
        removed_at = datetime.fromtimestamp(node.removed_at) if node.removed_at else datetime.now()
        return Version(target, node, node.path, "", removed_at)
    return None


def _end_of_period(archive: str) -> datetime | None:
    """The end of the day, month or year of an archive. Its files were removed at some time before."""
    numbers = [int(number) for number in archive.split("-")]
    try:
        if len(numbers) == 3:
            return datetime(numbers[0], numbers[1], numbers[2]) + timedelta(days=1)
        if len(numbers) == 2:
            return (datetime(numbers[0], numbers[1], 1) + timedelta(days=31)).replace(day=1)
        return datetime(numbers[0] + 1, 1, 1)
    except (ValueError, OverflowError):
        return None


def _choose(versions: list[Version], source: FileNode | None, at_date: datetime | None) -> list[Version]:
    """All copies of the version to restore, empty if the file should not exist."""
    best: Version | None
    if at_date:
        # the last one which was written before the date, unless it was already removed again. An older one may still count
        # as existing, because its removal is only noticed by the next backup. It is chosen if both have the same time
        candidates = [
            version
            for version in versions
            if (not version.removed_at or version.removed_at > at_date) and version.node.mtime <= at_date.timestamp()
        ]
        # we choose newest version min(-) by mtime. If there are multiple candidates,
        # the oldest version by removed_at is chosen as the version closest to the at_date
        best = min(candidates, key=lambda v: (-v.node.mtime, v.removed_at or datetime.max), default=None)
    else:
        candidates = [version for version in versions if not version.removed_at]
        if not candidates and source and source.state != BackupState.IGNORE:
            candidates = versions  # the file was changed, but not backed up since. An old version is better than nothing
        best = max(candidates, key=lambda v: (v.removed_at or datetime.max, v.node.mtime), default=None)
    return [version for version in candidates if _is_same_version(version, best)] if best else []


def _is_same_version(first: Version, second: Version) -> bool:
    # either one may be on a file system with coarse times. The time of removal differs between targets
    return first.node.size_mtime_equals(second.node) or second.node.size_mtime_equals(first.node)


def _is_directory(state: State, path: str) -> bool:
    return any(tree.get_dir(path) for tree in (state.tree, *state.targets))
