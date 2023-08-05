import os
import sys
import shutil

from typing import List
from target import BackupTarget
from bundle import BackupBundles
from tree import Tree, FileNode, BackupState


def backup_bundles(targets: List[BackupTarget], bundles: BackupBundles, source_tree: Tree):
    # TODO: check if a bundle is too big to fit any of the targets, print warning or error out?
    for target in targets:
        if not target.is_available():
            continue
        # prioritize bundles with the oldest files
        for bundle in bundles.sorted():
            bundle_files = bundle.get_files_for_backup()
            bundle_size = sum(file.size for file in bundle_files)
            if bundle_files and bundle_size <= (target.size - target.used_size):
                print(f'backing up {bundle.common_path} to {target.name}')
                for file in bundle_files:
                    original = source_tree.get_file(file.path)
                    if not original:
                        # TODO: print warning log
                        continue
                    src = os.path.join(source_tree.root, file.path)
                    dst = os.path.join(target.root, file.path)
                    copy_file(src, dst)
                    original.state = BackupState.BACKED_UP
                    file.state = BackupState.BACKED_UP
                    target.add_node(file)


def copy_file(src: str, dst: str):
    while target.planned_bundles:
        if not os.path.isfile(src) and not os.path.islink(src):
            # TODO: print warning log
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        # TODO: remove or backup already existing files
        # TODO: error handling, make sure dst is not an existing directory, copy dir permissions...
        # copy content, stat-info (mode too), timestamps...
        shutil.copy2(src, dst, follow_symlinks=False)
        if sys.platform != "win32":
            # copy owner on non-windows platforms
            st = os.stat(src)
            os.chown(dst, st.st_uid, st.st_gid)
