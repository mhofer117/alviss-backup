from enum import Enum
from typing import List, Optional, Tuple

import typer
from typing_extensions import Annotated

import alviss_backup.backup
from alviss_backup.state import BackupTarget, BackupState, save_state, \
    init_state
from ._app import app, common_arg_state_file, common_arg_root, \
    common_arg_excludes


class BundleSort(str, Enum):
    sorted_by_age_asc = "sorted_by_age_asc"
    sorted_by_age_desc = "sorted_by_age_desc"


@app.command()
def backup(
    state_file: common_arg_state_file,
    root: common_arg_root = None,
    excludes: common_arg_excludes = None,
    magic_files: Annotated[Optional[List[str]], typer.Option(
        "--magic-file",
        show_default=False,
        help='Magic files that must exist in source. The list is stored in the state and could omitted on subsequent runs.'
    )] = None,
    archive: Annotated[bool, typer.Option()] = False,
    archive_excludes: Annotated[Optional[List[str]], typer.Option(
        "--archive-exclude",
        show_default=False,
        help='Regex exclusions from archiving. matches will be deleted instead of archived!'
    )] = None,
    bundle_depth: Annotated[Optional[int], typer.Option(
        "--bundle-depth",
        show_default=False,
        help='Bundle files at given depth on same target disk. '
             'Changed files inside a bundle may be stored on different disks anyway. '
             '[default: disabled]'
    )] = None,
    bundle_sort: Annotated[Optional[BundleSort], typer.Option(
        help='Only relevant in combination with --bundle-depth.'
    )] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
):
    state = init_state(state_file, root)
    if magic_files:
        state.magic_files = magic_files
    if not state.targets:
        raise Exception(f'No targets configured for {state.tree.root}')
    state.refresh(excludes)
    if not dry_run:
        save_state(state, state_file)
    alviss_backup.backup.perform_moves(state.targets, state.tree, dry_run)
    if archive:
        alviss_backup.backup.archive_old_files(state.targets, archive_excludes, dry_run)
        alviss_backup.backup.clean_obsolete_dirs(state.targets, dry_run)
        alviss_backup.backup.sync_pending_directory_times(state.targets, dry_run)
    else:
        alviss_backup.backup.clean_old_files(state.targets, dry_run)
        alviss_backup.backup.clean_obsolete_dirs(state.targets, dry_run)
    alviss_backup.backup.sync_permissions(state.targets, state.tree, dry_run)
    bundles: List[alviss_backup.backup.BackupBundle]
    # create bundles
    if bundle_depth is None:
        not_backed_up = list(filter(lambda file: file.state == BackupState.NOT_BACKED_UP, state.tree.all_files()))
        bundles = list(map(
            lambda f: alviss_backup.backup.BackupBundle(f.path, [f]),
            not_backed_up
        ))
    else:
        bundles: alviss_backup.backup.BackupBundles = alviss_backup.backup.BackupBundles.from_tree(state.tree, bundle_depth)
        if bundle_sort is not None:
            bundles = bundles.sorted_by_age_asc()
            if bundle_sort == BundleSort.sorted_by_age_asc:
                pass
            elif bundle_sort == BundleSort.sorted_by_age_desc:
                bundles.reverse()
        else:
            bundles = bundles.all()
    files_for_targets: List[Tuple[BackupTarget, List[FileNode]]] = alviss_backup.backup.plan_bundles(state.targets, bundles)
    alviss_backup.backup.backup(files_for_targets, state.tree, dry_run)
    alviss_backup.backup.sync_directory_times_from_source(state.targets, state.tree, dry_run)
    alviss_backup.backup.sync_pending_directory_times(state.targets, dry_run)
    if not dry_run:
        save_state(state, state_file)
    state.status()
    if len(bundles):
        # not everything could be backed up
        exit(1)
