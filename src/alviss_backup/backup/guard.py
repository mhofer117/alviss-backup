import logging
from typing import List

from alviss_backup.state import Tree, BackupState, BackupTarget
from alviss_backup.util import format_size, paths_overlap

log = logging.getLogger("rich")

max_removal_ratio = 0.25


def check_overlaps(targets: List[BackupTarget], source_root: str) -> bool:
    """Returns False if a target overlaps with the source or another target, which would destroy files."""
    valid = True
    for index, target in enumerate(targets):
        if paths_overlap(source_root, target.root):
            log.error(f'target {target.name} at {target.root} overlaps with the source {source_root}')
            valid = False
        for other in targets[index + 1:]:
            if paths_overlap(target.root, other.root):
                log.error(f'targets {target.name} at {target.root} and {other.name} at {other.root} overlap')
                valid = False
    return valid


def check_removals(targets: List[BackupTarget], source_tree: Tree) -> bool:
    """Returns False if the source looks broken, e.g. because it is not mounted."""
    if all(file.state == BackupState.IGNORE for file in source_tree.all_files()):
        log.error(f'source is empty: {source_tree.root}')
        return False
    backed_up = []
    for target in targets:
        if target.is_available():
            backed_up += target.get_backed_up() + target.get_moved() + target.get_obsolete()
    # changed files still exist in the source and are replaced, only missing files count as removed
    removed = [f for f in backed_up if f.state == BackupState.OBSOLETE and not source_tree.get_file(f.path)]
    total_size = sum(f.size for f in backed_up)
    removed_size = sum(f.size for f in removed)
    if len(removed) > len(backed_up) * max_removal_ratio or removed_size > total_size * max_removal_ratio:
        log.error(
            f'{len(removed)}/{len(backed_up)} files ({format_size(removed_size)}/{format_size(total_size)}) '
            f'on the targets are missing in the source {source_tree.root}'
        )
        return False
    return True
