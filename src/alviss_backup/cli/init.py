import sys
from pathlib import Path
from pydantic import AfterValidator, Field
from shutil import disk_usage
from typing import Annotated, List

import typer

from alviss_backup.constants import archive_directory, target_state_file, target_id_file
from alviss_backup.logging import log
from alviss_backup.state import State, BackupTarget, Tree, save_state, \
    init_state
from alviss_backup.util import format_size, paths_overlap, PathValidator
from ._app import app, common_arg_state_file, common_arg_root


def add_target(state: State, state_file: Path):
    target = BackupTarget("", "", 0, [])
    configure_target(target, state.tree.root, state.targets)
    target.touch_state_file()  # this will mark it available
    state.targets.append(target)
    save_state(state, state_file)
    print(f'Added target {target.name} in "{target.root}" with {format_size(target.size)} space')
    root_action(state, state_file)


def remove_target(state: State, state_file: Path):
    target_count: int = len(state.targets)
    print(" 0 Cancel / Abort")
    for index, target in enumerate(state.targets):
        print(f' {index + 1} {target.name}')
    print("Warning: the state of the removed target will be lost!", file=sys.stderr)
    selected: int = typer.prompt(
        "Select target to remove",
        "",
        show_choices=True,
        type=Annotated[int, Field(ge=0, le=target_count)]
    )
    if selected != 0:
        state.targets.pop(int(selected) - 1)
        save_state(state, state_file)
    root_action(state, state_file)


def modify_target(state: State, state_file: Path):
    target_count: int = len(state.targets)
    for index, target in enumerate(state.targets):
        print(f' {index + 1} {target.name}')
    selected: int = typer.prompt(
        "Select target to modify",
        "",
        show_choices=True,
        type=Annotated[int, Field(ge=1, le=target_count)]
    )
    target = state.targets[selected - 1]
    other_targets: List[BackupTarget] = list(filter(lambda t: t.name != target.name, state.targets))
    old_root = target.root
    configure_target(target, state.tree.root, other_targets)
    if target.root != old_root:
        target.touch_state_file()  # write state and id file to the new location
    save_state(state, state_file)
    root_action(state, state_file)


def configure_target(target: BackupTarget, backup_root: str, other_targets: List[BackupTarget]):
    name: str = typer.prompt("Target name", default=target.name, type=str)
    for other_target in other_targets:
        if name == other_target.name:
            print(f'Name is already used for target at: "{other_target.root}"', file=sys.stderr)
            return configure_target(target, backup_root, other_targets)
    target.name = name
    path: str = str(typer.prompt(
        "Target path",
        default=target.root,
        type=Annotated[
            Path,
            AfterValidator(PathValidator(
                exists=True, file_okay=False, dir_okay=True, writable=True, readable=True, resolve_path=True
            ).validate),
        ]
    ))
    if paths_overlap(backup_root, path):
        print(f'Source and target path overlap: "{backup_root}" and "{path}"', file=sys.stderr)
        return configure_target(target, backup_root, other_targets)
    for other_target in other_targets:
        if paths_overlap(other_target.root, path):
            print(f'Existing target path overlap: "{other_target.root}" and "{path}"', file=sys.stderr)
            return configure_target(target, backup_root, other_targets)
    previous_root = target.root
    target.root = path
    print(f'Calculating total size of {path}')
    _total, _used, free = disk_usage(path)
    existing_files = Tree(path, [])
    existing_files.refresh(may_skip=warn_unreadable_directory, follow_junctions=False)
    for junction in sorted(existing_files.junctions):
        log.warning(f'not following junction "{junction}" in the target, "backup" aborts if it is in the way')
    if path != previous_root:
        warn_about_existing_files(existing_files)
    max_calculated_size = free + existing_files.calculate_actual_disk_used()
    print(f'Detected {max_calculated_size}B ({format_size(max_calculated_size)}) usable space')
    size_preset = max_calculated_size
    if target.size and target.size > 0:
        size_preset = target.size
    size: int = typer.prompt("Override target size", default=size_preset, type=int)
    if size > max_calculated_size:
        print(
            f'Entered value of {format_size(size)} exceeds '
            f'calculated available space of {format_size(max_calculated_size)}!',
            file=sys.stderr
        )
        return configure_target(target, backup_root, other_targets)
    target.size = size


def warn_unreadable_directory(path: str) -> bool:
    log.warning(f'cannot read directory "{path}" in the target, "backup" will abort unless it matches --exclude')
    return True


def warn_about_existing_files(existing_files: Tree):
    files = [
        file for file in existing_files.all_files()
        if file.path not in (target_state_file, target_id_file) and not file.path.startswith(archive_directory)
    ]
    if not files:
        return
    log.warning(
        f'target already contains {len(files)} files ({format_size(sum(f.size for f in files))}).\n'
        f'Files not matching the source will be PERMANENTLY DELETED by "backup" without --archive '
        f'(or if matched by --archive-exclude). With --archive they are moved to "{archive_directory}".'
    )


def root_action(state: State, state_file: Path):
    print(f'There are currently {len(state.targets)} backup targets')
    print(' 1 Add new target')
    print(' 2 Modify target')
    print(' 3 Remove target')
    print(' 4 Finish / Exit')
    action: int = typer.prompt(
        "What would you like to do?",
        "4",
        show_choices=True,
        type=Annotated[int, Field(ge=1, le=4)]
    )
    if action == 1:
        add_target(state, state_file)
    elif action == 2:
        modify_target(state, state_file)
    elif action == 3:
        remove_target(state, state_file)


@app.command()
def init(
    state_file: common_arg_state_file,
    root: common_arg_root = None,
):
    state: State = init_state(state_file, root, create=True)
    if not state.targets:
        add_target(state, state_file)
    else:
        root_action(state, state_file)
