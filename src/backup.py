import os
import sys
import stat
import shutil
import logging
from typing import List, Optional

from bundle import BackupBundle
from target import BackupTarget
from tree import Tree, BackupState, FileNode


def clean_old_files(targets: List[BackupTarget]):
    for target in targets:
        if not target.is_available():
            continue
        for file in target.get_obsolete():
            path = os.path.join(target.root, file.path)
            parent_dir = os.path.dirname(path)
            logging.debug(f'removing {file.path} in {target.name}')
            os.remove(path)
            while len(os.listdir(parent_dir)) == 0:
                logging.debug(f'removing {os.path.relpath(parent_dir, target.root)} in {target.name}')
                os.rmdir(parent_dir)
                parent_dir = os.path.dirname(parent_dir)
            target.remove_node(file)


def backup_bundles(targets: List[BackupTarget], bundles: List[BackupBundle], source_tree: Tree):
    # TODO: check if a bundle is too big to fit any of the targets, print warning or error out?
    for target in targets:
        if not target.is_available():
            continue
        for bundle in bundles:
            bundle_files = bundle.get_files_for_backup()
            if not bundle_files:
                continue
            bundle_size = sum(file.size for file in bundle_files)
            if bundle_size > (target.size - target.used_size):
                continue
            logging.debug(f'backing up {bundle.common_path} to {target.name}')
            for file in bundle_files:
                original = source_tree.get_file(file.path)
                if not original:
                    logging.warning(f"source file not found in tree: {file.path}")
                    continue
                src = os.path.join(source_tree.root, file.path)
                dst = os.path.join(target.root, file.path)
                create_path_for_file(target, file.path, source_tree)
                copy_file(src, dst, file.mtime, file.mode, file.uid, file.gid)
                original.state = BackupState.BACKED_UP
                file.state = BackupState.BACKED_UP
                target.add_node(file)


def create_path_for_file(target: BackupTarget, file_path: str, source_tree: Tree):
    path = file_path
    parents: List[str] = []
    while path != "":
        path = os.path.dirname(path)
        parents.append(path)
    if not parents:
        return
    parents.pop()  # pop root path
    while parents:
        path = parents.pop()
        parent = source_tree.get(path)
        if not target.get(path):
            src = os.path.join(source_tree.root, path)
            dst = os.path.join(target.root, path)
            os.mkdir(dst)
            shutil.copystat(src, dst, follow_symlinks=False)
            if sys.platform != "win32":
                # copy owner on non-windows platforms
                st = os.stat(src)
                os.chown(dst, st.st_uid, st.st_gid)
            target.add_node(parent)


def copy_file(src: str, dst: str, mtime: float, mode: int, uid: Optional[int], gid: Optional[int]):
    if not os.path.isfile(src) and not os.path.islink(src):
        logging.warning(f'not a file or symlink, skipping: {src}')
        return
    if os.path.isdir(dst):
        if len(os.listdir(dst)) == 0:
            os.rmdir(dst)
        else:
            logging.warning(f'dst is a directory with content, cannot copy file to: {dst}')
            return
    # os implementation of chmod is buggy and will error if follow_symlinks is false but not supported,
    # even if src is a file, so the error is useless...
    # for this reason, set follow_symlinks to True unless the file is actually a symlink
    follow_symlinks = True
    if os.path.islink(src):
        follow_symlinks = False
    # copy content
    shutil.copyfile(src, dst, follow_symlinks=follow_symlinks)
    # copy timestamps and
    os.utime(dst, (mtime, mtime))  # should be (atime, mtime), but I don't care about atime
    # ignore flags and extended filesystem attributes (for now), see shutil.copystat/shutil._copyxattr
    try:
        # copy mode (as far as possible)
        os.chmod(dst, stat.S_IMODE(mode), follow_symlinks=follow_symlinks)
    except NotImplementedError:
        # chmod not supported for symlinks on this platform, ignore
        pass
    if getattr(os, 'chown', False) and (uid or gid):
        # copy ownership if possible
        if not uid:
            uid = -1
        if not gid:
            gid = -1
        os.chown(dst, uid, gid, follow_symlinks=False)
