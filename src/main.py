import sys
import logging

from typing import Optional

from target import BackupTarget, BackupBundles
from tree import Tree
from state import State

# log lower levels to stdout
stdout_handler = logging.StreamHandler(stream=sys.stdout)
stdout_handler.addFilter(lambda rec: rec.levelno <= logging.INFO)
# log higher levels to stderr (red)
stderr_handler = logging.StreamHandler(stream=sys.stderr)
stderr_handler.addFilter(lambda rec: rec.levelno > logging.INFO)
logging.basicConfig(format='%(asctime)s %(levelname)s %(message)s', level=logging.DEBUG, handlers=[stdout_handler, stderr_handler])


# initialize example state from hardcoded values
if sys.platform != "win32":
    test_root: str = '/home/mhofer/tmp'
else:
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
# logging.debug("--- test state creation finished ---")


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
    # action TODO: implement cli configuration
    pass
else:
    raise "Unknown action {}".format(action)
