import sys
from pathlib import Path
from shutil import disk_usage
from typing import Annotated

import typer
from pydantic import AfterValidator, Field

from alviss_backup.constants import archive_directory, state_staging_suffix, target_id_file, target_state_file
from alviss_backup.logging import log
from alviss_backup.state import BackupState, BackupTarget, State, Tree, init_state, save_state
from alviss_backup.util import PathValidator, format_size, paths_overlap

from ._app import app, common_arg_root, common_arg_state_file
from ._locks import Locks


def add_target(state: State, state_file: Path, locks: Locks):
    target = BackupTarget("", "", 0, [])
    configure_target(target, state.tree.root, state.targets)
    locks.add_target(target)
    target.touch_state_file()  # this will mark it available
    state.targets.append(target)
    save_state(state, state_file)
    print(f'Added target {target.name} in "{target.root}" with {format_size(target.size)} space')
    root_action(state, state_file, locks)


def remove_target(state: State, state_file: Path, locks: Locks):
    target_count: int = len(state.targets)
    print(" 0 Cancel / Abort")
    for index, target in enumerate(state.targets):
        print(f" {index + 1} {target.name}")
    print("Warning: the state of the removed target will be lost!", file=sys.stderr)
    selected: int = typer.prompt(
        "Select target to remove", "", show_choices=True, type=Annotated[int, Field(ge=0, le=target_count)]
    )
    if selected != 0:
        index = int(selected) - 1
        if any(f.state in (BackupState.BACKED_UP, BackupState.MOVED) for f in state.targets[index].all_files()):
            state.forget_complete_backup()  # its files are not backed up anymore
        state.targets.pop(index)
        save_state(state, state_file)
    root_action(state, state_file, locks)


def modify_target(state: State, state_file: Path, locks: Locks):
    target_count: int = len(state.targets)
    for index, target in enumerate(state.targets):
        print(f" {index + 1} {target.name}")
    selected: int = typer.prompt(
        "Select target to modify", "", show_choices=True, type=Annotated[int, Field(ge=1, le=target_count)]
    )
    target = state.targets[selected - 1]
    other_targets: list[BackupTarget] = list(filter(lambda t: t.name != target.name, state.targets))
    old_root, old_id = target.root, target.id
    configure_target(target, state.tree.root, other_targets)
    if target.root != old_root:
        locks.add_target(target)
        target.touch_state_file()  # write state and id file to the new location
    if target.id != old_id:
        state.forget_complete_backup()  # the files on the previous disk do not count as backed up anymore
    save_state(state, state_file)
    root_action(state, state_file, locks)


