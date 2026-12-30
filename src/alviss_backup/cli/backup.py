import sys
from enum import StrEnum
from typing import Annotated

import typer

import alviss_backup.backup
from alviss_backup.logging import log
from alviss_backup.state import BackupState, BackupTarget, FileNode, init_state, save_state

from ._app import app, common_arg_excludes, common_arg_root, common_arg_state_file
from ._locks import Locks


class BundleSort(StrEnum):
    sorted_by_age_asc = "sorted_by_age_asc"
    sorted_by_age_desc = "sorted_by_age_desc"


@app.command()
def backup(
    ctx: typer.Context,
    state_file: common_arg_state_file,
    root: common_arg_root = None,
    excludes: common_arg_excludes = None,
    magic_files: Annotated[
        list[str] | None,
        typer.Option(
            "--magic-file",
            show_default=False,
            help="Magic files that must exist in source. "
            "The list is stored in the state and could omitted on subsequent runs.",
        ),
    ] = None,
    archive: Annotated[bool, typer.Option()] = False,
    archive_excludes: Annotated[
        list[str] | None,
        typer.Option(
            "--archive-exclude",
            show_default=False,
            help="Regex exclusions from archiving. matches will be deleted instead of archived!",
        ),
    ] = None,
    bundle_depth: Annotated[
        int | None,
        typer.Option(
            "--bundle-depth",
            show_default=False,
            help="Bundle files at given depth on same target disk. "
            "Changed files inside a bundle may be stored on different disks anyway. "
            "[default: disabled]",
        ),
    ] = None,
    bundle_sort: Annotated[BundleSort | None, typer.Option(help="Only relevant in combination with --bundle-depth.")] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run")] = False,
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            help="Proceed even if the source is empty or more than 25% of the files or bytes on the targets "
            "are missing in the source.",
        ),
    ] = False,
):
    locks = ctx.with_resource(Locks())
    if not dry_run:
        locks.add_state_file(state_file)
    state = init_state(state_file, root)
    if magic_files:
        state.magic_files = magic_files
    if not state.targets:
        raise ValueError(f"No targets configured for {state.tree.root}")
    # not skippable with --force, an overlap is never intended
    if not alviss_backup.backup.check_overlaps(state.targets, state.tree.root):
        log.error('nothing was changed. Fix the target paths using "init"')
        raise typer.Exit(1)
    if not dry_run:
        locks.add_source(state.tree.root)
        locks.add_targets(state.targets)
    # targets which were never scanned only hold foreign files, do not count those as removals
    scanned_targets = [target for target in state.targets if target.all_files()]
    state.refresh(excludes)
    if not force and not alviss_backup.backup.check_removals(scanned_targets, state.tree):
        log.error('nothing was changed. Review with "--dry-run --force -v", proceed with "--force"')
        raise typer.Exit(1)
    if not dry_run:
        save_state(state, state_file)
    # read-only directories can not be modified, their original permissions are applied after the last modification
    with alviss_backup.backup.restore_directory_permissions(state.targets):
        alviss_backup.backup.remove_incomplete_copies(state.targets, dry_run)
        # old versions have to be archived or removed before moved files take their place
        alviss_backup.backup.verify_moves(state.targets, state.tree)
        # do not remove old versions if the new ones are not accessible anymore
        state.check_still_available()
        alviss_backup.backup.stage_moves(state.targets, state.tree, dry_run)
        if archive:
            alviss_backup.backup.archive_old_files(state.targets, archive_excludes, dry_run)
        else:
            alviss_backup.backup.clean_old_files(state.targets, dry_run)
        alviss_backup.backup.complete_moves(state.targets, state.tree, dry_run)
        alviss_backup.backup.clean_obsolete_dirs(state.targets, dry_run)
        alviss_backup.backup.sync_pending_directory_times(state.targets, dry_run)
        alviss_backup.backup.sync_permissions(state.targets, state.tree, dry_run)
        bundles: list[alviss_backup.backup.BackupBundle]
        # create bundles
        if bundle_depth is None:
            not_backed_up = list(filter(lambda file: file.state == BackupState.NOT_BACKED_UP, state.tree.all_files()))
            bundles = [alviss_backup.backup.BackupBundle(f.path, [f]) for f in not_backed_up]
        else:
            _bundles: alviss_backup.backup.BackupBundles = alviss_backup.backup.BackupBundles.from_tree(
                state.tree, bundle_depth
            )
            if bundle_sort is not None:
                bundles = _bundles.sorted_by_age_asc()
                if bundle_sort == BundleSort.sorted_by_age_asc:
                    # already sorted ascending
                    pass
                elif bundle_sort == BundleSort.sorted_by_age_desc:
                    bundles.reverse()
            else:
                bundles = _bundles.all()
        files_for_targets: list[tuple[BackupTarget, list[FileNode]]] = alviss_backup.backup.plan_bundles(
            state.targets, bundles
        )
        failed: list[str] = alviss_backup.backup.backup(files_for_targets, state.tree, state.check_still_available, dry_run)
        alviss_backup.backup.sync_directory_times_from_source(state.targets, state.tree, dry_run)
        alviss_backup.backup.sync_pending_directory_times(state.targets, dry_run)
    is_complete = not failed and not bundles
    if not dry_run:
        state.update_last_complete_backup(is_complete)
        save_state(state, state_file)
    state.status()
    if failed:
        log.error(f"{len(failed)} files could not be backed up:\n" + "\n".join(failed))
    if not is_complete:
        # not everything could be backed up
        sys.exit(1)
