import os
from typing import List

from bundle import BackupBundles
from tree import Tree, TreeNode, FileNode, BackupState


class BackupNode:
    def __init__(self, path: str, mtime: float, size: int, state: BackupState = BackupState.UNKNOWN):
        self.path = path
        self.mtime = mtime
        self.size = size
        self.state = state

    def equals(self, other: TreeNode):
        return isinstance(other,
                          FileNode) and self.path == other.path and self.mtime == other.mtime and self.size == other.size

    @staticmethod
    def from_json(json_dct):
        return BackupNode(json_dct['path'], json_dct['mtime'], json_dct['size'], BackupState(json_dct['state']))


class BackupTarget:
    def __init__(self, name: str, root: str, size: int, nodes: List[BackupNode], planned_bundles: List[BackupNode]):
        self.name = name
        self.root = root
        self.size = size
        self.nodes = nodes
        self.used_size: int = sum(node.size for node in nodes)
        self.planned_bundles = planned_bundles
        self.planned_size: int = sum(node.size for node in planned_bundles)

    def refresh(self, current_tree: Tree):
        if not self.is_available():
            self.update_states(current_tree)
            # TODO: show warning
            return
        self.nodes = []
        self.used_size = 0
        self.planned_bundles = []
        self.planned_size = 0
        for entry in Tree.from_target_dir(self.root).all_files():
            self.add_node(
                BackupNode(entry.path, entry.mtime, entry.size, BackupState.UNKNOWN)
            )
        self.update_states(current_tree)

    def update_states(self, current_tree: Tree):
        for entry in self.nodes:
            current_item: FileNode = current_tree.get_file(entry.path)
            if current_item and entry.equals(current_item):
                entry.state = BackupState.BACKED_UP
                # also mark original node as backed up
                current_item.state = BackupState.BACKED_UP
            else:
                entry.state = BackupState.OBSOLETE

    def is_available(self) -> bool:
        return os.path.exists(os.path.join(self.root, ".incremental-spanning-backup-target"))

    def add_node(self, node: BackupNode):
        self.nodes.append(node)
        self.used_size += node.size

    def get_backed_up(self) -> List[BackupNode]:
        return list(filter(lambda node: node.state == BackupState.BACKED_UP, self.nodes))

    def get_obsolete(self) -> List[BackupNode]:
        return list(filter(lambda node: node.state == BackupState.OBSOLETE, self.nodes))

    def get_planned(self) -> List[BackupNode]:
        return list(filter(lambda node: node.state == BackupState.PLANNED, self.planned_bundles))

    def plan_backups(self, bundles: BackupBundles):
        # prioritize bundles with the oldest files
        # TODO: check if a bundle is too big to fit any of the targets, print warning or error out?
        for bundle in bundles.sorted():
            bundle_files = bundle.get_files_for_backup()
            bundle_size = sum(file.size for file in bundle_files)
            if bundle_files and bundle_size <= (self.size - self.used_size - self.planned_size):
                for node in bundle_files:
                    self.planned_bundles.append(
                        BackupNode(node.path, node.mtime, node.size, BackupState.PLANNED)
                    )
                    node.state = BackupState.PLANNED
                self.planned_size += bundle_size

    @staticmethod
    def from_json(json_dct):
        nodes = list(map(BackupNode.from_json, json_dct['nodes']))
        planned_bundles = list(map(BackupNode.from_json, json_dct['planned_bundles']))
        return BackupTarget(json_dct['name'], json_dct['root'], json_dct['size'], nodes, planned_bundles)
