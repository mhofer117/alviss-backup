import typer

from alviss_backup.state import BackupState, init_state, save_state

from ._app import app, common_arg_excludes, common_arg_state_file
from ._locks import Locks


@app.command()
def refresh(
    ctx: typer.Context,
    state_file: common_arg_state_file,
    excludes: common_arg_excludes = None,
):
    locks = ctx.with_resource(Locks())
    locks.add_state_file(state_file)
    state = init_state(state_file)
    locks.add_source(state.tree.root)
    locks.add_targets(state.targets)
    state.refresh(excludes)
    state.update_last_complete_backup(all(file.state != BackupState.NOT_BACKED_UP for file in state.tree.all_files()))
    save_state(state, state_file)
    state.status()
