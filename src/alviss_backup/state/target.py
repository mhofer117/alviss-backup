import logging
import os
import posixpath
import re
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import PurePosixPath

from alviss_backup.constants import archive_directory, target_id_file, target_state_file
from alviss_backup.util import disk_block_size, size_on_disk

from .tree import BackupState, FileNode, Tree, TreeNode

log = logging.getLogger("rich")


class BackupTarget(Tree):
    def __init__(
        self,
        name: str,
        root: str,
        size: int,
        nodes: list[TreeNode],
        reserved_size: int = 0,
        used_size: int = 0,
        block_size: int = 0,
        _id: str | None = None,
    ):
        super().__init__(root, nodes)
        self.id: str = uuid.uuid4().hex if _id is None else _id
        self.name: str = name
        self.size: int = size
        self.used_size: int = used_size
        self.reserved_size: int = reserved_size
        self.block_size: int = block_size
        if self.is_available():
            self.block_size = disk_block_size(self.absolute(target_state_file))
        # transient, excluded from the serialized state by StateEncoder
        self.dirs_pending_mtime: set[str] = set()
        # directories which are temporarily writable during a run and get their permissions applied at the end
        self.dirs_pending_mode: dict[str, int] = {}

    def _remove(self, node: TreeNode):
        del self._nodes[node.path]

    def is_available(self) -> bool:
        return self._check_identity()

    def _check_identity(self) -> bool:
        if not os.path.exists(self.absolute(target_state_file)):
            return False
        if self.id and BackupTarget.read_id(self.absolute("")) == self.id:
            return True
        log.warning(f"target {self.name} at {self.root} has a different identity, treating as offline")
        return False

    @staticmethod
    def read_id(root: str) -> str | None:
        """The id of the target which is stored in the directory, None if there is none or it is not readable."""
        try:
            with open(os.path.join(root, target_id_file), encoding="utf-8") as f:
                return f.read().strip() or None
        except (OSError, UnicodeDecodeError):
            return None

    @staticmethod
    def is_target_directory(root: str) -> bool:
        """Whether the directory was already set up as a target, even if its id is damaged."""
        return any(os.path.lexists(os.path.join(root, name)) for name in (target_state_file, target_id_file))

    @staticmethod
    def is_archive_path(path: str) -> bool:
        """Whether a node path is the archive directory or inside it, other names may start with the same characters."""
        return path == archive_directory or path.startswith(archive_directory + "/")

    @staticmethod
    def split_archive_path(path: str) -> tuple[str, str] | None:
        """The day, month or year of an archive and the original path of a file in it. None for all other files."""
        parts = path.split("/", 2)
        if len(parts) != 3 or parts[0] != archive_directory or not re.fullmatch(r"\d{4}(-\d\d){0,2}", parts[1], re.ASCII):
            return None
        return parts[1], parts[2]

    @staticmethod
    def archived_removal_time(node: FileNode) -> datetime | None:
        """The latest possible local time at which an archived file was removed. None if it is not part of an archive."""
        archived = BackupTarget.split_archive_path(node.path)
        end_of_period = _end_of_period(archived[0]) if archived else None
        if not end_of_period:
            return None
        # not known if the file was archived by an older version or found on the target by a scan
        return datetime.fromtimestamp(node.removed_at) if node.removed_at else end_of_period

    def replace_disk(self, root: str):
        """Continues the target on another disk. Nothing is known about its content until it is scanned."""
        self.id = uuid.uuid4().hex  # the previous disk keeps its id
        self.root = root
        self._nodes = {}
        self.used_size = 0

    def touch_state_file(self):
        with open(self.absolute(target_state_file), "a", encoding="utf-8") as _f:
            # file has been touched by open call. Existing content is kept until the next save replaces it
            pass
        BackupTarget._write_id_file(self.absolute(""), self.id)

    def refresh(self, may_skip: Callable[[str], bool] = lambda path: False):  # type: ignore[override] # fixed options
        if not self.is_available():
            log.info(f"target is offline: {self.name} at {self.root}")
            return
        log.info(f"loading file tree from target {self.name} at {self.root}")
        new_nodes: Tree = Tree(self.root, [])
        # content behind a junction is outside of the target, it must never be modified
        new_nodes.refresh(may_skip, follow_junctions=False)
        if not self.is_available():
            # the scan may have found an empty mount point, the files on the disk must not be taken as deleted
            log.warning(f"target went offline while it was scanned: {self.name} at {self.root}")
            return
        self.skipped = new_nodes.skipped
        self.junctions = new_nodes.junctions
        for old_node in self.all():
            if not new_nodes.get(old_node.path):
                self._remove(old_node)
        for new_node in new_nodes.all():
            existing = self.get(new_node.path)
            if isinstance(existing, FileNode) and isinstance(new_node, FileNode):
                # preserve state, removed_at, moved_to for existing file nodes
                # do not check equality here, it is checked separately in state.update_states
                new_node.state = existing.state
                # a killed backup may have replaced an archived file by a newer version, which was removed later
                if not BackupTarget.is_archive_path(new_node.path) or new_node.size_mtime_equals(existing):
                    new_node.removed_at = existing.removed_at
                new_node.moved_to = existing.moved_to
            if existing:
                self._remove(existing)
            self._add(new_node)
        self.used_size = self.calculate_actual_disk_used()

    def add_node(self, node: TreeNode):
        parent = self.parent(node.path)
        if not parent:
            raise ValueError(f"File in target without parent directory: {node.path}")
        if self.get(node.path):
            raise ValueError(f"File already exists in target: {node.path}")
        parent.children.append(posixpath.basename(node.path))
        # mark directory so mtime will be re-set after copy operations finished
        self.dirs_pending_mtime.add(parent.path)
        absolute_path = self.absolute(node.path)
        os_stat = os.stat(absolute_path, follow_symlinks=False)
        node.size_on_disk = size_on_disk(absolute_path, os_stat)
        self.used_size += node.get_size_on_disk()
        self._add(node)

    def remove_node(self, node: TreeNode):
        parent = self.parent(node.path)
        if not parent:
            raise ValueError(f"File in target without parent directory: {node.path}")
        basename = posixpath.basename(node.path)
        if basename in parent.children:
            parent.children.remove(basename)
        # mark directory so mtime will be re-set after copy operations finished
        self.dirs_pending_mtime.add(parent.path)
        self.used_size -= node.get_size_on_disk()
        self._remove(node)

    def move_file(self, file: FileNode, new_path: str, replace: bool = True):
        self.remove_node(file)
        existing = self.get(new_path)
        if existing and replace:
            self.remove_node(existing)
        elif existing:
            raise ValueError(f"Move to existing file: {new_path}")
        file.path = new_path
        file.depth = len(PurePosixPath(new_path).parents) - 1
        self.add_node(file)

    def paths_with_backed_up_files(self) -> set[str]:
        """Paths of all BACKED_UP files and of all their ancestor directories."""
        paths: set[str] = set()
        for file in self.all_files():
            if file.state != BackupState.BACKED_UP:
                continue
            path = file.path
            while path not in paths:
                paths.add(path)
                if path == "":
                    break
                path = posixpath.dirname(path)
        return paths

    def get_backed_up(self) -> list[FileNode]:
        return list(filter(lambda node: node.state == BackupState.BACKED_UP, self.all_files()))

    def get_moved(self) -> list[FileNode]:
        return list(filter(lambda node: node.state == BackupState.MOVED, self.all_files()))

    def get_archived(self) -> list[FileNode]:
        return list(filter(lambda node: node.state == BackupState.ARCHIVED, self.all_files()))

    def get_obsolete(self) -> list[FileNode]:
        return list(filter(lambda node: node.state == BackupState.OBSOLETE, self.all_files()))

    def get_ignored(self) -> list[FileNode]:
        return list(filter(lambda node: node.state == BackupState.IGNORE, self.all_files()))

    @staticmethod
    def from_json(json_dct):
        root, target_id = json_dct["root"], json_dct.get("id")
        if not target_id:
            # legacy target: adopt the disk only if it holds a state file. The id is derived from name and root, so that
            # the disk is recognized again if the state file is not saved afterwards, e.g. by the "status" command
            target_id = ""
            if os.path.exists(os.path.join(root, target_state_file)):
                legacy_id = uuid.uuid5(uuid.NAMESPACE_OID, f"{json_dct['name']}:{root}").hex
                if os.path.exists(os.path.join(root, target_id_file)):
                    target_id = legacy_id
                else:
                    log.info(f"assigning id to legacy target {json_dct['name']} at {root}")
                    try:
                        BackupTarget._write_id_file(root, legacy_id)
                        target_id = legacy_id
                    except OSError as error:
                        log.warning(f"could not write id file to target {json_dct['name']} at {root}: {error}")
        nodes: list[TreeNode] = []
        for node in json_dct["_nodes"].values():
            nodes.append(TreeNode.from_json(node))
        return BackupTarget(
            json_dct["name"],
            root,
            json_dct["size"],
            nodes,
            json_dct.get("reserved_size", 0),
            json_dct.get("used_size", 0),
            json_dct.get("block_size", 0),
            target_id,
        )

    @staticmethod
    def _write_id_file(root: str, target_id: str):
        with open(os.path.join(root, target_id_file), "w", encoding="utf-8") as f:
            f.write(target_id)


def _end_of_period(archive: str) -> datetime | None:
    """The end of the day, month or year of an archive. Its files were removed at some time before."""
    numbers = [int(number) for number in archive.split("-")]
    try:
        if len(numbers) == 3:
            return datetime(numbers[0], numbers[1], numbers[2]) + timedelta(days=1)
        if len(numbers) == 2:
            return (datetime(numbers[0], numbers[1], 1) + timedelta(days=31)).replace(day=1)
        return datetime(numbers[0] + 1, 1, 1)
    except (ValueError, OverflowError):
        return None
