import json
from json import JSONEncoder

from .state import State
from .target import BackupTarget
from .tree import Tree, TreeNode


def to_json(obj) -> str:
    return json.dumps(obj, indent=4, cls=StateEncoder)


def save_state(state: State):
    state_encoded = json.dumps(state, indent=None, cls=StateEncoder)
    state.save_state(state_encoded)
    for target in state.targets:
        target.save_state(state_encoded)


class StateEncoder(JSONEncoder):
    def default(self, obj):
        if isinstance(obj, State):
            return {'@type': obj.__class__.__name__, **obj.__dict__}
        if isinstance(obj, TreeNode) or isinstance(obj, BackupTarget) or isinstance(obj, Tree):
            return obj.__dict__
        return json.JSONEncoder.default(self, obj)
