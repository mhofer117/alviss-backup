import logging
import sys
from collections.abc import Callable

from rich.console import Group as ConsoleGroup
from rich.live import Live
from rich.progress import (
    DownloadColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)
from rich.table import Column

import alviss_backup.logging
from alviss_backup.state import BackupTarget, FileNode, Tree

from .copy_batch import CopyBatch
from .paths import create_path_for_file
from .permissions import make_parent_writable

log = logging.getLogger("rich")


def backup(
    files_for_targets: list[tuple[BackupTarget, list[FileNode]]],
    source_tree: Tree,
    check_source: Callable[[], None],
    dry_run: bool = False,
) -> list[str]:
    """Returns the files which could not be backed up. check_source has to abort if the source is offline."""
    failed: list[str] = []
    task_progress = Progress(
        SpinnerColumn(), TextColumn("Processing targets"), MofNCompleteColumn(), TimeElapsedColumn(), expand=False
    )
    target_progress = Progress(
        SpinnerColumn(),
        TextColumn(
            "{task.description} Processing {task.fields[suffix]}",
            table_column=Column(max_width=70, overflow="fold"),
            markup=False,
        ),  # file names are not markup
        TextColumn(
            "{task.fields[current]:{task.fields[count_len]}d}/{task.fields[count]}",
            style="progress.download",
        ),  # custom MofNCompleteColumn
        TaskProgressColumn(),
        TimeRemainingColumn(),
        DownloadColumn(binary_units=True),
        TransferSpeedColumn(),
        TimeElapsedColumn(),
        expand=True,
    )
    with Live(ConsoleGroup(task_progress, target_progress, fit=True), console=alviss_backup.logging.stdout):
        targets_task = task_progress.add_task("", total=len(files_for_targets), visible=len(files_for_targets) > 1)
        for target, files in files_for_targets:
            if not target.is_available():
                failed.extend(f"{file.path} ({target.name})" for file in files)
                task_progress.update(targets_task, advance=1)
                continue
            current = 0
            files_size = sum(file.size for file in files)
            files_task = target_progress.add_task(
                f"{target.name}:",
                total=files_size,
                suffix="",
                current=current,
                count=len(files),
                count_len=len(str(len(files))),
            )
            batch = CopyBatch(target, failed, check_source)

            def progress(chunk: int, task=files_task):
                target_progress.update(task, advance=chunk)

            try:
                for index, file in enumerate(files):
                    if not target.is_available():
                        # an empty mount point may be left, never write to the disk below it
                        log.error(f"target {target.name} at {target.root} went offline, skipping its remaining files")
                        failed.extend(f"{remaining.path} ({target.name})" for remaining in files[index:])
                        break
                    target_progress.update(files_task, suffix=file.path, current=current)
                    current += 1
                    log.debug(f"backing up {file.path} to {target.name}")
                    original = source_tree.get_file(file.path)
                    if not original:
                        log.warning(f"source file not found in tree: {file.path}")
                        continue
                    src = source_tree.absolute(file.path)
                    # create required directories
                    try:
                        create_path_for_file(target, file.path, source_tree, dry_run=dry_run)
                    except FileExistsError as error:
                        # e.g. directories which only differ in upper and lower case, if the target ignores that
                        log.error(f"cannot create the directory of {file.path} in {target.name}: {error}")
                        failed.append(f"{file.path} ({target.name})")
                        continue
                    if not dry_run:
                        make_parent_writable(target, file.path)
                        batch.add(src, file, original, progress)
                    else:
                        progress(file.size)
                batch.commit()
            except KeyboardInterrupt:
                log.error("copy interrupted, completing the files which are already copied")
                sys.exit(130)
            finally:
                batch.commit()  # completes the batch if it was interrupted above
            target_progress.update(files_task, suffix="done", current=current)
            task_progress.update(targets_task, advance=1)
    return failed
