import json
import os
from json import JSONEncoder
from typing import List

from tree import BackupState, Tree, TreeNode
from target import BackupTarget


class State:
    def __init__(self, tree: Tree, targets: List[BackupTarget]):
        self.tree = tree
        self.targets = targets

    def json(self):
        return json.dumps(self, indent=4, cls=StateEncoder)

    def show(self):
        print(self.json())

    def size(self):
        size = 0
        # for node in self.tree.all_files():
        for node in self.tree.at_depth(0):
            size += node.size
        return size

    @staticmethod
    def from_json(json_dct: dict):
        if '@type' in json_dct and json_dct['@type'] == 'State':
            tree = Tree.from_json(json_dct['tree'])
            targets = list(map(BackupTarget.from_json, json_dct['targets']))
            return State(tree, targets)
        return json_dct


class StateEncoder(JSONEncoder):
    def default(self, object):
        if isinstance(object, State):
            return {'@type': object.__class__.__name__, **object.__dict__}
        if isinstance(object, TreeNode) or isinstance(object, BackupTarget) or isinstance(object, BackupNode):
            return object.__dict__
        return json.JSONEncoder.default(self, object)
