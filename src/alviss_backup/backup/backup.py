import logging
import os
import re
import shutil
import stat
from copy import copy
from datetime import date
from typing import List, Optional

from alviss_backup.constants import archive_directory
from alviss_backup.state import Tree, BackupState, BackupTarget
from .bundle import BackupBundle


def archive_old_files(targets: List[BackupTarget], excludes: List[str], dry_run: bool):
    exclude_patterns: List[re.Pattern] = list(map(re.compile, excludes))
    for target in targets:
        if not target.is_available():
            continue
        for file in target.get_obsolete():
            if any(pattern.search(file.path) for pattern in exclude_patterns):
                path = os.path.join(target.root, file.path)
                logging.debug(f'removing file (excluded from archiving) "{file.path}" in {target.name}')
                if not dry_run:
                    os.remove(path)
                target.remove_node(file)
                continue
            archive_path = os.path.join(archive_directory, date.today().strftime("%Y-%m-%d"))
            src = os.path.join(target.root, file.path)
            dst = os.path.join(target.root, archive_path, file.path)
            logging.debug(f'archiving {file.path} in {target.name}')
            if not dry_run:
                if os.path.isdir(dst):
                    shutil.rmtree(dst)
                else:
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.move(src, dst)
            file.state = BackupState.ARCHIVED
            target.move_file(file, os.path.join(archive_path, file.path))

        archive_root = os.path.join(target.root, archive_directory)
        if os.path.isdir(archive_root):
            archives: List[str] = list(map(
                lambda a: a.name,
                filter(lambda a: a.is_dir(follow_symlinks=False), os.scandir(archive_root))
            ))
            dailies: List[str] = list(
                sorted(filter(lambda a: re.fullmatch(r'\d\d\d\d-\d\d-\d\d', a), archives), reverse=True)
            )
            # keep 7 dailies and move the remaining into monthlies
            for daily in dailies[7:]:
                monthly = daily[:7]  # extract first 7 chars (YYYY-mm)
                _move_archive_into(
                    os.path.join(archive_directory, daily),
                    os.path.join(archive_directory, monthly),
                    target,
                    dry_run
                )
                pass
            archives: List[str] = list(map(
                lambda a: a.name,
                filter(lambda a: a.is_dir(follow_symlinks=False), os.scandir(archive_root))
            ))
            monthlies: List[str] = list(
                sorted(filter(lambda a: re.fullmatch(r'\d\d\d\d-\d\d', a), archives), reverse=True)
            )
            # keep 6 monthlies and move the remaining into yearlies
            for monthly in monthlies[6:]:
                yearly = monthly[:4]  # extract first 4 chars (YYYY)
                _move_archive_into(
                    os.path.join(archive_directory, monthly),
                    os.path.join(archive_directory, yearly),
                    target,
                    dry_run
                )
                pass
            pass


def _move_archive_into(from_archive, to_archive, target: BackupTarget, dry_run: bool):
    logging.debug(f'moving archive {from_archive} to {to_archive} in {target.name}')
    old_archive = target.get_dir(from_archive)
    for file in target.all_files_below([old_archive]):
        file_relative_path = os.path.relpath(file.path, from_archive)
        src = os.path.join(target.root, file.path)
        dst = os.path.join(target.root, to_archive, file_relative_path)
        if not dry_run:
            if os.path.isdir(dst):
                shutil.rmtree(dst)
            else:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.move(src, dst)
        target.move_file(file, os.path.join(to_archive, file_relative_path))


def clean_old_files(targets: List[BackupTarget]):
    for target in targets:
        if not target.is_available():
            continue
        for file in target.get_obsolete():
            path = os.path.join(target.root, file.path)
            logging.debug(f'removing file "{file.path}" in {target.name}')
            if not dry_run:
                os.remove(path)
            target.remove_node(file)


def clean_obsolete_dirs(targets: List[BackupTarget], dry_run: bool):
    for target in targets:
        if not target.is_available():
            continue
        for node in sorted(target.all_dirs(), key=lambda d: d.depth, reverse=True):
            if len(node.children) > 0:
                continue
            logging.debug(f'removing {node.path} in {target.name}')
            if not dry_run:
                os.rmdir(os.path.join(target.root, node.path))
            target.remove_node(node)


def sync_permissions(targets: List[BackupTarget], source_tree: Tree, dry_run: bool):
    for target in targets:
        if not target.is_available():
            continue
        for node in target.all():
            if all(c.state != BackupState.BACKED_UP for c in target.all_files_below([node])):
                continue
            source = source_tree.get(node.path)
            if not source:
                logging.warning(f"source not found in tree: {node.path}")
                continue
            if not node.permissions_equal(source):
                logging.debug(f'updating permissions of {node.path} in {target.name}')
                dst = os.path.join(target.root, node.path)
                if not dry_run:
                    set_permissions(dst, source.mode, source.uid, source.gid)


