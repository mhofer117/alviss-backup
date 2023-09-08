import filecmp
import logging
import os
import re
import shutil
import stat
import sys
from copy import copy
from datetime import date
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from rich.console import Group as ConsoleGroup
from rich.live import Live
from rich.progress import Progress, SpinnerColumn, MofNCompleteColumn, \
    TextColumn, DownloadColumn, \
    TaskProgressColumn, TransferSpeedColumn, TimeRemainingColumn, \
    TimeElapsedColumn
from rich.table import Column

import alviss_backup.logging
from alviss_backup.constants import archive_directory
from alviss_backup.state import Tree, BackupState, BackupTarget, FileNode, \
    DirNode

log = logging.getLogger("rich")


def perform_moves(targets: List[BackupTarget], source_tree: Tree, dry_run: bool):
    for target in targets:
        if not target.is_available():
            continue
        moved_files = target.get_moved()
        if moved_files:
            log.info(f'moving files in {target.name}')
            for file in moved_files:
                if file.moved_to is None:
                    log.warning(f'missing moved_to in MOVED file, skipping: {file.path} in {target.name}')
                    continue
                original = source_tree.get_file(file.moved_to)
                if not original:
                    log.warning(f"source file not found in tree: {file.moved_to}")
                    continue
                source_original_path = os.path.join(source_tree.root, file.moved_to)
                log.debug(f'moving file from "{file.path}" to "{file.moved_to}" in "{target.name}"')
                target_old_path = os.path.join(target.root, file.path)
                if not filecmp.cmp(source_original_path, target_old_path, shallow=False):
                    log.info(f"file does not match source, not moving: {file.path} to {file.moved_to} in {target.name}")
                    file.state = BackupState.OBSOLETE
                    file.moved_to = None
                    continue
                target_new_path = os.path.join(target.root, file.moved_to)
                if not dry_run:
                    if os.path.isdir(target_new_path):
                        shutil.rmtree(target_new_path)
                    elif os.path.exists(target_new_path):
                        os.remove(target_new_path)
                    create_path_for_file(target, file.moved_to, source_tree, dry_run=dry_run)
                    shutil.move(target_old_path, target_new_path)
                    target.move_file(file, file.moved_to)
                    file.state = BackupState.BACKED_UP
                    file.moved_to = None


def archive_old_files(targets: List[BackupTarget], excludes: List[str], dry_run: bool):
    exclude_patterns: List[re.Pattern] = list(map(re.compile, excludes))
    for target in targets:
        if not target.is_available():
            continue
        obsolete_files = target.get_obsolete()
        if obsolete_files:
            log.info(f'archiving old files in {target.name}')
            for file in obsolete_files:
                if any(pattern.search(file.path) for pattern in exclude_patterns):
                    path = os.path.join(target.root, file.path)
                    log.debug(f'removing file (excluded from archiving) "{file.path}" in {target.name}')
                    if not dry_run:
                        os.remove(path)
                        target.remove_node(file)
                    continue
                removed_at = date.today()
                if file.removed_at:
                    removed_at = date.fromtimestamp(file.removed_at)
                archive_path = os.path.join(archive_directory, removed_at.strftime("%Y-%m-%d"))
                src = os.path.join(target.root, file.path)
                dst = os.path.join(target.root, archive_path, file.path)
                log.debug(f'archiving {file.path} in {target.name}')
                if not dry_run:
                    if os.path.isdir(dst):
                        shutil.rmtree(dst)
                    elif os.path.exists(dst):
                        os.remove(dst)
                    create_path_for_file(
                        target, file.path, source_tree=target,
                        target_archive_prefix=archive_path, dry_run=dry_run
                    )
                    shutil.move(src, dst)
                    file.state = BackupState.ARCHIVED
                    target.move_file(file, os.path.join(archive_path, file.path))

        archive_root = os.path.join(target.root, archive_directory)
        if os.path.isdir(archive_root):
            archives: List[str] = list(map(
                lambda a: a.name,
                filter(lambda a: a.is_dir(follow_symlinks=False), os.scandir(archive_root))
            ))
            dailies: List[str] = list(
                sorted(filter(lambda a: re.fullmatch(r'\d\d\d\d-\d\d-\d\d', a), archives), reverse=False)
            )
            # keep 7 dailies and move the remaining into monthlies
            for daily in dailies[:-7]:
                monthly = daily[:7]  # extract first 7 chars (YYYY-mm)
                _move_archive_into(
                    os.path.join(archive_directory, daily),
                    os.path.join(archive_directory, monthly),
                    target,
                    dry_run
                )
                pass
            archives: List[str] = list(map(
                lambda a: a.name,
                filter(lambda a: a.is_dir(follow_symlinks=False), os.scandir(archive_root))
            ))
            monthlies: List[str] = list(
                sorted(filter(lambda a: re.fullmatch(r'\d\d\d\d-\d\d', a), archives), reverse=False)
            )
            # keep 6 monthlies and move the remaining into yearlies
            for monthly in monthlies[:-6]:
                yearly = monthly[:4]  # extract first 4 chars (YYYY)
                _move_archive_into(
                    os.path.join(archive_directory, monthly),
                    os.path.join(archive_directory, yearly),
                    target,
                    dry_run
                )
                pass
            pass


