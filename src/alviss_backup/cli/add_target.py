import os
import sys
from shutil import disk_usage
from typing import Optional

from alviss_backup.state import BackupTarget, save_state, init_state
from alviss_backup.util import format_size
from ._app import app, common_arg_state_file, common_arg_root


@app.command()
def add_target(
    state_file: common_arg_state_file,
    root: common_arg_root = None,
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