def sync_directory_times(targets: List[BackupTarget], source_tree: Tree, dry_run):
    for target in targets:
        if not target.is_available():
            continue
        for node in target.all_dirs():
            if all(c.state != BackupState.BACKED_UP for c in target.all_files_below([node])):
                continue
            source = source_tree.get(node.path)
            if not source:
                logging.warning(f"source not found in tree: {node.path}")
                continue
            if node.mtime != source.mtime:
                logging.debug(f'updating mtime of {node.path} in {target.name}')
                dst = os.path.join(target.root, node.path)
                if not dry_run:
                    os.utime(dst, (source.mtime, source.mtime))


def backup_bundles(targets: List[BackupTarget], bundles: List[BackupBundle], source_tree: Tree, dry_run: bool):
    for target in targets:
        if not target.is_available():
            continue
        for bundle in bundles.copy():  # bundles list must be copied, so we can remove elements during iteration
            bundle_files = bundle.get_files_for_backup()
            if not bundle_files:
                bundles.remove(bundle)
                continue
            bundle_size = sum(file.size for file in bundle_files)
            if bundle_size > (target.size - target.used_size):
                if not any(bundle_size <= (t.size - t.used_size) for t in targets):
                    if len(bundle.nodes) > 1:
                        logging.error(
                            f'Bundle is too big to fit any target: {bundle.common_path}, '
                            f'consider removing --bundle-depth option or add more/bigger targets'
                        )
                    bundles.remove(bundle)
                continue
            logging.debug(f'backing up {bundle.common_path} to {target.name}')
            for file in bundle_files:
                original = source_tree.get_file(file.path)
                if not original:
                    logging.warning(f"source file not found in tree: {file.path}")
                    continue
                src = os.path.join(source_tree.root, file.path)
                dst = os.path.join(target.root, file.path)
                # create required directories and fill affected_dirs
                create_path_for_file(target, file.path, source_tree, dry_run)
                if not dry_run:
                    # copy file
                    copy_file(src, dst)
                    # copy timestamps
                    os.utime(dst, (file.mtime, file.mtime))  # should be (atime, mtime), but I don't care about atime
                    # copy permissions
                    set_permissions(dst, file.mode, file.uid, file.gid)
                # update states and add to target
                original.state = BackupState.BACKED_UP
                file.state = BackupState.BACKED_UP
                target.add_node(copy(file))
            bundles.remove(bundle)


def create_path_for_file(target: BackupTarget, file_path: str, source_tree: Tree, dry_run: bool):
    path = file_path
    parents: List[str] = []
    while path != "":
        path = os.path.dirname(path)
        parents.append(path)
    if not parents:
        return []
    parents.pop()  # pop root path
    while parents:
        path = parents.pop()
        source = source_tree.get_dir(path)
        if not target.get(path):
            dst = os.path.join(target.root, path)
            if not dry_run:
                os.mkdir(dst)
                set_permissions(dst, source.mode, source.uid, source.gid)
            node = copy(source)
            node.children = []
            node.size = 0
            target.add_node(node)


def copy_file(src: str, dst: str):
    if not os.path.isfile(src) and not os.path.islink(src):
        logging.warning(f'not a file or symlink, skipping: {src}')
        return
    if os.path.isdir(dst):
        if len(os.listdir(dst)) == 0:
            os.rmdir(dst)
        else:
            logging.warning(f'dst is a directory with content, cannot copy file to: {dst}')
            return
    # copy content
    shutil.copyfile(src, dst, follow_symlinks=False)


def set_permissions(dst: str, mode: int, uid: Optional[int], gid: Optional[int]):
    # os implementation of chmod is buggy and will error if follow_symlinks is false but not supported,
    # even if src is a file, so the error is useless...
    # for this reason, set follow_symlinks to True unless the file is actually a symlink
    follow_symlinks = True
    if os.path.islink(dst):
        follow_symlinks = False
    # ignore flags and extended filesystem attributes (for now), see shutil.copystat/shutil._copyxattr
    try:
        # copy mode (as far as possible)
        os.chmod(dst, stat.S_IMODE(mode), follow_symlinks=follow_symlinks)
    except NotImplementedError:
        # chmod not supported for symlinks on this platform, ignore
        pass
    if getattr(os, 'chown', False) and (uid or gid):
        # copy ownership if possible
        if uid is None:
            uid = -1
        if gid is None:
            gid = -1
        os.chown(dst, uid, gid, follow_symlinks=False)
