import logging
import os
import sys
from copy import copy
from typing import Callable, List, Tuple, Optional

from rich.console import Group as ConsoleGroup
from rich.live import Live
from rich.progress import Progress, SpinnerColumn, MofNCompleteColumn, \
    TextColumn, DownloadColumn, \
    TaskProgressColumn, TransferSpeedColumn, TimeRemainingColumn, \
    TimeElapsedColumn
from rich.table import Column

import alviss_backup.logging
from alviss_backup.state import Tree, BackupState, BackupTarget, FileNode
from .paths import create_path_for_file
from .permissions import _set_permissions, make_parent_writable

log = logging.getLogger("rich")


def backup(
    files_for_targets: List[Tuple[BackupTarget, List[FileNode]]], source_tree: Tree, dry_run: bool = False
) -> List[str]:
    """Returns the files which could not be backed up."""
    failed: List[str] = []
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
                   table_column=Column(max_width=70, overflow="fold"), markup=False),  # file names are not markup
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
                failed.extend(f'{file.path} ({target.name})' for file in files)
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
                    make_parent_writable(target, file.path)
                    # copy file, use 512 bytes up to 10MiB buffer size, depending on file size
                    if _copy_file(src, dst, file.size, buffer_size=max(512, min(file.size, 10485760)), progress=progress):
                        if not os.path.islink(dst):
                            # copy timestamps
                            os.utime(dst, (file.mtime, file.mtime))  # should be (atime, mtime), but I don't care about atime
                        elif os.utime in os.supports_follow_symlinks:
                            os.utime(dst, (file.mtime, file.mtime), follow_symlinks=False)
                        # copy permissions
                        _set_permissions(dst, file.mode, file.uid, file.gid)
                        # update states and add to target
                        original.state = BackupState.BACKED_UP
                        file.state = BackupState.BACKED_UP
                        target.add_node(copy(file))
                    elif os.path.isfile(src) or os.path.islink(src):
                        # no failure if the file vanished since the scan, or if it is a special file like a pipe
                        failed.append(f'{file.path} ({target.name})')
                else:
                    progress(file.size)
            target_progress.update(files_task, suffix="done", current=current)
            task_progress.update(targets_task, advance=1)
    return failed


def _copy_file(src: str, dst: str, size: int, *, buffer_size: int = 4096, progress: Optional[Callable[[int], None]] = None) -> bool:
    if not os.path.isfile(src) and not os.path.islink(src):
        log.warning(f'not a file or symlink, skipping: {src}')
        return False
    if os.path.isdir(dst) and not os.path.islink(dst):
        if len(os.listdir(dst)) == 0:
            os.rmdir(dst)
        else:
            log.warning(f'dst is a directory with content, cannot copy file to: {dst}')
            return False
    if os.path.islink(dst):
        os.unlink(dst)
    if os.path.islink(src):
        try:
            os.symlink(os.readlink(src), dst)
            if progress:
                progress(size)
            return True
        except OSError as error:
            log.error(f'could not copy symlink {src} to {dst}: {error}', exc_info=False)
            return False
    try:
        with open(src, 'rb') as fin, open(dst, 'wb') as fout:
            while chunk := fin.read(buffer_size):
                fout.write(chunk)
                if progress:
                    progress(len(chunk))
    except KeyboardInterrupt:
        log.error(f'copy interrupted, removing incomplete file {dst}')
        if os.path.exists(dst):
            os.remove(dst)
        sys.exit(130)
    except OSError as error:
        log.error(f'copy failed for {src}: {error}', exc_info=False)
        if os.path.exists(dst):
            os.remove(dst)
        return False
    return True
