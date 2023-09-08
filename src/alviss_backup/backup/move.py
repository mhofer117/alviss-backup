import filecmp
import logging
import os
import shutil
from typing import List

from alviss_backup.state import Tree, BackupState, BackupTarget
from .paths import create_path_for_file

log = logging.getLogger("rich")


def perform_moves(targets: List[BackupTarget], source_tree: Tree, dry_run: bool):
    for target in targets:
        if not target.is_available():
            continue
        moved_files = target.get_moved()
        if moved_files:
            log.info(f'moving files in {target.name}')
            for file in moved_files:
                if file.moved_to is None:
                    log.warning(f'missing moved_to in MOVED file, skipping: {file.path} in {target.name}')
                    continue
                original = source_tree.get_file(file.moved_to)
                if not original:
                    log.warning(f"source file not found in tree: {file.moved_to}")
                    continue
                source_original_path = os.path.join(source_tree.root, file.moved_to)
                log.debug(f'moving file from "{file.path}" to "{file.moved_to}" in "{target.name}"')
                target_old_path = os.path.join(target.root, file.path)
                if not filecmp.cmp(source_original_path, target_old_path, shallow=False):
                    log.info(f"file does not match source, not moving: {file.path} to {file.moved_to} in {target.name}")
                    file.state = BackupState.OBSOLETE
                    file.moved_to = None
                    continue
                target_new_path = os.path.join(target.root, file.moved_to)
                if not dry_run:
                    if os.path.isdir(target_new_path):
                        shutil.rmtree(target_new_path)
                    elif os.path.exists(target_new_path):
                        os.remove(target_new_path)
                    create_path_for_file(target, file.moved_to, source_tree, dry_run=dry_run)
                    shutil.move(target_old_path, target_new_path)
                    target.move_file(file, file.moved_to)
                    file.state = BackupState.BACKED_UP
                    file.moved_to = None
