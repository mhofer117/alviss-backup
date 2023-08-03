import os
import json
import directory_tree
from directory_tree import BackupState, Tree
from enum import Enum
from json import JSONEncoder
from typing import List


class BackupNode:
    def __init__(self, path: str, mtime: float, size: int, state: BackupState = BackupState.PLANNED):
        self.path = path
        self.mtime = mtime
        self.size = size
        self.state = state

    @staticmethod
    def from_json(json_dct):
        return BackupNode(json_dct['path'], json_dct['mtime'], json_dct['size'], BackupState(json_dct['state']))


class BackupTarget:
    def __init__(self, name: str, root: str, size: int, nodes: List[BackupNode]):
        self.name = name
        self.root = root
        self.size = size
        self.nodes = nodes

    def is_available(self):
        return os.path.exists(os.path.join(self.root, ".incremental-spanning-backup-target"))

    @staticmethod
    def from_json(json_dct):
        nodes = list(map(BackupNode.from_json, json_dct['nodes']))
        return BackupTarget(json_dct['name'], json_dct['root'], json_dct['size'], nodes)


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
        if isinstance(object, directory_tree.TreeNode) or isinstance(object, BackupTarget) or isinstance(object, BackupNode):
            return object.__dict__
        return json.JSONEncoder.default(self, object)
