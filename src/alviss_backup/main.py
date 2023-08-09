import logging
import os.path
import sys
from pathlib import Path
from shutil import disk_usage
from typing import List, Optional

import typer
import difflib
from pprint import pprint
from typing_extensions import Annotated
from enum import Enum

import alviss_backup.backup
from alviss_backup.state import State, BackupTarget, BackupState, to_json, save_state
from alviss_backup.util import format_size

app = typer.Typer(no_args_is_help=True)


class BundleSort(str, Enum):
    sorted_by_age_asc = "sorted_by_age_asc"
    sorted_by_age_desc = "sorted_by_age_desc"


# log lower levels to stdout
stdout_handler = logging.StreamHandler(stream=sys.stdout)
stdout_handler.addFilter(lambda rec: rec.levelno <= logging.INFO)
# log higher levels to stderr (red)
stderr_handler = logging.StreamHandler(stream=sys.stderr)
stderr_handler.addFilter(lambda rec: rec.levelno > logging.INFO)
logging.basicConfig(format='%(asctime)s %(levelname)s %(message)s', level=logging.DEBUG,
                    handlers=[stdout_handler, stderr_handler])


def init_state(root: Path) -> State:
    if not root:
        raise Exception("No root path specified")
    state = State.init(f'{root.absolute()}')
    save_state(state)
    return state


@app.command()
def status(
    root: Annotated[Path, typer.Argument(
        exists=True, file_okay=False, dir_okay=True, writable=True, readable=True, resolve_path=True
    )],
):
    state = init_state(root)
    state.status()


@app.command()
def refresh(
    root: Annotated[Path, typer.Argument(
        exists=True, file_okay=False, dir_okay=True, writable=True, readable=True, resolve_path=True
    )],
    excludes: Annotated[Optional[List[str]], typer.Option(
        "--exclude",
        show_default=False,
        help='Regex exclusions from backup. Matches will be ignored during backup!'
    )] = None,
):
    state = init_state(root)
    state.refresh(excludes)
    save_state(state)
    state.status()


@app.command()
def backup(
    root: Annotated[Path, typer.Argument(
        exists=True, file_okay=False, dir_okay=True, writable=True, readable=True, resolve_path=True
    )],
    excludes: Annotated[Optional[List[str]], typer.Option(
        "--exclude",
        show_default=False,
        help='Regex exclusions from backup. Matches will be ignored during backup!'
    )] = None,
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
    state = init_state(root)
    if magic_files:
        state.magic_files = magic_files
    if not state.targets:
        raise Exception("No targets configured for {}".format(state.tree.root))
    state.refresh(excludes)
    save_state(state)
    if archive:
        alviss_backup.backup.archive_old_files(state.targets, archive_excludes, dry_run)
    else:
        alviss_backup.backup.clean_old_files(state.targets, dry_run)
    alviss_backup.backup.clean_obsolete_dirs(state.targets, dry_run)
    alviss_backup.backup.sync_permissions(state.targets, state.tree, dry_run)
    bundles: List[alviss_backup.backup.BackupBundle]
    if bundle_depth is None:
        not_backed_up = list(filter(lambda file: file.state == BackupState.NOT_BACKED_UP, state.tree.all_files()))
        bundles = list(map(
            lambda f: alviss_backup.backup.BackupBundle(f.path, [f]),
            not_backed_up
        ))
    else:
        # create bundles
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
    alviss_backup.backup.backup_bundles(state.targets, bundles, state.tree, dry_run)
    alviss_backup.backup.sync_directory_times(state.targets, state.tree, dry_run)
    save_state(state)
    state.status()


@app.command()
def add_targets(
    root: Annotated[Path, typer.Argument(
        exists=True, file_okay=False, dir_okay=True, writable=True, readable=True, resolve_path=True
    )],
):
    state = init_state(root)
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
    save_state(state)
    print(f'added {added} targets')


if __name__ == '__main__':
    app()
