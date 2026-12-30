import json
import logging
import os
import sys
import time
from contextlib import suppress
from pathlib import Path

from alviss_backup.constants import state_staging_suffix, target_state_file
from alviss_backup.util import flush_drive_cache

from .state import State
from .tree import Tree, TreeNode

log = logging.getLogger("rich")

# seconds to wait for other processes which are reading the state file
replace_timeout = 30


def init_state(state_file: Path, root: Path | None = None, create: bool = False) -> State:
    if not state_file:
        raise ValueError("No state file specified")
    state = State.init(state_file, root, create)
    return state


def to_json(obj) -> str:
    return json.dumps(obj, indent=4, cls=StateEncoder)


def save_state(state: State, state_file_path: Path):
    state_encoded = json.dumps(state, indent=None, cls=StateEncoder)
    state_file = f"{state_file_path.absolute()}"
    log.info(f"saving state file {state_file}")
    _atomic_write(state_file, state_encoded)
    for target in state.targets:
        if not target.is_available():
            continue
        log.info(f"saving target state file {os.path.join(target.root, target_state_file)}")
        _atomic_write(target.absolute(target_state_file), state_encoded)


def _atomic_write(path: str, content: str):
    # always the same name, so that a leftover of a killed process does not stay. The locks prevent concurrent writes
    temporary_path = path + state_staging_suffix
    with suppress(FileNotFoundError):
        os.unlink(temporary_path)
    try:
        with open(temporary_path, "x", encoding="utf-8", opener=_open_private) as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        flush_drive_cache(temporary_path)
        _replace(temporary_path, path)
    except BaseException:
        with suppress(FileNotFoundError):
            os.unlink(temporary_path)
        raise


def _open_private(path: str, flags: int) -> int:
    return os.open(path, flags, 0o600)


def _replace(src: str, dst: str):
    """Like os.replace, but waits on windows, which does not replace files while another process reads them."""
    deadline = time.monotonic() + replace_timeout
    while True:
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if sys.platform != "win32" or time.monotonic() > deadline:
                raise
            time.sleep(0.1)


class StateEncoder(json.JSONEncoder):
    transient = ("dirs_pending_mtime", "dirs_pending_mode", "skipped", "junctions", "device")

    def default(self, o):
        if isinstance(o, State):
            # the nodes of the source are scanned again by each backup
            return {"@type": o.__class__.__name__, **o.__dict__, "tree": Tree(o.tree.root, [])}
        if isinstance(o, Tree):
            return {k: v for k, v in o.__dict__.items() if k not in self.transient}
        if isinstance(o, TreeNode):
            return o.__dict__
        return json.JSONEncoder.default(self, o)
