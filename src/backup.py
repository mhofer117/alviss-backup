import os
import sys
import shutil

from target import BackupTarget
from tree import Tree, FileNode, BackupState


def run_planned(target: BackupTarget, source_tree: Tree):
    while target.planned_bundles:
        file = target.planned_bundles.pop()
        src = os.path.join(source_tree.root, file.path)
        original = source_tree.get(file.path)
        if not isinstance(original, FileNode) or (not os.path.isfile(src) and not os.path.islink(src)):
            # TODO: print warning log
            continue
        dst = os.path.join(target.root, file.path)
        print("Backing up {} to {}".format(src, dst))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        # TODO: remove or backup already existing files
        # TODO: error handling, make sure dst is not an existing directory, copy dir permissions...
        # copy content, stat-info (mode too), timestamps...
        shutil.copy2(src, dst, follow_symlinks = False)
        if sys.platform != "win32":
            # copy owner on non-windows platforms
            st = os.stat(src)
            os.chown(dst, st.st_uid, st.st_gid)
        original.state = BackupState.BACKED_UP
        file.state = BackupState.BACKED_UP
        target.add_node(file)
