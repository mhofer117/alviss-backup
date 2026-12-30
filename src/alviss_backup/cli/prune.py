from datetime import datetime, timedelta
from typing import Annotated

import typer

import alviss_backup.backup
from alviss_backup.logging import log
from alviss_backup.state import init_state, save_state

from ._app import app, common_arg_state_file
from ._locks import Locks


@app.command()
def prune(
    ctx: typer.Context,
    state_file: common_arg_state_file,
    keep_days: Annotated[
        int | None,
        typer.Option(
            "--keep-days",
            min=0,
            max=36500,
            show_default=False,
            help="Delete old files which were removed from the source at least this number of days ago.",
        ),
    ] = None,
    before: Annotated[
        datetime | None,
        typer.Option(
            "--before",
            show_default=False,
            help="Delete old files which were removed from the source at or before this local time. "
            "A date is the start of that day.",
        ),
    ] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
):
    """
    Deletes old files from all targets which are online. Either --keep-days or --before is required.

    These are archived files, and obsolete ones which the next backup would archive or delete. Ignored files are kept.

    Restoring with --at-date is not affected if its time is the same as the one of --before or later.
    """
    if keep_days is not None and before is not None:
        raise typer.BadParameter("cannot be combined with --keep-days", param_hint="--before")
    if keep_days is not None:
        before = datetime.now() - timedelta(days=keep_days)
    if before is None:
        raise typer.BadParameter("either --keep-days or --before is required")
    locks = ctx.with_resource(Locks())
    if not dry_run:
        locks.add_state_file(state_file)
    state = init_state(state_file)
    if not state.targets:
        log.error("no targets configured")
        raise typer.Exit(1)
    if not dry_run:
        locks.add_targets(state.targets)
    log.info(f"deleting old files which were removed until {before:%Y-%m-%d %H:%M:%S}")
    try:
        failed = alviss_backup.backup.prune_old_files(state, before, dry_run)
    finally:
        if not dry_run:
            save_state(state, state_file)  # also if interrupted, deleted files must not stay in it
    if failed:
        log.error(f"{len(failed)} files could not be deleted:\n" + "\n".join(failed))
        raise typer.Exit(1)
