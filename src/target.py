import os
import logging
import json
from typing import List, Optional

from bundle import BackupBundles
from tree import Tree, TreeNode, FileNode, BackupState

state_file = '.alviss-state-target.json'


class BackupTarget:
    def __init__(self, name: str, root: str, size: int, nodes: List[FileNode]):
        self.name = name
        self.root = root
        self.size = size
        self.nodes = nodes
        self.used_size: int = sum(node.size for node in nodes)

    def refresh(self):
        if not self.is_available():
            logging.warning(f'target is offline: {self.name} at {self.root}')
            return
        self.nodes = []
        self.used_size = 0
        for entry in Tree.from_target_dir(self.root).all_files():
            self.add_node(entry)

    def is_available(self) -> bool:
        return os.path.exists(os.path.join(self.root, state_file))

    def add_node(self, node: FileNode):
        self.nodes.append(node)
        self.used_size += node.size

    def remove_node(self, node: FileNode):
        self.nodes.remove(node)
        self.used_size -= node.size

    def get_backed_up(self) -> List[FileNode]:
        return list(filter(lambda node: node.state == BackupState.BACKED_UP, self.nodes))

    def get_obsolete(self) -> List[FileNode]:
        return list(filter(lambda node: node.state == BackupState.OBSOLETE, self.nodes))

    def get_ignored(self) -> List[FileNode]:
        return list(filter(lambda node: node.state == BackupState.IGNORE, self.nodes))

    # encoded state needs to be passed as parameter, otherwise we face circular dependencies
    def save_state(self, state_encoded: str):
        if not self.is_available():
            return
        with open(os.path.join(self.root, state_file), 'w') as f:
            f.write(state_encoded)
            f.close()

    @staticmethod
    def from_json(json_dct):
        nodes = list(map(FileNode.from_json, json_dct['nodes']))
        return BackupTarget(json_dct['name'], json_dct['root'], json_dct['size'], nodes)
