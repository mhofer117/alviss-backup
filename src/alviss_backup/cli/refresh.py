import typer

import alviss_backup.backup
from alviss_backup.logging import log
from alviss_backup.state import BackupState, init_state, save_state

from ._app import app, common_arg_excludes, common_arg_force, common_arg_state_file
from ._locks import Locks


@app.command()
def refresh(
    ctx: typer.Context,
    state_file: common_arg_state_file,
    excludes: common_arg_excludes = None,
    force: common_arg_force = False,
):
    locks = ctx.with_resource(Locks())
    locks.add_state_file(state_file)
    state = init_state(state_file)
    locks.add_source(state.tree.root)
    locks.add_targets(state.targets)
    # targets which were never scanned only hold foreign files, do not count those as removals
    scanned_targets = [target for target in state.targets if target.all_files()]
    state.refresh(excludes)
    # "prune" relies on the files which are marked as removed here
    if not force and not alviss_backup.backup.check_removals(scanned_targets, state.tree):
        log.error('the state was not changed. Check whether the source is mounted, proceed with "--force"')
        raise typer.Exit(1)
    state.update_last_complete_backup(all(file.state != BackupState.NOT_BACKED_UP for file in state.tree.all_files()))
    save_state(state, state_file)
    state.status()
