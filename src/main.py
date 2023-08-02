import json
import os
from typing import List

import directory_tree
from directory_tree import BackupState
from state import State, BackupTarget, BackupNode

# test_node = BackupNode("/test/asdf", 300, BackupState.EXISTS)
# target1 = BackupTarget("target1", "D:\\data\\incremental-spanning-backup\\target1", 500 * 1024 * 1024, [test_node])
target1 = BackupTarget("target1", "D:\\data\\incremental-spanning-backup\\target1", 500 * 1024 * 1024, [])
print(target1.is_available())
target2 = BackupTarget("target2", "D:\\data\\incremental-spanning-backup\\target2", 500 * 1024 * 1024, [])
print(target2.is_available())
target3 = BackupTarget("target3", "D:\\data\\incremental-spanning-backup\\target3", 500 * 1024 * 1024, [])
print(target3.is_available())


def map_treenodes_to_backupnodes(tree: List[directory_tree.TreeNode], current_tree: List[directory_tree.TreeNode],
    path: str = ""):
    results = []
    for entry in tree:
        if isinstance(entry, directory_tree.DirNode):
            sub_tree = []
            for node in current_tree:
                if isinstance(node, directory_tree.DirNode) and node.equals(entry):
                    sub_tree = node.children
                    break
            results.extend(
                map_treenodes_to_backupnodes(entry.children, sub_tree, os.path.join(path, entry.name))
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
                BackupNode(os.path.join(path, entry.name), entry.mtime, entry.size, entry_state)
            )
    return results


tree = directory_tree.walk('D:\\data\\android')
target1.nodes = map_treenodes_to_backupnodes(directory_tree.walk(target1.root), tree)
target3.nodes = map_treenodes_to_backupnodes(directory_tree.walk(target3.root), tree)


def extract_files(tree: List[directory_tree.TreeNode]):
    files = []
    for node in tree:
        if isinstance(node, directory_tree.DirNode):
            files.extend(extract_files(node.children))
        else:
            files.append(node)
    return files


def bundle_files(tree: List[directory_tree.TreeNode], depth, max_depth):
    files = []
    for node in tree:
        if isinstance(node, directory_tree.FileNode):
            if node.state == BackupState.NOT_BACKED_UP:
                files.append([node])
        if isinstance(node, directory_tree.DirNode) and node.children:
            not_backed_up_children = list(
                filter(
                    lambda obj: obj.state == BackupState.NOT_BACKED_UP,
                    node.children
                )
            )
            if depth < max_depth:
                files.extend(bundle_files(not_backed_up_children, depth + 1, max_depth))
            else:
                files.append(extract_files(not_backed_up_children))
    return files


def plan_backups(target: BackupTarget, tree: List[List[directory_tree.FileNode]]):
    size = target.size
    used = sum(c.size for c in target.nodes)
    for bundle in tree:
        bundle_size = sum(c.size for c in bundle)
        if bundle_size <= size - used:
            for node in bundle:
                target.nodes.append(
                    BackupNode(os.path.join(node.name), node.mtime, node.get_size(), BackupState.PLANNED)
                )
                node.state = BackupState.PLANNED
            used += bundle_size
    return used


bundles = bundle_files(tree, 0, 1)
# print(json.dumps(bundles, indent=4, cls=StateEncoder))
# prioritize bundles with the oldest files
backup_priority = sorted(bundles, key=lambda bundle: min(bundle, key=lambda x: x.mtime).mtime)
# print(json.dumps(backup_priority, indent=4, cls=StateEncoder))
plan_backups(target1, backup_priority)
# print(json.dumps(target1.nodes, indent=4, cls=StateEncoder))
used = sum(c.size for c in target1.nodes)
print("Planned for target1:", used, round(used / 1024 / 1024), "MB", "of", target1.size)

state = State(tree, [target1, target2, target3])
# state.show()
state = json.loads(state.json(), object_hook=State.from_json)

print("Total size:", round(state.size() / 1024 / 1024), "MB")
