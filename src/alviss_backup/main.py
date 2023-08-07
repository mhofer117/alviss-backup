import sys
import logging
import typer
import alviss_backup.backup

from typing import Optional

from alviss_backup.state import State, BackupTarget, Tree

app = typer.Typer()

# log lower levels to stdout
stdout_handler = logging.StreamHandler(stream=sys.stdout)
stdout_handler.addFilter(lambda rec: rec.levelno <= logging.INFO)
# log higher levels to stderr (red)
stderr_handler = logging.StreamHandler(stream=sys.stderr)
stderr_handler.addFilter(lambda rec: rec.levelno > logging.INFO)
logging.basicConfig(format='%(asctime)s %(levelname)s %(message)s', level=logging.DEBUG,
                    handlers=[stdout_handler, stderr_handler])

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


@app.command()
def main():
    # TODO: allow configuring from CLI
    archive: bool = True
    # process
    if not backup_root:
        raise Exception("No root path specified")
    state = State.init(backup_root)
    if action == "status":
        state.status()
    elif action == "backup":
        if not state.targets:
            raise Exception("No targets configured for {}".format(state.tree.root))
        state.refresh()
        if archive:
            # TODO: make exclude configurable
            exclude = []
            alviss_backup.backup.archive_old_files(state.targets, exclude)
        else:
            alviss_backup.backup.clean_old_files(state.targets)
        alviss_backup.backup.clean_obsolete_dirs(state.targets)
        alviss_backup.backup.sync_permissions(state.targets, state.tree)
        # create bundles
        bundles: alviss_backup.backup.BackupBundles = alviss_backup.backup.BackupBundles.from_tree(state.tree)
        alviss_backup.backup.backup_bundles(state.targets, bundles.sorted(), state.tree)
        alviss_backup.backup.sync_directory_times(state.targets, state.tree)
        state.save()
        state.status()
    elif action == "add-targets":
        # action TODO: implement cli configuration
        pass
    else:
        raise "Unknown action {}".format(action)


if __name__ == '__main__':
    main()