def _move_archive_into(from_archive, to_archive, target: BackupTarget, dry_run: bool):
    log.debug(f'moving archive {from_archive} to {to_archive} in {target.name}')
    old_archive = target.get_dir(from_archive)
    for file in target.all_files_below([old_archive]):
        file_relative_path = os.path.relpath(file.path, from_archive)
        src = os.path.join(target.root, file.path)
        dst = os.path.join(target.root, to_archive, file_relative_path)
        if not dry_run:
            if os.path.isdir(dst):
                shutil.rmtree(dst)
            elif os.path.exists(dst):
                os.remove(dst)
            create_path_for_file(
                target, file.path, source_tree=target,
                target_archive_prefix=to_archive, source_archive_prefix=from_archive, dry_run=dry_run
            )
            shutil.move(src, dst)
            target.move_file(file, os.path.join(to_archive, file_relative_path))


def clean_old_files(targets: List[BackupTarget]):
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
                os.remove(path)
                target.remove_node(file)


def clean_obsolete_dirs(targets: List[BackupTarget], dry_run: bool):
    for target in targets:
        if not target.is_available():
            continue
        for node in sorted(target.all_dirs(), key=lambda d: d.depth, reverse=True):
            if len(node.children) > 0:
                continue
            log.debug(f'removing {node.path} in {target.name}')
            if not dry_run:
                os.rmdir(os.path.join(target.root, node.path))
                target.remove_node(node)


def sync_permissions(targets: List[BackupTarget], source_tree: Tree, dry_run: bool):
    for target in targets:
        if not target.is_available():
            continue
        for node in target.all():
            if all(c.state != BackupState.BACKED_UP for c in target.all_files_below([node])):
                continue
            source = source_tree.get(node.path)
            if not source:
                log.warning(f"source not found in tree: {node.path}")
                continue
            if not node.permissions_equal(source):
                log.debug(f'updating permissions of {node.path} in {target.name}')
                dst = os.path.join(target.root, node.path)
                if not dry_run:
                    set_permissions(dst, source.mode, source.uid, source.gid)


def sync_pending_directory_times(targets: List[BackupTarget], dry_run):
    for target in targets:
        if not target.is_available():
            continue
        for dir_pending_mtime in list(set(target.dirs_pending_mtime)):  # list(set(..)) will get only unique entries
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
            dst = os.path.join(target.root, node.path)
            if not dry_run:
                os.utime(dst, (node.mtime, node.mtime))
        target.dirs_pending_mtime = []


