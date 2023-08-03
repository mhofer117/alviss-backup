import json
import os
from typing import List
from directory_tree import BackupState, Tree, TreeNode, FileNode, DirNode, walk
from state import State, BackupTarget, BackupNode, StateEncoder
from typing import TypedDict


class BackupBundle:
    commonPath: str
    size: int  # todo, needs calculation, but actually we need only the size of the files_for_backup
    files: List[FileNode]

    def get_files_for_backup(self):
        return list(
            filter(
                lambda file: file.state == BackupState.NOT_BACKED_UP,
                self.files
            )
        )


class BackupBundles(dict):
    def add(self, bundle: BackupBundle):
        self[bundle.commonPath] = node

    def get(self, path: str) -> TreeNode:
        return self[path]


def bundle_files(from_nodes: List[TreeNode], tree: Tree, depth, max_depth) -> List[List[FileNode]]:
    bundles: List[List[FileNode]] = []
    for node in from_nodes:
        if isinstance(node, FileNode):
            if node.state == BackupState.NOT_BACKED_UP:
                bundles.append([node])
        if isinstance(node, DirNode) and node.children:
            if depth < max_depth:
                bundles.extend(bundle_files(tree.children(node), tree, depth + 1, max_depth))
            else:
                bundles.append(tree.all_files_below([node]))
    bundles_filtered: List[List[FileNode]] = []
    for bundle in bundles:
        bundle_filtered = list(
            filter(
                lambda obj: obj.state == BackupState.NOT_BACKED_UP,
                bundle
            )
        )
        if bundle_filtered:
            bundles_filtered.append(bundle_filtered)
    return bundles_filtered


def plan_backups(target: BackupTarget, tree: List[List[FileNode]]):
    bundles_filtered: List[List[FileNode]] = []
    for bundle in tree:
        bundle_filtered = list(
            filter(
                lambda obj: obj.state == BackupState.NOT_BACKED_UP,
                bundle
            )
        )
        if bundle_filtered:
            bundles_filtered.append(bundle_filtered)
    size: int = target.size
    used: int = sum(c.size for c in target.nodes)
    for bundle in bundles_filtered:
        bundle_size = sum(c.size for c in bundle)
        if bundle_size <= size - used:
            for node in bundle:
                target.nodes.append(
                    BackupNode(os.path.join(node.path), node.mtime, node.size, BackupState.PLANNED)
                )
                node.state = BackupState.PLANNED
            used += bundle_size
    return used


target1 = BackupTarget("target1", "D:\\data\\incremental-spanning-backup\\target1", 500 * 1024 * 1024, [])
target2 = BackupTarget("target2", "D:\\data\\incremental-spanning-backup\\target2", 500 * 1024 * 1024, [])
target3 = BackupTarget("target3", "D:\\data\\incremental-spanning-backup\\target3", 500 * 1024 * 1024, [])

root = 'D:\\data\\android'
tree = Tree(walk(root))
state = State(tree, [target1, target2, target3])
# state.show()
state: State = json.loads(state.json(), object_hook=State.from_json)

for target in state.targets:
    if not target.is_available():
        continue
    # re-index target
    target.nodes = []
    for entry in walk(target.root):
        if isinstance(entry, FileNode):
            entry_state = BackupState.OBSOLETE
            current_item: TreeNode = state.tree.get(entry.path)
            if isinstance(current_item, FileNode):
                entry_state = BackupState.BACKED_UP
                # also mark original node as backed up
                current_item.state = entry_state
            target.nodes.append(
                BackupNode(entry.path, entry.mtime, entry.size, entry_state)
            )
    # print(json.dumps(target.nodes, indent=4, cls=StateEncoder))
    used = sum(c.size for c in target.nodes)
    print("Found", len(target.nodes), " existing in", target.name, used, round(used / 1024 / 1024), "MB", "of", target.size)

# create bundles
bundles = bundle_files(state.tree.at_depth(0), state.tree, 0, 1)
# TODO: check if a bundle is too big to fit a target, print warning or error out?
# print(json.dumps(bundles, indent=4, cls=StateEncoder))
# prioritize bundles with the oldest files
backup_priority = sorted(bundles, key=lambda bundle: min(bundle, key=lambda x: x.mtime).mtime)
# print(json.dumps(backup_priority, indent=4, cls=StateEncoder))

for target in state.targets:
    if not target.is_available():
        continue
    plan_backups(target, backup_priority)
    # print(json.dumps(target.nodes, indent=4, cls=StateEncoder))
    planned = list(filter(lambda obj: obj.state == BackupState.PLANNED, target.nodes))
    used = sum(c.size for c in planned)
    print("Planned", len(planned), "for", target.name, used, "of", target.size, "=>", round(used / 1024 / 1024), "MB")
    backed_up = list(filter(lambda obj: obj.state == BackupState.BACKED_UP, target.nodes))
    used = sum(c.size for c in backed_up)
    print("Already backed up", len(backed_up), "in", target.name, used, "of", target.size, "=>", round(used / 1024 / 1024),
          "MB")
    obsolete = list(filter(lambda obj: obj.state == BackupState.OBSOLETE, target.nodes))
    used = sum(c.size for c in obsolete)
    print(len(obsolete), "obsolete in", target.name, used, "of", target.size, "=>", round(used / 1024 / 1024), "MB")
    used = sum(c.size for c in target.nodes)
    print("Total", len(target.nodes), "in", target.name, used, "of", target.size, "=>", round(used / 1024 / 1024), "MB")

print("Total size:", round(state.size() / 1024 / 1024), "MB")

# state.show()
