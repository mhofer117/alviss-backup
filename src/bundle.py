from typing import List

from tree import BackupState, Tree, TreeNode, FileNode, DirNode


class BackupBundle:
    def __init__(self, common_path: str, files: List[FileNode]):
        self.common_path = common_path
        self.files = files
        super().__init__()

    def oldest_age(self) -> float:
        return min(self.files, key=lambda file: file.mtime).mtime

    def get_files_for_backup(self):
        return list(
            filter(
                lambda file: file.state == BackupState.NOT_BACKED_UP,
                self.files
            )
        )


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

    def get(self, path: str) -> TreeNode:
        return self[path]

    def sorted(self) -> List[BackupBundle]:
        # prioritize bundles with the oldest files
        return sorted(self.all(), key=lambda bundle: bundle.oldest_age())

    @staticmethod
    def from_tree(tree: Tree):
        return BackupBundles(
            BackupBundles._bundle_files(tree.at_depth(0), tree, 0, 1)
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
