from typing import Optional

from target import BackupTarget, BackupBundles
from tree import Tree
from state import State

# initialize example state from hardcoded values
test_root: str = 'D:\\data\\android'
# test_tree: Tree = Tree.from_source_dir(test_root)
# test_bundles: BackupBundles = BackupBundles.from_tree(test_tree)
# target1 = BackupTarget("target1", "D:\\data\\incremental-spanning-backup\\target1", 500 * 1024 * 1024, [], [])
# target1.refresh(test_tree)
# target1.plan_backups(test_bundles)
# target2 = BackupTarget("target2", "D:\\data\\incremental-spanning-backup\\target2", 500 * 1024 * 1024, [], [])
# target2.refresh(test_tree)
# target2.plan_backups(test_bundles)
# target3 = BackupTarget("target3", "D:\\data\\incremental-spanning-backup\\target3", 500 * 1024 * 1024, [], [])
# target3.refresh(test_tree)
# target3.plan_backups(test_bundles)
# State(test_root, test_tree, [target1, target2, target3]).save()
# State(test_root, Tree(test_root, []), [target1, target2, target3]).save()
# print("--- test state creation finished ---")


# input TODO: allow setting from CLI
action: Optional[str] = None
if not action:
    action = "backup"  # default action
backup_root: Optional[str] = test_root

# process
if not backup_root:
    raise Exception("No root path specified")
state = State.init(backup_root)
if action == "status":
    state.status()
elif action == "backup":
    state.run_backup()
    state.status()
elif action == "add-targets":
    # TODO
    pass
else:
    raise "Unknown action {}".format(action)
