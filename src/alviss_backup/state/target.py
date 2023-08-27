import logging
import os
from typing import List

from alviss_backup.constants import target_state_file
from .tree import Tree, TreeNode, FileNode, BackupState, DirNode

log = logging.getLogger("rich")


class BackupTarget(Tree):
    def __init__(self, name: str, root: str, size: int, nodes: List[TreeNode]):
        super().__init__(root, nodes)
        self.name: str = name
        self.size: int = size
        self.used_size: int = 0
        if nodes:
            self.used_size = self.get_dir("").size

    def _remove(self, node: TreeNode):
        del self._nodes[node.path]

    def is_available(self) -> bool:
        return os.path.exists(os.path.join(self.root, target_state_file))

    def touch_state_file(self):
        with open(os.path.join(self.root, target_state_file), 'w') as f:
            pass

    def refresh(self):
        if not self.is_available():
            log.info(f'target is offline: {self.name} at {self.root}')
            return
        super().refresh()
        self.used_size = self.get_dir("").size

    def add_node(self, node: TreeNode):
        parent = self.get_dir(os.path.dirname(node.path))
        if not parent:
            raise Exception(f"File added to target without parent directory: {node.path}")
        parent.size += node.size
        parent.children.append(os.path.basename(node.path))
        parent.mtime = 0  # reset mtime so it will be re-set after copy operations finished
        while parent and parent.path != "":
            parent = self.get_dir(os.path.dirname(parent.path))
            parent.size += node.size
        self.used_size += node.size
        self._add(node)

    def remove_node(self, node: TreeNode):
        parent = self.get_dir(os.path.dirname(node.path))
        if not parent:
            raise Exception(f"File removed from target but parent directory is missing: {node.path}")
        parent.size -= node.size
        parent.children.remove(os.path.basename(node.path))
        parent.mtime = 0  # reset mtime so it will be re-set after copy operations finished
        while parent and parent.path != "":
            parent = self.get_dir(os.path.dirname(parent.path))
            parent.size -= node.size
        self.used_size -= node.size
        self._remove(node)

    def move_file(self, file: FileNode, new_path: str):
        # create missing DirNote for all directories to new_path
        parent_path = new_path
        parents: List[str] = []
        while parent_path != "":
            parent_path = os.path.dirname(parent_path)
            parents.append(parent_path)
        parents.pop()  # pop root path
        depth = -1
        while parents:
            path = parents.pop()
            depth += 1
            if not self.get_dir(path):
                self.add_node(
                    DirNode(path, depth, 0, 0, 0, None, None, [])
                )
        self.remove_node(file)
        file.path = new_path
        file.depth = depth + 1
        self.add_node(file)

    def get_backed_up(self) -> List[FileNode]:
        return list(filter(lambda node: node.state == BackupState.BACKED_UP, self.all_files()))

    def get_archived(self) -> List[FileNode]:
        return list(filter(lambda node: node.state == BackupState.ARCHIVED, self.all_files()))

    def get_obsolete(self) -> List[FileNode]:
        return list(filter(lambda node: node.state == BackupState.OBSOLETE, self.all_files()))

    def get_ignored(self) -> List[FileNode]:
        return list(filter(lambda node: node.state == BackupState.IGNORE, self.all_files()))

    # encoded state needs to be passed as parameter, otherwise we face circular dependencies
    def save_state(self, state_encoded: str):
        if not self.is_available():
            return
        with open(os.path.join(self.root, target_state_file), 'w') as f:
            f.write(state_encoded)
            f.close()

    @staticmethod
    def from_json(json_dct):
        nodes: List[TreeNode] = []
        for node in json_dct['_nodes'].values():
            nodes.append(TreeNode.from_json(node))
        return BackupTarget(json_dct['name'], json_dct['root'], json_dct['size'], nodes)
