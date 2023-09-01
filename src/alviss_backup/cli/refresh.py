from alviss_backup.state import save_state, init_state
from ._app import app, common_arg_state_file, common_arg_excludes


@app.command()
def refresh(
    state_file: common_arg_state_file,
    excludes: common_arg_excludes = None,
):
    state = init_state(state_file)
    state.refresh(excludes)
    save_state(state, state_file)
    state.status()
