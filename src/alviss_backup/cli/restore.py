import os
from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer

import alviss_backup.restore
from alviss_backup.logging import log
from alviss_backup.state import State, Tree, init_state
from alviss_backup.util import format_size, paths_overlap

from ._app import app
from ._locks import Locks


@app.command()
def restore(
    ctx: typer.Context,
    # not required to be writable, it may be the one on a target which is mounted read-only
    state_file: Annotated[
        Path, typer.Argument(exists=False, file_okay=True, dir_okay=False, readable=True, resolve_path=True)
    ],
    root: Annotated[
        Path | None,
        typer.Option(
            exists=True,
            file_okay=False,
            dir_okay=True,
            writable=True,
            readable=True,
            resolve_path=True,
            show_default=False,
            help="Directory to restore to. [default: the source directory]",
        ),
    ] = None,
    paths: Annotated[
        list[str] | None,
        typer.Option(
            "--path",
            show_default=False,
            help="Only restore this file or directory, relative to the source. "
            "Each part may use the wildcards *, ? and [...]. Can be used multiple times.",
        ),
    ] = None,
    files_from: Annotated[
        Path | None,
        typer.Option(
            "--files-from",
            exists=True,
            file_okay=True,
            dir_okay=False,
            readable=True,
            show_default=False,
            help="Only restore the files listed in this UTF-8 text file, one per line and relative to the source. "
            "Without wildcards, directories in the list are ignored.",
        ),
    ] = None,
    at_date: Annotated[
        datetime | None,
        typer.Option(
            "--at-date",
            show_default=False,
            help="Restore the files as they were at this local time, including deleted ones. A date is the start of that "
            "day. Requires old versions to be archived. [default: the latest backup]",
        ),
    ] = None,
    overwrite: Annotated[
        bool,
        typer.Option(
            "--overwrite",
            help="Replace existing files which differ from the backup, even if they are newer.",
        ),
    ] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
):
    """
    Copies files back from all targets which are online. Run it again with other targets to continue.

    Neither the targets nor the state file are changed.
    """
    selection = alviss_backup.restore.RestoreSelection(paths, _read_list(files_from) if files_from else None)
    state = init_state(state_file)
    if not state.targets:
        log.error("no targets configured")
        raise typer.Exit(1)
    destination = _open_destination(state, root)
    if not dry_run:
        # keeps a backup from changing them in the meantime. The state file is not locked, this would leave a file on
        # the target if its own copy of the state is used
        ctx.with_resource(Locks()).add_targets(state.targets)
    plan = alviss_backup.restore.create_plan(state, selection, at_date)
    log.info(f"restoring to {destination.root}, as of {at_date or state.timestamp}")
    result = alviss_backup.restore.restore(plan, state.targets, destination, overwrite=overwrite, dry_run=dry_run)
    _report(plan, result, at_date, dry_run, state.is_complete)
    if not at_date and not state.is_complete:
        _warn_incomplete(state)
    if not result.is_complete() or plan.unmatched:
        # not everything could be restored
        raise typer.Exit(1)


def _read_list(path: Path) -> list[str]:
    # names which are not valid in UTF-8 are represented like in the state, windows may add a byte order mark
    with open(path, encoding="utf-8-sig", errors="surrogateescape") as f:
        return [line for line in (line.rstrip("\n") for line in f) if line]


def _open_destination(state: State, root: Path | None) -> Tree:
    """Exits if it is not safe to write to the destination."""
    destination = Tree(str(root) if root else state.tree.root, [])
    if not os.path.isdir(destination.root):
        log.error(f'{destination.root} does not exist, create or mount it or choose another directory with "--root"')
        raise typer.Exit(1)
    if not root and not state.check_available(False):
        log.error('To restore to an empty directory, pass it with "--root"')
        raise typer.Exit(1)
    for target in state.targets:
        if paths_overlap(destination.root, target.root):
            log.error(f"target {target.name} at {target.root} overlaps with {destination.root}")
            raise typer.Exit(1)
    destination.device = os.stat(destination.absolute("")).st_dev
    return destination


def _warn_incomplete(state: State):
    message = (
        "The latest backup is incomplete. Files may be missing, or skipped although they were not deleted, "
        "if their latest version was not backed up."
    )
    if state.last_complete_backup:
        # --at-date expects local time without fractions
        at_date = datetime.fromisoformat(state.last_complete_backup).astimezone().strftime("%Y-%m-%dT%H:%M:%S")
        message += (
            f' To add their old versions, run the same command again with "--at-date {at_date}", but without "--overwrite"'
        )
    else:
        message += ' There is no record of a complete backup, use "--at-date" with an earlier time to add old versions'
    log.warning(message)


def _report(
    plan: alviss_backup.restore.RestorePlan,
    result: alviss_backup.restore.RestoreResult,
    at_date: datetime | None,
    dry_run: bool,
    is_complete: bool,
):
    size = sum(file.metadata.size for file in result.restored)
    log.info(f"{len(result.restored)} files {'would be ' if dry_run else ''}restored, size: {format_size(size)}")
    if result.unchanged:
        log.info(f"{result.unchanged} files already existed")
    if plan.skipped:
        if at_date:
            reason = "did not exist at that time, or their version is not archived"
        elif is_complete:
            reason = 'were deleted from the source, use "--at-date" to restore them'
        else:
            reason = 'were deleted from the source or changed without a new backup, use "--at-date" to restore them'
        log.info(f"{len(plan.skipped)} files skipped, they {reason}")
        for path in plan.skipped:
            log.debug(f"skipped {path}")
    if result.conflicts:
        log.error(
            f"{len(result.conflicts)} files not restored, because they exist with different content. "
            f'Use "--overwrite" to replace them:\n' + "\n".join(result.conflicts)
        )
    if result.failed:
        log.error(f"{len(result.failed)} files could not be restored:\n" + "\n".join(result.failed))
    if plan.unmatched:
        log.error("there is nothing to restore for:\n" + "\n".join(plan.unmatched))
    for names, files in result.offline.items():
        log.error(
            f"{len(files)} files ({format_size(sum(file.metadata.size for file in files))}) are on {names}, "
            f"which is offline. Mount it and run the command again"
        )
