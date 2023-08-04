import json
from json import JSONEncoder
from typing import List

from target import BackupTarget, BackupNode
from tree import Tree, TreeNode
from util import format_size


class State:
    def __init__(self, tree: Tree, targets: List[BackupTarget]):
        self.tree = tree
        self.targets = targets
        self.version: int = 1

    def json(self) -> str:
        return json.dumps(self, indent=4, cls=StateEncoder)

    def show(self):
        print(self.json())

    def status(self):
        print("Total source size: {}".format(format_size(self.size())))
        total_target_size = sum(t.size for t in self.targets)
        print("Total target size: {}".format(format_size(total_target_size)))
        for target in self.targets:
            print(
                "{}, size: {}, available {}"
                .format(target.name, format_size(target.size), format_size(target.size - target.used_size))
            )
            backed_up = target.get_backed_up()
            backed_up_size = sum(c.size for c in backed_up)
            print(" -> {:n} backed up, size: {}".format(len(backed_up), format_size(backed_up_size)))
            planned = target.get_planned()
            planned_size = sum(c.size for c in planned)
            print(" -> {:n} planned, size: {}".format(len(planned), format_size(planned_size)))
            obsolete = target.get_obsolete()
            obsolete_size = sum(c.size for c in obsolete)
            print(" -> {:n} obsolete, size: {}".format(len(obsolete), format_size(obsolete_size)))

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
        if (
            isinstance(object, TreeNode) or isinstance(object, BackupTarget) or isinstance(object, BackupNode)
            or isinstance(object, Tree)
        ):
            return object.__dict__
        return json.JSONEncoder.default(self, object)
