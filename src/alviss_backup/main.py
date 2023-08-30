import logging
import os
import sys
from enum import Enum
from pathlib import Path
from shutil import disk_usage
from typing import List, Optional, Tuple

import pidfile
import typer
from typing_extensions import Annotated

import alviss_backup.backup
from alviss_backup.state import State, BackupTarget, BackupState, save_state
from alviss_backup.util import format_size
from alviss_backup.logging import log

APP_NAME = "alviss-backup"
app = typer.Typer(name=APP_NAME, no_args_is_help=True)

option_state_file = Annotated[Path, typer.Argument(
    exists=False, file_okay=True, dir_okay=False, writable=True, readable=True, resolve_path=True
)]
option_root = Annotated[Path, typer.Option(
    exists=True, file_okay=False, dir_okay=True, writable=True, readable=True, resolve_path=True
)]
option_excludes = Annotated[Optional[List[str]], typer.Option(
    "--exclude",
    show_default=False,
    help='Regex exclusions from backup. Matches will be ignored during backup!'
)]


class BundleSort(str, Enum):
    sorted_by_age_asc = "sorted_by_age_asc"
    sorted_by_age_desc = "sorted_by_age_desc"


def init_state(state_file: Path, root: Optional[Path] = None) -> State:
    if not state_file:
        raise Exception("No state file specified")
    state = State.init(state_file, root)
    return state


@app.callback()
def common(
    verbose: Annotated[Optional[bool], typer.Option("--verbose", "-v")] = False,
    quiet: Annotated[Optional[bool], typer.Option("--quiet", "-q")] = False,
):
    if verbose:
        log.setLevel(logging.DEBUG)
    elif quiet:
        log.setLevel(logging.WARN)
    else:
        log.setLevel(logging.INFO)


@app.command()
def status(
    state_file: option_state_file,
):
    state = init_state(state_file)
    old_loglevel = log.level
    log.setLevel(logging.INFO)
    state.status()
    log.setLevel(old_loglevel)


@app.command()
def refresh(
    state_file: option_state_file,
    excludes: option_excludes = None,
):
    state = init_state(state_file)
    state.refresh(excludes)
    save_state(state, state_file)
    state.status()


@app.command()
def backup(
    state_file: option_state_file,
    root: option_root = None,
    excludes: option_excludes = None,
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
        raise Exception("No targets configured for {}".format(state.tree.root))
    state.refresh(excludes)
    if not dry_run:
        save_state(state, state_file)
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
            print('not sorting bundles!')
            bundles = bundles.all()
    files_for_targets: List[Tuple[BackupTarget, List[FileNode]]] = alviss_backup.backup.plan_bundles(state.targets, bundles)
    alviss_backup.backup.backup(files_for_targets, state.tree, dry_run)
    alviss_backup.backup.sync_directory_times_from_source(state.targets, state.tree, dry_run)
    alviss_backup.backup.sync_pending_directory_times(state.targets, dry_run)
    if not dry_run:
        save_state(state, state_file)
    state.status()


@app.command()
def add_targets(
    state_file: option_state_file,
    root: option_root = None,
):
    state = init_state(state_file, root)
    added = 0
    while True:
        print('Enter target name, leave empty to finish:')
        name = input()
        if not name:
            break
        path: Optional[str] = None
        while not path:
            print(f'Enter path to new target "{name}":')
            path = input()
            if not os.path.isdir(path):
                print(f'Invalid path: "{path}"')
                path = None
                continue
            path = os.path.abspath(path)
            common_path = os.path.commonpath([state.tree.root, path])
            if common_path == state.tree.root or common_path == path:
                print(f'Source and target path overlaps at: "{common_path}"', file=sys.stderr)
                path = None
                continue
            for target in state.targets:
                common_path = os.path.commonpath([target.root, path])
                if common_path == target.root or common_path == path:
                    print(f'Existing target path overlaps at: "{common_path}"', file=sys.stderr)
                    path = None
                    break
        total, used, free = disk_usage(path)
        target = BackupTarget(name, path, free, [])
        target.touch_state_file()  # this will mark it available
        state.targets.append(target)
        added += 1
        print(f'Added target {name} in "{path}" with {format_size(free)} free space')
    if added == 0:
        print(f'no targets added')
        return
    save_state(state, state_file)
    print(f'added {added} targets')


def cli():
    try:
        app_dir = typer.get_app_dir(APP_NAME)
        if not os.path.isdir(app_dir):
            os.makedirs(app_dir, mode=0o700)
        pid = os.path.join(app_dir, "lock.pid")
        with pidfile.PIDFile(pid):
            app()
    except pidfile.AlreadyRunningError:
        print('Already running.')


if __name__ == '__main__':
    cli()
