import logging
from typing import List, Tuple, Optional

from alviss_backup.state import BackupTarget, BackupState, Tree, TreeNode, \
    FileNode, DirNode
from alviss_backup.util import format_size

log = logging.getLogger("rich")


class BackupBundle:
    def __init__(self, common_path: str, nodes: List[FileNode]):
        self.common_path = common_path
        self.nodes = nodes
        super().__init__()

    def oldest_age(self) -> float:
        return min(self.nodes, key=lambda file: file.mtime).mtime

    def get_files_for_backup(self) -> List[FileNode]:
        return list(filter(lambda file: file.state == BackupState.NOT_BACKED_UP, self.nodes))


class BackupBundles(dict):
    def __init__(self, bundles: List[BackupBundle]):
        self.add_all(bundles)
        super().__init__()

    def add(self, bundle: BackupBundle):
        self[bundle.common_path] = bundle

    def add_all(self, bundles: List[BackupBundle]):
        for bundle in bundles:
            self[bundle.common_path] = bundle

    def all(self) -> List[BackupBundle]:
        bundles: List[BackupBundle] = []
        for bundle in self.values():
            if isinstance(bundle, BackupBundle):
                bundles.append(bundle)
        return bundles

    def sorted_by_age_asc(self) -> List[BackupBundle]:
        # prioritize bundles with the oldest files
        return sorted(self.all(), key=lambda bundle: bundle.oldest_age())

    @staticmethod
    def from_tree(tree: Tree, max_depth):
        root = tree.get_dir("")
        if root is None:
            raise ValueError(f'Root directory not found in tree for {tree.root}')
        return BackupBundles(
            BackupBundles._bundle_files([root], tree, -1, max_depth)
        )

    @staticmethod
    def _bundle_files(from_nodes: List[TreeNode], tree: Tree, depth, max_depth) -> List[BackupBundle]:
        bundles: List[BackupBundle] = []
        for node in from_nodes:
            if isinstance(node, FileNode):
                if node.state == BackupState.NOT_BACKED_UP:
                    bundles.append(BackupBundle(node.path, [node]))
            if isinstance(node, DirNode) and node.children:
                if depth < max_depth:
                    bundles.extend(BackupBundles._bundle_files(tree.children(node), tree, depth + 1, max_depth))
                else:
                    all_files_below = tree.all_files_below([node])
                    not_backed_up = list(filter(lambda file: file.state == BackupState.NOT_BACKED_UP, all_files_below))
                    if not_backed_up:
                        bundles.append(BackupBundle(node.path, tree.all_files_below([node])))
        return bundles


def plan_bundles(targets: List[BackupTarget], bundles: List[BackupBundle]) -> List[Tuple[BackupTarget, List[FileNode]]]:
    files_for_targets: List[Tuple[BackupTarget, List[FileNode]]] = []
    for target in targets:
        if not target.is_available():
            continue
        target_files: List[FileNode] = []
        planned_size = 0
        remaining: List[BackupBundle] = []
        for bundle in bundles:
            bundle_files = bundle.get_files_for_backup()
            bundle_size = sum(file.calculate_size_on_disk(target.block_size) for file in bundle_files)
            if bundle_size > (target.size - target.used_size - target.reserved_size - planned_size):
                remaining.append(bundle)
                continue
            planned_size += bundle_size
            target_files.extend(bundle_files)
        bundles[:] = remaining  # only leave remaining left in the bundle list
        if len(target_files) > 0:
            files_for_targets.append((target, target_files))
    if len(bundles):
        remaining_files = [item for bundle in bundles for item in bundle.get_files_for_backup()]
        # hint: it is possible to have very small files remaining but they won't fit due to block size of the target
        remaining_size = sum(file.size for file in remaining_files)
        log.warning(
            f'Not enough target disk space, missing {format_size(remaining_size)} for {len(remaining_files)} files, '
            f'add new targets or bring them online!'
        )
    return files_for_targets
