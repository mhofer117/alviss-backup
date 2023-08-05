import os
import logging
import json
from typing import List, Optional

from bundle import BackupBundles
from tree import Tree, TreeNode, FileNode, BackupState, DirNode

state_file = '.alviss-state-target.json'


class BackupTarget:
    def __init__(self, name: str, root: str, size: int, nodes: List[TreeNode]):
        self.name = name
        self.root = root
        self.size = size
        self._nodes: dict = {}
        self._add_all(nodes)
        self.used_size: int = sum(node.size for node in nodes)

    def _add(self, node: TreeNode):
        self._nodes[node.path] = node

    def _add_all(self, nodes: List[TreeNode]):
        for node in nodes:
            self._nodes[node.path] = node

    def _remove(self, node: TreeNode):
        del self._nodes[node.path]

    def is_available(self) -> bool:
        return os.path.exists(os.path.join(self.root, state_file))

    def refresh(self):
        if not self.is_available():
            logging.warning(f'target is offline: {self.name} at {self.root}')
            return
        tree = Tree.from_target_dir(self.root)
        self._nodes: dict = {}
        self._add_all(tree.all())
        self.used_size = tree.get("").size

    def get(self, path: str) -> Optional[TreeNode]:
        if path in self._nodes.keys():
            return self._nodes[path]
        else:
            return None

    def add_node(self, node: TreeNode):
        if isinstance(node, FileNode):
            parent = self.get(os.path.dirname(node.path))
            if not parent:
                raise Exception(f"File added to target without parent directory: {node.path}")
            parent.size += node.size
            self.used_size += node.size
        self._add(node)

    def remove_node(self, node: FileNode):
        if isinstance(node, FileNode):
            parent = self.get(os.path.dirname(node.path))
            if not parent:
                raise Exception(f"File removed from target but parent directory is missing: {node.path}")
            parent.size += node.size
            self.used_size += node.size
        self._remove(node)

    def all(self) -> List[TreeNode]:
        nodes: List[TreeNode] = []
        for node in self._nodes.values():
            if isinstance(node, TreeNode):
                nodes.append(node)
            else:
                logging.error(f"Invalid node in target: {node}")
        return nodes

    def all_files(self) -> List[FileNode]:
        nodes: List[FileNode] = []
        for node in self.all():
            if isinstance(node, FileNode):
                nodes.append(node)
        return nodes

    def get_backed_up(self) -> List[FileNode]:
        return list(filter(lambda node: node.state == BackupState.BACKED_UP, self.all_files()))

    def get_obsolete(self) -> List[FileNode]:
        return list(filter(lambda node: node.state == BackupState.OBSOLETE, self.all_files()))

    def get_ignored(self) -> List[FileNode]:
        return list(filter(lambda node: node.state == BackupState.IGNORE, self.all_files()))

    # encoded state needs to be passed as parameter, otherwise we face circular dependencies
    def save_state(self, state_encoded: str):
        if not self.is_available():
            return
        with open(os.path.join(self.root, state_file), 'w') as f:
            f.write(state_encoded)
            f.close()

    @staticmethod
    def from_json(json_dct):
        nodes: List[TreeNode] = []
        for node in json_dct['_nodes'].values():
            nodes.append(TreeNode.from_json(node))
        return BackupTarget(json_dct['name'], json_dct['root'], json_dct['size'], nodes)
