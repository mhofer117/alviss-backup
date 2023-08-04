import json
from typing import List

from bundle import BackupBundle, BackupBundles
from tree import BackupState, Tree, TreeNode
from target import BackupTarget, BackupNode
from state import State

# initialize example state from hardcoded values
test_root: str = 'D:\\data\\android'
test_tree: Tree = Tree.from_source_dir(test_root)
test_bundles: BackupBundles = BackupBundles.from_tree(test_tree)
target1 = BackupTarget("target1", "D:\\data\\incremental-spanning-backup\\target1", 500 * 1024 * 1024, [], [])
target1.refresh(test_tree)
target1.plan_backups(test_bundles)
target2 = BackupTarget("target2", "D:\\data\\incremental-spanning-backup\\target2", 500 * 1024 * 1024, [], [])
target2.refresh(test_tree)
target2.plan_backups(test_bundles)
target3 = BackupTarget("target3", "D:\\data\\incremental-spanning-backup\\target3", 500 * 1024 * 1024, [], [])
target3.refresh(test_tree)
target3.plan_backups(test_bundles)
stored_state: str = State(test_tree, [target1, target2, target3]).json()

print("--- test state creation finished ---")

if stored_state and False:
    # load state
    state: State = json.loads(stored_state, object_hook=State.from_json)
else:
    # initialize empty state
    # TODO: require setting a root first
    state: State = State(Tree(test_root, []), [])

# for target in state.targets:
#     target.refresh(state.tree)

# create bundles
# bundles: BackupBundles = BackupBundles.from_tree(state.tree)

# for target in state.targets:
#     if not target.is_available():
#         continue
#     target.plan_backups(bundles)

# state.show()
state.status()
