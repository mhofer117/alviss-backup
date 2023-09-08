import logging
import os
import re
import shutil
from datetime import date
from typing import List

from alviss_backup.constants import archive_directory
from alviss_backup.state import BackupState, BackupTarget
from .paths import create_path_for_file

log = logging.getLogger("rich")


def archive_old_files(targets: List[BackupTarget], excludes: List[str], dry_run: bool):
    exclude_patterns: List[re.Pattern] = list(map(re.compile, excludes))
    for target in targets:
        if not target.is_available():
            continue
        obsolete_files = target.get_obsolete()
        if obsolete_files:
            log.info(f'archiving old files in {target.name}')
            for file in obsolete_files:
                if any(pattern.search(file.path) for pattern in exclude_patterns):
                    path = os.path.join(target.root, file.path)
                    log.debug(f'removing file (excluded from archiving) "{file.path}" in {target.name}')
                    if not dry_run:
                        os.remove(path)
                        target.remove_node(file)
                    continue
                removed_at = date.today()
                if file.removed_at:
                    removed_at = date.fromtimestamp(file.removed_at)
                archive_path = os.path.join(archive_directory, removed_at.strftime("%Y-%m-%d"))
                src = os.path.join(target.root, file.path)
                dst = os.path.join(target.root, archive_path, file.path)
                log.debug(f'archiving {file.path} in {target.name}')
                if not dry_run:
                    if os.path.isdir(dst):
                        shutil.rmtree(dst)
                    elif os.path.exists(dst):
                        os.remove(dst)
                    create_path_for_file(
                        target, file.path, source_tree=target,
                        target_archive_prefix=archive_path, dry_run=dry_run
                    )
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
                sorted(filter(lambda a: re.fullmatch(r'\d\d\d\d-\d\d-\d\d', a), archives), reverse=False)
            )
            # keep 7 dailies and move the remaining into monthlies
            for daily in dailies[:-7]:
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
                sorted(filter(lambda a: re.fullmatch(r'\d\d\d\d-\d\d', a), archives), reverse=False)
            )
            # keep 6 monthlies and move the remaining into yearlies
            for monthly in monthlies[:-6]:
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
    log.debug(f'moving archive {from_archive} to {to_archive} in {target.name}')
    old_archive = target.get_dir(from_archive)
    for file in target.all_files_below([old_archive]):
        file_relative_path = os.path.relpath(file.path, from_archive)
        src = os.path.join(target.root, file.path)
        dst = os.path.join(target.root, to_archive, file_relative_path)
        if not dry_run:
            if os.path.isdir(dst):
                shutil.rmtree(dst)
            elif os.path.exists(dst):
                os.remove(dst)
            create_path_for_file(
                target, file.path, source_tree=target,
                target_archive_prefix=to_archive, source_archive_prefix=from_archive, dry_run=dry_run
            )
            shutil.move(src, dst)
            target.move_file(file, os.path.join(to_archive, file_relative_path))
