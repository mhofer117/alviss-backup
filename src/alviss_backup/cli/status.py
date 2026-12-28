import logging

from alviss_backup.logging import log
from alviss_backup.state import BackupState, init_state
from alviss_backup.util import format_size

from ._app import app, common_arg_state_file


@app.command()
def status(
    state_file: common_arg_state_file,
):
    state = init_state(state_file)
    old_loglevel = log.level
    log.setLevel(logging.INFO)
    state.status()
    log.setLevel(old_loglevel)
    for file in state.tree.all_files():
        if file.state != BackupState.IGNORE and file.state != BackupState.BACKED_UP:
            log.debug(f"{file.state}: {file.path} ({format_size(file.size)})")