def sync_directory_times_from_source(targets: List[BackupTarget], source_tree: Tree, dry_run):
    for target in targets:
        if not target.is_available():
            continue
        for node in target.all_dirs():
            if all(c.state != BackupState.BACKED_UP for c in target.all_files_below([node])):
                continue
            if node.path == "":
                # do not sync mtime of root path
                continue
            source = source_tree.get(node.path)
            if not source:
                log.warning(f"source not found in tree: {node.path}")
                continue
            if node.mtime != source.mtime:
                log.debug(f'updating mtime of {node.path} in {target.name}')
                dst = os.path.join(target.root, node.path)
                if not dry_run:
                    os.utime(dst, (source.mtime, source.mtime))
                if node.path in target.dirs_pending_mtime:
                    target.dirs_pending_mtime.remove(node.path)


def backup(files_for_targets: List[Tuple[BackupTarget, List[FileNode]]], source_tree: Tree, dry_run: bool = False):
    task_progress = Progress(
        SpinnerColumn(),
        TextColumn("Processing targets"),
        MofNCompleteColumn(),
        TimeElapsedColumn(),
        expand=False
    )
    target_progress = Progress(
        SpinnerColumn(),
        TextColumn("{task.description} Processing {task.fields[suffix]}",
                   table_column=Column(max_width=70, overflow="fold")),
        TextColumn(
            "{task.fields[current]:{task.fields[count_len]}d}/{task.fields[count]}",
            style="progress.download",
        ),  # custom MofNCompleteColumn
        TaskProgressColumn(),
        TimeRemainingColumn(),
        DownloadColumn(binary_units=True),
        TransferSpeedColumn(),
        TimeElapsedColumn(),
        expand=True
    )
    with Live(ConsoleGroup(task_progress, target_progress, fit=True), console=alviss_backup.logging.stdout):
        targets_task = task_progress.add_task(
            "", total=len(files_for_targets), visible=len(files_for_targets) > 1
        )
        for target, files in files_for_targets:
            if not target.is_available():
                task_progress.update(targets_task, advance=1)
                continue
            current = 0
            files_size = sum(file.size for file in files)
            files_task = target_progress.add_task(
                f"{target.name}:",
                total=files_size, suffix='', current=current, count=len(files), count_len=len(str(len(files)))
            )
            for file in files:
                target_progress.update(files_task, suffix=file.path, current=current)
                current += 1
                log.debug(f'backing up {file.path} to {target.name}')
                original = source_tree.get_file(file.path)
                if not original:
                    log.warning(f"source file not found in tree: {file.path}")
                    continue
                src = os.path.join(source_tree.root, file.path)
                dst = os.path.join(target.root, file.path)
                # create required directories
                create_path_for_file(target, file.path, source_tree, dry_run=dry_run)
                progress: Callable[[int], None] = lambda chunk: target_progress.update(files_task, advance=chunk)
                if not dry_run:
                    # copy file, use 512 bytes up to 10MiB buffer size, depending on file size
                    if copy_file(src, dst, buffer_size=max(512, min(file.size, 10485760)), progress=progress):
                        # copy timestamps
                        os.utime(dst, (file.mtime, file.mtime))  # should be (atime, mtime), but I don't care about atime
                        # copy permissions
                        set_permissions(dst, file.mode, file.uid, file.gid)
                        # update states and add to target
                        original.state = BackupState.BACKED_UP
                        file.state = BackupState.BACKED_UP
                        target.add_node(copy(file))
                else:
                    progress(file.size)
            target_progress.update(files_task, suffix="done", current=current)
            task_progress.update(targets_task, advance=1)


