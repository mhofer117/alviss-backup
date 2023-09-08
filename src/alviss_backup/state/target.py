import logging
import os
import time
from pathlib import Path
from typing import List

from alviss_backup.constants import target_state_file
from alviss_backup.util import disk_block_size, size_on_disk, format_duration
from .tree import Tree, TreeNode, FileNode, BackupState

log = logging.getLogger("rich")


class BackupTarget(Tree):
    def __init__(
        self, name: str, root: str, size: int, nodes: List[TreeNode],
        reserved_size: int = 0, used_size: int = 0, block_size: int = 0
    ):
        super().__init__(root, nodes)
        self.name: str = name
        self.size: int = size
        self.used_size: int = used_size
        self.reserved_size: int = reserved_size
        self.block_size: int = block_size
        if self.is_available():
            filepath = os.path.join(self.root, target_state_file)
            os_stat = os.stat(filepath)
            self.block_size = disk_block_size(filepath, os_stat)
        self.dirs_pending_mtime: List[str] = []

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
        refresh_start = time.time()
        new_nodes: List[TreeNode] = Tree._build(self.root)
        tree_refresh_end = time.time()
        log.debug(f'{self.name}: refreshing {self.root} took {format_duration(tree_refresh_end - refresh_start)}')
        for old_node in self.all():
            if not any(new_node.path == old_node.path for new_node in new_nodes):
                self._remove(old_node)
        remove_nodes_end = time.time()
        log.debug(f'{self.name}: removing nonexistent nodes took {format_duration(remove_nodes_end - tree_refresh_end)}')
        for new_node in new_nodes:
            existing = self.get(new_node.path)
            if isinstance(existing, FileNode) and isinstance(new_node, FileNode):
                # preserve state, removed_at for existing file nodes
                # do not check equality here, it is checked separately in state.update_states
                new_node.state = existing.state
                new_node.removed_at = existing.removed_at
            if existing:
                self._remove(existing)
            self._add(new_node)
        replace_nodes_end = time.time()
        log.debug(f'{self.name}: replacing existing nodes took {format_duration(replace_nodes_end - remove_nodes_end)}')
        self.used_size = self.calculate_actual_disk_used()
        calculate_size_end = time.time()
        log.debug(f'{self.name}: calculating size {format_duration(calculate_size_end - replace_nodes_end)}')
        refresh_end = time.time()
        log.debug(f'{self.name}: total refresh duration was {format_duration(refresh_end - refresh_start)}')

    def add_node(self, node: TreeNode):
        parent = self.parent(node.path)
        if not parent:
            raise Exception(f"File in target without parent directory: {node.path}")
        if self.get(node.path):
            raise Exception(f"File already exists in target: {node.path}")
        parent.children.append(os.path.basename(node.path))
        if parent.path not in self.dirs_pending_mtime:
            # mark directory so mtime will be re-set after copy operations finished
            self.dirs_pending_mtime.append(parent.path)
        absolute_path = os.path.join(self.root, node.path)
        os_stat = os.stat(absolute_path)
        node.size_on_disk = size_on_disk(absolute_path, os_stat)
        self.used_size += node.get_size_on_disk()
        self._add(node)

    def remove_node(self, node: TreeNode):
        parent = self.parent(node.path)
        if not parent:
            raise Exception(f"File in target without parent directory: {node.path}")
        parent.children.remove(os.path.basename(node.path))
        if parent.path not in self.dirs_pending_mtime:
            # mark directory so mtime will be re-set after copy operations finished
            self.dirs_pending_mtime.append(parent.path)
        self.used_size -= node.get_size_on_disk()
        self._remove(node)

    def move_file(self, file: FileNode, new_path: str, replace: bool = True):
        self.remove_node(file)
        existing = self.get(new_path)
        if existing and replace:
            self.remove_node(existing)
        elif existing:
            raise Exception(f"Move to existing file: {new_path}")
        file.path = new_path
        file.depth = len(Path(new_path).parents) - 1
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
        return BackupTarget(
            json_dct['name'], json_dct['root'], json_dct['size'], nodes,
            json_dct.get('reserved_size', 0), json_dct.get('used_size', 0), json_dct.get('block_size', 0)
        )
