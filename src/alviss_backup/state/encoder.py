import json
import logging
import os
from json import JSONEncoder
from pathlib import Path
from typing import Optional

from alviss_backup.constants import target_state_file
from .state import State
from .target import BackupTarget
from .tree import Tree, TreeNode

log = logging.getLogger("rich")


def init_state(state_file: Path, root: Optional[Path] = None) -> State:
    if not state_file:
        raise Exception("No state file specified")
    state = State.init(state_file, root)
    return state


def to_json(obj) -> str:
    return json.dumps(obj, indent=4, cls=StateEncoder)


def save_state(state: State, state_file_path: Path):
    state_encoded = json.dumps(state, indent=None, cls=StateEncoder)
    state_file = f'{state_file_path.absolute()}'
    log.info(f'saving state file {state_file}')
    with open(state_file, 'w') as f:
        f.write(state_encoded)
        f.close()
    for target in state.targets:
        if not target.is_available():
            continue
        state_file = os.path.join(target.root, target_state_file)
        log.info(f'saving target state file {state_file}')
        with open(state_file, 'w') as f:
            f.write(state_encoded)
            f.close()


class StateEncoder(JSONEncoder):
    def default(self, obj):
        if isinstance(obj, State):
            return {'@type': obj.__class__.__name__, **obj.__dict__}
        if isinstance(obj, TreeNode) or isinstance(obj, BackupTarget) or isinstance(obj, Tree):
            return obj.__dict__
        return json.JSONEncoder.default(self, obj)
