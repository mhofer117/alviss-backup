import json
import directory_tree
from enum import Enum
from json import JSONEncoder
from typing import List


class State:
    def __init__(self, tree: List[directory_tree.TreeNode]):
        self.tree = tree

    def json(self):
        return json.dumps(self, indent=4, cls=StateEncoder)

    def show(self):
        print(self.json())

    @staticmethod
    def from_json(json_dct):
        if '@type' in json_dct and json_dct['@type'] == 'State':
            tree = list(map(directory_tree.TreeNode.from_json, json_dct['tree']))
            return State(tree)
        return json_dct


class StateEncoder(JSONEncoder):
    def default(self, object):
        if isinstance(object, Enum):
            return object.name
        if isinstance(object, State):
            return {'@type': object.__class__.__name__, **object.__dict__}
        if isinstance(object, directory_tree.TreeNode):
            return object.__dict__
        return json.JSONEncoder.default(self, object)


state = State(directory_tree.walk('.'))

test = json.loads(state.json(), object_hook=State.from_json)
test.show()