def configure_target(target: BackupTarget, backup_root: str, other_targets: list[BackupTarget]):
    name: str = typer.prompt("Target name", default=target.name or None, type=str)
    for other_target in other_targets:
        if name == other_target.name:
            print(f'Name is already used for target at: "{other_target.root}"', file=sys.stderr)
            configure_target(target, backup_root, other_targets)
            return
    target.name = name
    path: str = str(
        typer.prompt(
            "Target path",
            default=target.root or None,  # an empty path would be the current directory
            type=Annotated[
                Path,
                AfterValidator(
                    PathValidator(
                        exists=True, file_okay=False, dir_okay=True, writable=True, readable=True, resolve_path=True
                    ).validate
                ),
            ],
        )
    )
    if paths_overlap(backup_root, path):
        print(f'Source and target path overlap: "{backup_root}" and "{path}"', file=sys.stderr)
        configure_target(target, backup_root, other_targets)
        return
    for other_target in other_targets:
        if paths_overlap(other_target.root, path):
            print(f'Existing target path overlap: "{other_target.root}" and "{path}"', file=sys.stderr)
            configure_target(target, backup_root, other_targets)
            return
    is_new_path = path != target.root
    existing_id = BackupTarget.read_id(path)
    if is_new_path and existing_id:
        for other_target in other_targets:
            if existing_id == other_target.id:
                print(
                    f'This disk is already used for target {other_target.name}, configured at "{other_target.root}". '
                    f"Modify that target if its path has changed",
                    file=sys.stderr,
                )
                configure_target(target, backup_root, other_targets)
                return
    print(f"Calculating total size of {path}")
    _total, _used, free = disk_usage(path)
    existing_files = Tree(path, [])
    existing_files.refresh(may_skip=warn_unreadable_directory, follow_junctions=False)
    for junction in sorted(existing_files.junctions):
        log.warning(f'not following junction "{junction}" in the target, "backup" aborts if it is in the way')
    if is_new_path and existing_id == target.id:
        target.root = path  # the same disk at another path
    elif is_new_path:
        if not confirm_existing_content(existing_files):
            configure_target(target, backup_root, other_targets)
            return
        if target.root:
            print(f'Files on the previous disk at "{target.root}" do not count as backed up anymore', file=sys.stderr)
        target.replace_disk(path)
    max_calculated_size = free + existing_files.calculate_actual_disk_used()
    print(f"Detected {max_calculated_size}B ({format_size(max_calculated_size)}) usable space")
    size_preset = max_calculated_size
    if target.size and target.size > 0:
        size_preset = min(target.size, max_calculated_size)
    while (size := typer.prompt("Override target size", default=size_preset, type=int)) > max_calculated_size:
        print(
            f"Entered value of {format_size(size)} exceeds "
            f"calculated available space of {format_size(max_calculated_size)}!",
            file=sys.stderr,
        )
    target.size = size


def warn_unreadable_directory(path: str) -> bool:
    log.warning(f'cannot read directory "{path}" in the target, "backup" will abort unless it matches --exclude')
    return True


def confirm_existing_content(existing_files: Tree) -> bool:
    """Returns False if the user does not want to use a directory which already contains something."""
    needs_confirmation = False
    if BackupTarget.is_target_directory(existing_files.root):
        needs_confirmation = True
        log.warning(
            "this is already a target of another state file, or was removed from this one. That state file will treat "
            "the target as offline from now on, and the copy of it which is stored here will be overwritten."
        )
    if warn_about_existing_files(existing_files):
        needs_confirmation = True
    return not needs_confirmation or typer.confirm(f'Use "{existing_files.root}" as target anyway?', default=False)


def warn_about_existing_files(existing_files: Tree) -> bool:
    """Returns whether there are any."""
    own_files = (target_state_file, target_state_file + state_staging_suffix, target_id_file)
    files = [
        file
        for file in existing_files.all_files()
        if file.path not in own_files and not BackupTarget.is_archive_path(file.path)
    ]
    if not files:
        return False
    log.warning(
        f"target already contains {len(files)} files ({format_size(sum(f.size for f in files))}).\n"
        f'Files not matching the source will be PERMANENTLY DELETED by "backup" without --archive '
        f'(or if matched by --archive-exclude). With --archive they are moved to "{archive_directory}".'
    )
    return True


def root_action(state: State, state_file: Path, locks: Locks):
    print(f"There are currently {len(state.targets)} backup targets")
    print(" 1 Add new target")
    print(" 2 Modify target")
    print(" 3 Remove target")
    print(" 4 Finish / Exit")
    action: int = typer.prompt("What would you like to do?", "4", show_choices=True, type=Annotated[int, Field(ge=1, le=4)])
    if action == 1:
        add_target(state, state_file, locks)
    elif action == 2:
        modify_target(state, state_file, locks)
    elif action == 3:
        remove_target(state, state_file, locks)


@app.command()
def init(
    ctx: typer.Context,
    state_file: common_arg_state_file,
    root: common_arg_root = None,
):
    locks = ctx.with_resource(Locks())
    locks.add_state_file(state_file)
    state: State = init_state(state_file, root, create=True)
    locks.add_targets(state.targets)
    if not state.targets:
        add_target(state, state_file, locks)
    else:
        root_action(state, state_file, locks)
