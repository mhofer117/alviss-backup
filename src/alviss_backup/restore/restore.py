import logging
import os
import sys
from contextlib import suppress
from dataclasses import dataclass, field

from rich.live import Live

from alviss_backup.logging import create_copy_progress, stdout
from alviss_backup.state import BackupTarget, Tree

from .content import Content
from .directories import Directories
from .plan import RestoreFile, RestorePlan, Version
from .restore_batch import RestoreBatch

log = logging.getLogger("rich")


@dataclass
class RestoreResult:
    restored: list[RestoreFile] = field(default_factory=list)
    unchanged: int = 0  # already there
    conflicts: list[str] = field(default_factory=list)  # something else is already there
    offline: dict[str, list[RestoreFile]] = field(default_factory=dict)  # by the names of the targets with a copy
    failed: list[str] = field(default_factory=list)

    def is_complete(self) -> bool:
        return not (self.conflicts or self.offline or self.failed)


@dataclass
class _TargetFiles:
    target: BackupTarget
    files: list[tuple[RestoreFile, Version]] = field(default_factory=list)


def restore(
    plan: RestorePlan,
    targets: list[BackupTarget],
    destination: Tree,
    *,
    overwrite: bool = False,
    dry_run: bool = False,
) -> RestoreResult:
    """Never modifies targets. destination.device has to be set, see Tree.is_still_available."""
    result = RestoreResult()
    files_by_target = _assign_targets(plan, targets, destination, overwrite, result)
    if dry_run:
        for target_files in files_by_target:
            for file, _ in target_files.files:
                log.debug(f"restoring {file.path} from {target_files.target.name}")
                result.restored.append(file)
    else:
        _copy(files_by_target, destination, overwrite, result)
    return result


def _assign_targets(
    plan: RestorePlan, targets: list[BackupTarget], destination: Tree, overwrite: bool, result: RestoreResult
) -> list[_TargetFiles]:
    """The files which have to be copied. All others are added to the result."""
    # identified by object, names are unique but the identity check of a target reads from its disk
    online = {id(target): _TargetFiles(target) for target in targets if target.is_available()}
    for file in plan.files:
        copy = next((copy for copy in file.copies if id(copy.target) in online), None)
        dst = destination.absolute(file.path)
        if os.path.lexists(dst):
            if _is_restored(dst, file, copy):
                result.unchanged += 1
                continue
            if not overwrite:
                result.conflicts.append(file.path)
                continue
        if copy:
            online[id(copy.target)].files.append((file, copy))
        else:
            names = " or ".join(sorted({copy.target.name for copy in file.copies}))
            result.offline.setdefault(names, []).append(file)
    return [target_files for target_files in online.values() if target_files.files]


def _is_restored(dst: str, file: RestoreFile, copy: Version | None) -> bool:
    try:
        existing = Content.on_disk(dst)
    except OSError:
        return False
    if not existing:
        return False
    backups = [Content.of_node(file.metadata)]
    if copy:  # None if its target is offline
        # may differ from the state if the file was changed while it was backed up
        with suppress(OSError):
            on_target = Content.on_disk(copy.target.absolute(copy.node.path))
            if on_target:
                backups.append(on_target)
    # the existing file may also be the original of the backup, with a more exact time than the target can store
    return any(existing.is_copy_of(backup) or backup.is_copy_of(existing) for backup in backups)


def _copy(files_by_target: list[_TargetFiles], destination: Tree, overwrite: bool, result: RestoreResult):
    directories = Directories(destination)
    batch = RestoreBatch(destination, directories, overwrite, result.restored, result.failed)
    copy_progress = create_copy_progress()
    with Live(copy_progress, console=stdout):
        try:
            for target_files in files_by_target:
                target, files = target_files.target, target_files.files
                files_task = copy_progress.add_task(
                    f"{target.name}:",
                    total=sum(file.metadata.size for file, _ in files),
                    suffix="",
                    current=0,
                    count=len(files),
                    count_len=len(str(len(files))),
                )

                def progress(chunk: int, task=files_task):
                    copy_progress.update(task, advance=chunk)

                for index, (file, version) in enumerate(files):
                    if not destination.is_still_available():
                        # an empty mount point may be left, never write to the disk below it
                        log.error(f"destination went offline: {destination.root}")
                        sys.exit(1)
                    if not target.is_available():
                        log.error(f"target {target.name} at {target.root} went offline, skipping its remaining files")
                        result.offline.setdefault(target.name, []).extend(remaining for remaining, _ in files[index:])
                        break
                    copy_progress.update(files_task, suffix=file.path, current=index)
                    log.debug(f"restoring {file.path} from {target.name}")
                    batch.add(file, version, progress)
                else:
                    copy_progress.update(files_task, suffix="done", current=len(files))
                batch.commit()
        except KeyboardInterrupt:
            log.error("restore interrupted, completing the files which are already copied")
            sys.exit(130)
        finally:
            try:
                batch.commit()  # completes the batch if it was interrupted above
            finally:
                if destination.is_still_available():
                    directories.finish()
