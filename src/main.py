import json
import os
from typing import List

import directory_tree
from directory_tree import BackupState
from state import State, BackupTarget, BackupNode, StateEncoder
from typing import TypedDict


class TreeMap(dict):
    add(self, node: directory_tree.TreeNode)
        self[node.path] = node

    get(self, path: str): directory_tree.TreeNode
        return self[path]

    parents(self, node: directory_tree.TreeNode): List[directory_tree.DirNode]
        parents = []
        while parent := self.get(node.parent)
            parents.append(parents)
        return parents


class TreeDict(TypedDict):
    path: str
    file: directory_tree.FileNode


class BackupBundle:
    commonPath: str
    size: int # todo, needs calculation, but actually we need only the size of the files_for_backup
    files: List[directory_tree.FileNode]

    get_files_for_backup(self):
        return list(
            filter(
                lambda file: file.state == BackupState.NOT_BACKED_UP,
                self.files
            )
        )


class BackupBundles(dict):
    add(self, bundle: BackupBundle)
        self[bundle.commonPath] = node

    get(self, path: str): directory_tree.TreeNode
        return self[path]


def map_treenodes_to_backupnodes(tree: List[directory_tree.TreeNode], current_tree: List[directory_tree.TreeNode]):
    results = []
    for entry in tree:
        if isinstance(entry, directory_tree.DirNode):
            sub_tree = []
            for node in current_tree:
                if isinstance(node, directory_tree.DirNode) and node.equals(entry):
                    sub_tree = node.children
                    break
            results.extend(
                map_treenodes_to_backupnodes(entry.children, sub_tree)
            )
        if isinstance(entry, directory_tree.FileNode):
            entry_state = BackupState.OBSOLETE
            for node in current_tree:
                if node.equals(entry):
                    entry_state = BackupState.BACKED_UP
                    # also mark original node as backed up
                    node.state = entry_state
                    break
            results.append(
                BackupNode(entry.path, entry.mtime, entry.size, entry_state)
            )
    return results


def extract_files(tree: List[directory_tree.TreeNode]):
    files = []
    for node in tree:
        if isinstance(node, directory_tree.DirNode):
            files.extend(extract_files(node.children))
        if isinstance(node, directory_tree.FileNode):
            files.append(node)
    return files


def bundle_files(tree: List[directory_tree.TreeNode], depth, max_depth):
    bundles: List[List[directory_tree.FileNode]] = []
    for node in tree:
        if isinstance(node, directory_tree.FileNode):
            if node.state == BackupState.NOT_BACKED_UP:
                bundles.append([node])
        if isinstance(node, directory_tree.DirNode) and node.children:
            if depth < max_depth:
                bundles.extend(bundle_files(node.children, depth + 1, max_depth))
            else:
                bundles.append(extract_files(node.children))
    bundles_filtered = []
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


def plan_backups(target: BackupTarget, tree: List[List[directory_tree.FileNode]]):
    bundles_filtered = []
    for bundle in tree:
        bundle_filtered = list(
            filter(
                lambda obj: obj.state == BackupState.NOT_BACKED_UP,
                bundle
            )
        )
        if bundle_filtered:
            bundles_filtered.append(bundle_filtered)
    size = target.size
    used = sum(c.size for c in target.nodes)
    for bundle in bundles_filtered:
        bundle_size = sum(c.size for c in bundle)
        if bundle_size <= size - used:
            for node in bundle:
                target.nodes.append(
                    BackupNode(os.path.join(node.path), node.mtime, node.get_size(), BackupState.PLANNED)
                )
                node.state = BackupState.PLANNED
            used += bundle_size
    return used


target1 = BackupTarget("target1", "D:\\data\\incremental-spanning-backup\\target1", 500 * 1024 * 1024, [])
target2 = BackupTarget("target2", "D:\\data\\incremental-spanning-backup\\target2", 500 * 1024 * 1024, [])
target3 = BackupTarget("target3", "D:\\data\\incremental-spanning-backup\\target3", 500 * 1024 * 1024, [])

root = 'D:\\data\\android'
tree = directory_tree.walk(root)
state = State(tree, [target1, target2, target3])
# state.show()
state: State = json.loads(state.json(), object_hook=State.from_json)

for target in state.targets:
    if not target.is_available():
        continue
    # re-index target
    target.nodes = map_treenodes_to_backupnodes(directory_tree.walk(target.root), state.tree)
    # print(json.dumps(target.nodes, indent=4, cls=StateEncoder))
    used = sum(c.size for c in target.nodes)
    print("Found", len(target.nodes), " existing in", target.name, used, round(used / 1024 / 1024), "MB", "of", target.size)

# create bundles
bundles = bundle_files(state.tree, 0, 1)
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
