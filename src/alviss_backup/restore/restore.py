import logging
import os
import sys
from contextlib import suppress
from dataclasses import dataclass, field

from rich.live import Live

import alviss_backup.logging
from alviss_backup.logging import create_copy_progress
from alviss_backup.state import BackupTarget, FileNode, Tree

from .content import Content
from .directories import Directories
from .plan import RestoreFile, RestorePlan, Version
from .restore_batch import RestoreBatch

log = logging.getLogger("rich")


@dataclass
class RestoreResult:
    restored: list[RestoreFile] = field(default_factory=list)
    outdated: list[str] = field(default_factory=list)  # restored now or before, but the last known version is not backed up
    unchanged: int = 0  # already there
    conflicts: list[str] = field(default_factory=list)  # something else is already there
    offline: dict[str, list[RestoreFile]] = field(default_factory=dict)  # by the names of the targets with a copy
    not_backed_up: list[str] = field(default_factory=list)  # missing, and there is no copy of any version
    failed: list[str] = field(default_factory=list)

    def is_complete(self) -> bool:
        return not (self.outdated or self.conflicts or self.offline or self.not_backed_up or self.failed)


@dataclass
class _TargetFiles:
    target: BackupTarget
    files: list[tuple[RestoreFile, Version]] = field(default_factory=list)


def restore(
    plan: RestorePlan,
    targets: list[BackupTarget],
    source_tree: Tree,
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
        _copy(files_by_target, source_tree, destination, overwrite, result)
    result.not_backed_up = [path for path in plan.not_backed_up if not os.path.lexists(destination.absolute(path))]
    result.outdated.extend(file.path for file in result.restored if file.newer)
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
                if file.newer and not _is_newer(dst, file.newer):
                    result.outdated.append(file.path)
                continue
            # an old version must never replace what may be the only copy of a newer one
            if not overwrite or file.newer:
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
    originals = [Content.of_node(file.metadata)]
    if file.newer:
        originals.append(Content.of_node(file.newer))
    if copy:
        # may differ from the state if the file was changed while it was backed up
        with suppress(OSError):
            on_target = Content.on_disk(copy.target.absolute(copy.node.path))
            if on_target:
                originals.append(on_target)
    return any(existing.is_copy_of(original) for original in originals)


def _is_newer(dst: str, newer: FileNode) -> bool:
    existing = Content.on_disk(dst)
    return existing is not None and existing.is_copy_of(Content.of_node(newer))


def _copy(files_by_target: list[_TargetFiles], source_tree: Tree, destination: Tree, overwrite: bool, result: RestoreResult):
    directories = Directories(destination, source_tree)
    batch = RestoreBatch(destination, directories, overwrite, result.restored, result.failed)
    copy_progress = create_copy_progress()
    with Live(copy_progress, console=alviss_backup.logging.stdout):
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