def create_path_for_file(
    target: BackupTarget, file_path: str, source_tree: Tree, *,
    target_archive_prefix: Optional[str] = None, source_archive_prefix: Optional[str] = None,
    dry_run: bool = False
):
    if target_archive_prefix:
        # create archive path with permissions/ownership of source_tree root directory
        root: DirNode = source_tree.get_dir("")
        parents: List[str] = _extract_directories_from_path(target_archive_prefix, True)
        while parents:
            _create_path(parents.pop(), target, root, dry_run)
    if source_archive_prefix:
        file_relative_path = os.path.relpath(file_path, source_archive_prefix)
        parents: List[str] = _extract_directories_from_path(file_relative_path, False)
    else:
        parents: List[str] = _extract_directories_from_path(file_path, False)
    while parents:
        path = parents.pop()
        if source_archive_prefix:
            source_path = os.path.join(source_archive_prefix, path)
            source = source_tree.get_dir(source_path)
        else:
            source = source_tree.get_dir(path)
        if target_archive_prefix:
            path = os.path.join(target_archive_prefix, path)
        _create_path(path, target, source, dry_run)


def _create_path(path: str, target: BackupTarget, source: DirNode, dry_run: bool = False):
    dst = os.path.join(target.root, path)
    existing: Optional[DirNode] = target.get_dir(path)
    if not existing:
        if not dry_run:
            os.mkdir(dst)
            set_permissions(dst, source.mode, source.uid, source.gid)
            node = DirNode(
                path,
                depth=len(Path(path).parents) - 1, size=source.size, mtime=source.mtime, mode=source.mode, uid=source.uid,
                gid=source.gid, size_on_disk=None,
                children=[]
            )
            target.add_node(node)
            target.dirs_pending_mtime.append(node.path)
    elif not existing.permissions_equal(source):
        if not dry_run:
            existing.mtime = source.mtime
            existing.mode = source.mode
            existing.uid = source.uid
            existing.gid = source.gid
            set_permissions(dst, source.mode, source.uid, source.gid)
        target.dirs_pending_mtime.append(existing.path)


def _extract_directories_from_path(from_path: str, is_dir: bool) -> List[str]:
    if from_path == "":
        return []
    path = from_path
    parents: List[str] = []
    if is_dir:
        parents.append(path)
    while path != "":
        path = os.path.dirname(path)
        parents.append(path)
    parents.pop()  # pop root path
    return parents


def copy_file(src: str, dst: str, *, buffer_size: int = 4096, progress: Callable[[int], None] = None) -> bool:
    if not os.path.isfile(src) and not os.path.islink(src):
        log.warning(f'not a file or symlink, skipping: {src}')
        return False
    if os.path.isdir(dst):
        if len(os.listdir(dst)) == 0:
            os.rmdir(dst)
        else:
            log.warning(f'dst is a directory with content, cannot copy file to: {dst}')
            return False
    # copy content
    # shutil.copyfile(src, dst, follow_symlinks=False)
    try:
        with open(src, 'rb') as fin, open(dst, 'wb') as fout:
            while chunk := fin.read(buffer_size):
                fout.write(chunk)
                if progress:
                    progress(len(chunk))
    except KeyboardInterrupt:
        log.error(f'copy interrupted, removing incomplete file {dst}')
        os.remove(dst)
        sys.exit(130)
    return True


def set_permissions(dst: str, mode: int, uid: Optional[int], gid: Optional[int]):
    # os implementation of chmod is buggy and will error if follow_symlinks is false but not supported,
    # even if src is a file, so the error is useless...
    # for this reason, set follow_symlinks to True unless the file is actually a symlink
    follow_symlinks = True
    if os.path.islink(dst):
        follow_symlinks = False
    # ignore flags and extended filesystem attributes (for now), see shutil.copystat/shutil._copyxattr
    try:
        # copy mode (as far as possible)
        os.chmod(dst, stat.S_IMODE(mode), follow_symlinks=follow_symlinks)
    except NotImplementedError:
        # chmod not supported for symlinks on this platform, ignore
        pass
    if getattr(os, 'chown', False) and (uid or gid):
        # copy ownership if possible
        if uid is None:
            uid = -1
        if gid is None:
            gid = -1
        os.chown(dst, uid, gid, follow_symlinks=False)
