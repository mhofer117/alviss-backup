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
        self.dirs_pending_mtime: List[str] = []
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
        log.info(f'loading file tree from target {self.name} at {self.root}')
        new_nodes: List[TreeNode] = Tree._build(self.root)
        for old_node in self.all():
            if not any(new_node.path == old_node.path for new_node in new_nodes):
                self._remove(old_node)
        for new_node in new_nodes:
            existing = self.get(new_node.path)
            if isinstance(existing, FileNode) and isinstance(new_node, FileNode):
                # preserve state and removed_at for existing file nodes
                # do not check equality here, it is checked separately in state.update_states
                new_node.state = existing.state
                new_node.removed_at = existing.removed_at
            if existing:
                self._remove(existing)
            self._add(new_node)
        self.used_size = self.get_dir("").size

    def add_node(self, node: TreeNode):
        parent = self.parent(node)
        if not parent:
            raise Exception(f"File in target without parent directory: {node.path}")
        parent.size += node.size
        parent.children.append(os.path.basename(node.path))
        if parent.path not in self.dirs_pending_mtime:
            # mark directory so mtime will be re-set after copy operations finished
            self.dirs_pending_mtime.append(parent.path)
        while parent and parent.path != "":
            parent = self.get_dir(os.path.dirname(parent.path))
            parent.size += node.size
        self.used_size += node.size
        self._add(node)

    def remove_node(self, node: TreeNode):
        parent = self.parent(node)
        if not parent:
            raise Exception(f"File in target without parent directory: {node.path}")
        parent.size -= node.size
        parent.children.remove(os.path.basename(node.path))
        if parent.path not in self.dirs_pending_mtime:
            # mark directory so mtime will be re-set after copy operations finished
            self.dirs_pending_mtime.append(parent.path)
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

    @staticmethod
    def from_json(json_dct):
        nodes: List[TreeNode] = []
        for node in json_dct['_nodes'].values():
            nodes.append(TreeNode.from_json(node))
        return BackupTarget(json_dct['name'], json_dct['root'], json_dct['size'], nodes)
