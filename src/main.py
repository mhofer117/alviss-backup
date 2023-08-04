import json
from typing import List

from bundle import BackupBundle, BackupBundles
from tree import BackupState, Tree, TreeNode
from target import BackupTarget, BackupNode
from state import State


def plan_backups(target: BackupTarget, bundles: List[BackupBundle]):
    size: int = target.size
    used: int = sum(c.size for c in target.nodes)
    for bundle in bundles:
        bundle_files = bundle.get_files_for_backup()
        bundle_size = sum(file.size for file in bundle_files)
        if bundle_files and bundle_size <= size - used:
            for node in bundle_files:
                target.nodes.append(
                    BackupNode(node.path, node.mtime, node.size, BackupState.PLANNED)
                )
                node.state = BackupState.PLANNED
            used += bundle_size
    return used


target1 = BackupTarget("target1", "D:\\data\\incremental-spanning-backup\\target1", 500 * 1024 * 1024, [])
target2 = BackupTarget("target2", "D:\\data\\incremental-spanning-backup\\target2", 500 * 1024 * 1024, [])
target3 = BackupTarget("target3", "D:\\data\\incremental-spanning-backup\\target3", 500 * 1024 * 1024, [])

root = 'D:\\data\\android'
tree = Tree.from_source_dir(root)
state = State(tree, [target1, target2, target3])
# state.show()
state: State = json.loads(state.json(), object_hook=State.from_json)

for target in state.targets:
    if not target.is_available():
        continue
    # re-index target
    target.nodes = []
    for entry in Tree.from_target_dir(target.root).all_files():
        entry_state = BackupState.OBSOLETE
        current_item: TreeNode = state.tree.get(entry.path)
        if current_item and entry.equals(current_item):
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
bundles: BackupBundles = BackupBundles.from_tree(state.tree)
# TODO: check if a bundle is too big to fit a target, print warning or error out?
# print(json.dumps(bundles, indent=4, cls=StateEncoder))
# prioritize bundles with the oldest files
backup_priority = bundles.sorted()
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
