import json
import logging
import os
import tempfile
from json import JSONEncoder
from pathlib import Path
from typing import Optional

from alviss_backup.constants import target_state_file
from alviss_backup.util import flush_drive_cache, short_path
from .state import State
from .tree import Tree, TreeNode

log = logging.getLogger("rich")


def init_state(state_file: Path, root: Optional[Path] = None, create: bool = False) -> State:
    if not state_file:
        raise ValueError("No state file specified")
    state = State.init(state_file, root, create)
    return state


def to_json(obj) -> str:
    return json.dumps(obj, indent=4, cls=StateEncoder)


def save_state(state: State, state_file_path: Path):
    state_encoded = json.dumps(state, indent=None, cls=StateEncoder)
    state_file = f'{state_file_path.absolute()}'
    log.info(f'saving state file {state_file}')
    _atomic_write(state_file, state_encoded)
    for target in state.targets:
        if not target.is_available():
            continue
        state_file = os.path.join(target.root, target_state_file)
        log.info(f'saving target state file {state_file}')
        _atomic_write(state_file, state_encoded)


def _atomic_write(path: str, content: str):
    directory = os.path.dirname(path) or '.'
    fd, temporary_path = tempfile.mkstemp(prefix='.alviss-', dir=directory, text=True)
    try:
        with os.fdopen(fd, 'w') as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        flush_drive_cache(temporary_path)
        os.replace(temporary_path, path)
    except BaseException:
        try:
            os.unlink(temporary_path)
        except FileNotFoundError:
            pass
        raise


class StateEncoder(JSONEncoder):
    transient = ('dirs_pending_mtime', 'dirs_pending_mode', 'skipped')

    def default(self, o):
        if isinstance(o, State):
            return {'@type': o.__class__.__name__, **o.__dict__}
        if isinstance(o, Tree):
            data = {k: v for k, v in o.__dict__.items() if k not in self.transient}
            return {**data, 'root': short_path(o.root)}
        if isinstance(o, TreeNode):
            return o.__dict__
        return json.JSONEncoder.default(self, o)
