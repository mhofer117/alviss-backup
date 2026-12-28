import logging
from collections import UserDict

from alviss_backup.state import BackupState, BackupTarget, DirNode, FileNode, Tree, TreeNode
from alviss_backup.util import format_size

log = logging.getLogger("rich")


class BackupBundle:
    def __init__(self, common_path: str, nodes: list[FileNode]):
        self.common_path = common_path
        self.nodes = nodes
        super().__init__()

    def oldest_age(self) -> float:
        return min(self.nodes, key=lambda file: file.mtime).mtime

    def get_files_for_backup(self) -> list[FileNode]:
        return list(filter(lambda file: file.state == BackupState.NOT_BACKED_UP, self.nodes))


class BackupBundles(UserDict[str, BackupBundle]):
    def __init__(self, bundles: list[BackupBundle]):
        super().__init__()
        self.add_all(bundles)

    def add(self, bundle: BackupBundle):
        self[bundle.common_path] = bundle

    def add_all(self, bundles: list[BackupBundle]):
        for bundle in bundles:
            self[bundle.common_path] = bundle

    def all(self) -> list[BackupBundle]:
        bundles: list[BackupBundle] = []
        for bundle in self.values():
            if isinstance(bundle, BackupBundle):
                bundles.append(bundle)
        return bundles

    def sorted_by_age_asc(self) -> list[BackupBundle]:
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
    def _bundle_files(from_nodes: list[TreeNode], tree: Tree, depth, max_depth) -> list[BackupBundle]:
        bundles: list[BackupBundle] = []
        for node in from_nodes:
            if isinstance(node, FileNode) and node.state == BackupState.NOT_BACKED_UP:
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


def plan_bundles(targets: list[BackupTarget], bundles: list[BackupBundle]) -> list[tuple[BackupTarget, list[FileNode]]]:
    files_for_targets: list[tuple[BackupTarget, list[FileNode]]] = []
    for target in targets:
        if not target.is_available():
            continue
        target_files: list[FileNode] = []
        planned_size = 0
        remaining: list[BackupBundle] = []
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
