import logging
import os
import posixpath
from pathlib import PurePosixPath

from alviss_backup.state import BackupTarget, DirNode, Tree
from alviss_backup.util import set_permissions

from .permissions import make_parent_writable

log = logging.getLogger("rich")


def create_path_for_file(
    target: BackupTarget,
    file_path: str,
    source_tree: Tree,
    *,
    target_archive_prefix: str | None = None,
    source_archive_prefix: str | None = None,
    dry_run: bool = False,
):
    parents: list[str]
    if target_archive_prefix:
        # create archive path with permissions/ownership of source_tree root directory
        root: DirNode | None = source_tree.get_dir("")
        if not root:
            raise ValueError("Source tree root directory not found")
        parents = _extract_directories_from_path(target_archive_prefix, True)
        while parents:
            _create_path(parents.pop(), target, root, dry_run)
    if source_archive_prefix:
        file_relative_path = posixpath.relpath(file_path, source_archive_prefix)
        parents = _extract_directories_from_path(file_relative_path, False)
    else:
        parents = _extract_directories_from_path(file_path, False)
    while parents:
        path = parents.pop()
        if source_archive_prefix:
            source_path = posixpath.join(source_archive_prefix, path)
            source = source_tree.get_dir(source_path)
            if not source:
                raise ValueError(f"Source directory not found for path: {source_path}")
        else:
            source = source_tree.get_dir(path)
            if not source:
                raise ValueError(f"Source directory not found for path: {path}")
        if target_archive_prefix:
            path = posixpath.join(target_archive_prefix, path)
        _create_path(path, target, source, dry_run)


def _create_path(path: str, target: BackupTarget, source: DirNode, dry_run: bool = False):
    dst = target.absolute(path)
    existing: DirNode | None = target.get_dir(path)
    if not existing:
        if not dry_run:
            make_parent_writable(target, path)
            os.mkdir(dst)
            target.dirs_pending_mode.pop(path, None)  # may remain from a removed directory of the same path
            set_permissions(dst, source.mode, source.uid, source.gid)
            node = DirNode(
                path,
                depth=len(PurePosixPath(path).parents) - 1,
                size=source.size,
                mtime=source.mtime,
                mode=source.mode,
                uid=source.uid,
                gid=source.gid,
                _size_on_disk=None,
                children=[],
            )
            target.add_node(node)
            target.dirs_pending_mtime.add(node.path)
    elif not existing.permissions_equal(source):
        if not dry_run:
            existing.mtime = source.mtime
            existing.mode = source.mode
            existing.uid = source.uid
            existing.gid = source.gid
            target.dirs_pending_mode.pop(path, None)
            set_permissions(dst, source.mode, source.uid, source.gid)
        target.dirs_pending_mtime.add(existing.path)


def _extract_directories_from_path(from_path: str, is_dir: bool) -> list[str]:
    if from_path == "":
        return []
    path = from_path
    parents: list[str] = []
    if is_dir:
        parents.append(path)
    while path != "":
        path = posixpath.dirname(path)
        parents.append(path)
    parents.pop()  # pop root path
    return parents
