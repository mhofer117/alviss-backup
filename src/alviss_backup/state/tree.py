import logging
import math
import os
import posixpath
import stat
import sys
from collections.abc import Callable, Iterable
from enum import StrEnum

from alviss_backup.util import long_path, mtimes_equal, size_on_disk

log = logging.getLogger("rich")


class BackupState(StrEnum):
    IGNORE = "IGNORE"
    NOT_BACKED_UP = "NOT_BACKED_UP"
    BACKED_UP = "BACKED_UP"
    MOVED = "MOVED"
    OBSOLETE = "OBSOLETE"
    ARCHIVED = "ARCHIVED"


class NodeType(StrEnum):
    DIRECTORY = "DIRECTORY"
    FILE = "FILE"


class TreeNode:
    def __init__(
        self,
        _type: NodeType,
        path: str,
        *,
        depth: int,
        size: int,
        mtime: float,
        mode: int,
        uid: int | None,
        gid: int | None,
        _size_on_disk: int | None,
    ):
        self.type: NodeType = _type
        self.path: str = path  # relative to the tree root, with / on all systems, see Tree.absolute
        self.depth: int = depth
        self.size: int = size
        self.mtime: float = mtime
        self.mode: int = mode
        self.uid: int | None = uid
        self.gid: int | None = gid
        self.size_on_disk: int | None = _size_on_disk

    def get_size_on_disk(self):
        if self.size_on_disk and self.size_on_disk > 0:
            return self.size_on_disk
        return self.size

    def calculate_size_on_disk(self, block_size: int):
        if block_size and block_size > 0 and self.size > 0:
            return block_size * math.ceil(self.size * 1.0 / block_size)
        return self.size

    @staticmethod
    def from_json(json_dct: dict):
        path: str = json_dct["path"]
        depth: int = json_dct["depth"]
        size: int = json_dct["size"]
        mtime: float = json_dct["mtime"]
        mode: int = json_dct["mode"]
        uid: int | None = json_dct.get("uid")
        gid: int | None = json_dct.get("gid")
        _size_on_disk: int | None = json_dct.get("size_on_disk")
        if json_dct["type"] == NodeType.DIRECTORY:
            children: list[str] = json_dct.get("children", [])
            return DirNode(
                path,
                depth=depth,
                size=size,
                mtime=mtime,
                mode=mode,
                uid=uid,
                gid=gid,
                _size_on_disk=_size_on_disk,
                children=children,
            )
        if json_dct["type"] == NodeType.FILE:
            state: str = json_dct.get("state", BackupState.NOT_BACKED_UP)
            removed_at: float | None = json_dct.get("removed_at")
            moved_to: str | None = json_dct.get("moved_to")
            link_target: str | None = json_dct.get("link_target")
            return FileNode(
                path,
                depth=depth,
                size=size,
                mtime=mtime,
                mode=mode,
                uid=uid,
                gid=gid,
                _size_on_disk=_size_on_disk,
                state=BackupState(state),
                removed_at=removed_at,
                moved_to=moved_to,
                link_target=link_target,
            )
        raise TypeError(f"JSON dictionary {json_dct} cannot be deserialized into TreeNode")

    def equals(self, other: object):
        raise NotImplementedError(f"not implemented for {self}")

    def permissions_equal(self, other: object):
        return (
            isinstance(other, TreeNode)
            and stat.S_IMODE(self.mode) == stat.S_IMODE(other.mode)
            and self.uid == other.uid
            and self.gid == other.gid
        )


class DirNode(TreeNode):
    def __init__(
        self,
        path: str,
        *,
        depth: int,
        size: int,
        mtime: float,
        mode: int,
        uid: int | None,
        gid: int | None,
        _size_on_disk: int | None,
        children: list[str],
    ):
        self.children: list[str] = children
        TreeNode.__init__(
            self,
            NodeType.DIRECTORY,
            path,
            depth=depth,
            size=size,
            mtime=mtime,
            mode=mode,
            uid=uid,
            gid=gid,
            _size_on_disk=_size_on_disk,
        )

    def equals(self, other: object):
        return isinstance(other, DirNode) and self.path == other.path and self.children == other.children


class FileNode(TreeNode):
    def __init__(
        self,
        path: str,
        *,
        depth: int,
        size: int,
        mtime: float,
        mode: int,
        uid: int | None,
        gid: int | None,
        _size_on_disk: int | None,
        state: BackupState = BackupState.NOT_BACKED_UP,
        removed_at: float | None = None,
        moved_to: str | None = None,
        link_target: str | None = None,
    ):
        self.link_target: str | None = link_target  # only set for symlinks
        self.state: BackupState = state
        self.removed_at: float | None = removed_at
        self.moved_to: str | None = moved_to
        TreeNode.__init__(
            self,
            NodeType.FILE,
            path,
            depth=depth,
            size=size,
            mtime=mtime,
            mode=mode,
            uid=uid,
            gid=gid,
            _size_on_disk=_size_on_disk,
        )

    def equals(self, other: object):
        return isinstance(other, FileNode) and self.path == other.path and self.size_mtime_equals(other)

    def size_mtime_equals(self, other: object):
        """To be called on the file in the target, with the one in the source as argument."""
        if not isinstance(other, FileNode) or self.link_target != other.link_target:  # None for regular files
            return False
        # windows cannot set the modification time of symlinks, their target has to be enough there
        if self.link_target is not None and os.utime not in os.supports_follow_symlinks:
            return True
        return self.size == other.size and mtimes_equal(self.mtime, other.mtime)


class Tree:
    def __init__(self, root: str, nodes: list[TreeNode]):
        self.root = root
        self._nodes: dict = {}
        # ignored because they could not be read or were deleted while being read, not part of the tree
        self.skipped: set[str] = set()
        # junctions (windows) which were not followed, not part of the tree either
        self.junctions: set[str] = set()
        # the file system of the root when it was loaded from disk
        self.device: int | None = None
        self._add_all(nodes)

    def absolute(self, path: str) -> str:
        """The path on disk of a node path. Node paths must not be joined to the root in any other way."""
        root = long_path(self.root)
        # windows does not accept / in long paths
        return os.path.join(root, path.replace("/", os.sep)) if path else root

    def _add(self, node: TreeNode):
        self._nodes[node.path] = node

    def _add_all(self, nodes: list[TreeNode]):
        for node in nodes:
            self._nodes[node.path] = node

    def all(self) -> list[TreeNode]:
        nodes: list[TreeNode] = []
        for node in self._nodes.values():
            if isinstance(node, TreeNode):
                nodes.append(node)
            else:
                log.error(f"Invalid node in tree: {node}")
        return nodes

    def all_dirs(self) -> list[DirNode]:
        nodes: list[DirNode] = []
        for node in self.all():
            if isinstance(node, DirNode):
                nodes.append(node)
        return nodes

    def all_files(self) -> list[FileNode]:
        nodes: list[FileNode] = []
        for node in self.all():
            if isinstance(node, FileNode):
                nodes.append(node)
        return nodes

    def get(self, path: str) -> TreeNode | None:
        if path in self._nodes:
            return self._nodes[path]
        else:
            return None

    def get_dir(self, path: str) -> DirNode | None:
        node = self.get(path)
        if isinstance(node, DirNode):
            return node
        else:
            return None

    def get_file(self, path: str) -> FileNode | None:
        node = self.get(path)
        if isinstance(node, FileNode):
            return node
        else:
            return None

    def children(self, node: DirNode) -> list[TreeNode]:
        children: list[TreeNode] = []
        for child in node.children:
            child_found = self.get(posixpath.join(node.path, child))
            if not child_found:
                raise ValueError(f"Could not find child '{child}' in '{node.path}'")
            children.append(child_found)
        return children

    def all_files_below(self, below: Iterable[TreeNode | None]) -> list[FileNode]:
        files: list[FileNode] = []
        for node in below:
            if isinstance(node, DirNode):
                files.extend(self.all_files_below(self.children(node)))
            if isinstance(node, FileNode):
                files.append(node)
        return files

    def parent(self, path: str) -> DirNode | None:
        parent = self.get_dir(posixpath.dirname(path))
        return parent

    def refresh(
        self,
        may_skip: Callable[[str], bool] = lambda path: False,
        *,
        follow_junctions: bool = True,
        loop_roots: Iterable[str] = (),
        skip_vanished: bool = False,
    ):
        """
        Loads the tree from disk. An unreadable directory aborts, unless may_skip allows to ignore it.
        Entries which are deleted while being read abort, unless skip_vanished leaves them out.
        Junctions are followed unless this leads into a loop or into one of the loop_roots.
        With follow_junctions=False they are only collected in self.junctions.
        """
        self.device = os.stat(self.absolute("")).st_dev
        self._nodes = {}
        self.skipped = set()
        self.junctions = set()
        real_loop_roots = [os.path.realpath(long_path(root)) for root in loop_roots]

        def on_unreadable(path: str):
            if path and may_skip(path):
                self.skipped.add(path)
                return
            log.error(
                f'cannot read directory "{os.path.normpath(os.path.join(self.root, path))}", '
                f"make it accessible or exclude it with --exclude"
            )
            sys.exit(1)

        def on_vanished(path: str, error: OSError):
            if not skip_vanished:
                raise error
            log.warning(f"deleted during the scan, skipping: {os.path.normpath(os.path.join(self.root, path))}")
            # it may have been renamed and missed under its new name, so its backup must not be removed in this run
            self.skipped.add(path)

        def enter_junction(disk_path: str, path: str, parents: tuple[str, ...]) -> tuple[str, ...] | None:
            """
            parents are the real directories which contain the junctions followed to get here.
            Returns them including the one of this junction, or None if the junction must not be followed.
            """
            if not follow_junctions:
                self.junctions.add(path)
                return None
            if not os.path.exists(disk_path):
                os.lstat(disk_path)  # raises if it was deleted, otherwise it is broken
                on_unreadable(path)
                return None
            real = os.path.realpath(disk_path)
            parents = (*parents, os.path.realpath(os.path.dirname(disk_path)))
            if any(Tree._is_within(parent, real) for parent in parents) or any(
                Tree._is_within(real, root) or Tree._is_within(root, real) for root in real_loop_roots
            ):
                log.log(
                    logging.DEBUG if may_skip(path) else logging.WARNING,
                    f'not following junction "{os.path.normpath(os.path.join(self.root, path))}", it leads into a loop',
                )
                return None
            return parents

        self._add_all(Tree._build(self.absolute(""), on_unreadable, on_vanished, enter_junction))

    def is_still_available(self) -> bool:
        """Returns False if the root disappeared since the last refresh, or is on another file system (unmounted)."""
        try:
            return os.stat(self.absolute("")).st_dev == self.device
        except OSError:
            return False

    def calculate_actual_disk_used(self) -> int:
        used_size = 0
        for node in self.all():
            used_size += node.get_size_on_disk()
        return used_size

    @staticmethod
    def _build(
        path: str,
        on_unreadable: Callable[[str], None],
        on_vanished: Callable[[str, OSError], None],
        enter_junction: Callable,
    ) -> list[TreeNode]:
        entry_stat = os.stat(path, follow_symlinks=False)
        calculated_size_on_disk: int = size_on_disk(path, entry_stat)
        return Tree._process_node(
            path, True, entry_stat, "", -1, calculated_size_on_disk, on_unreadable, on_vanished, enter_junction, ()
        )

    @staticmethod
    def _process_node(
        path: str,
        is_dir: bool,
        entry_stat: os.stat_result,
        relpath,
        depth: int,
        calculated_size_on_disk: int,
        on_unreadable: Callable[[str], None],
        on_vanished: Callable[[str, OSError], None],
        enter_junction: Callable,
        junction_parents: tuple[str, ...],
    ) -> list[TreeNode]:
        nodes: list[TreeNode] = []
        size: int = entry_stat.st_size
        mtime: float = entry_stat.st_mtime
        mode: int = entry_stat.st_mode
        uid: int | None = None
        gid: int | None = None
        if getattr(os, "chown", False):
            uid = entry_stat.st_uid
            gid = entry_stat.st_gid
        if is_dir:
            children: list[TreeNode] | None = Tree._walk_dir(
                path,
                from_root=relpath,
                depth=depth + 1,
                on_unreadable=on_unreadable,
                on_vanished=on_vanished,
                enter_junction=enter_junction,
                junction_parents=junction_parents,
            )
            if children is None:
                return []
            direct_children: list[TreeNode] = list(filter(lambda c: c.depth == depth + 1, children))
            nodes.append(
                DirNode(
                    relpath,
                    depth=depth,
                    size=size,
                    mtime=mtime,
                    mode=mode,
                    uid=uid,
                    gid=gid,
                    _size_on_disk=calculated_size_on_disk,
                    children=[posixpath.basename(c.path) for c in direct_children],
                )
            )
            nodes.extend(children)
        else:
            nodes.append(
                FileNode(
                    relpath,
                    depth=depth,
                    size=size,
                    mtime=mtime,
                    mode=mode,
                    uid=uid,
                    gid=gid,
                    _size_on_disk=calculated_size_on_disk,
                    link_target=os.readlink(path) if stat.S_ISLNK(mode) else None,
                )
            )
        return nodes

    @staticmethod
    def _walk_dir(
        path: str,
        from_root: str,
        depth: int,
        on_unreadable: Callable[[str], None],
        on_vanished: Callable[[str, OSError], None],
        enter_junction: Callable,
        junction_parents: tuple[str, ...],
    ) -> list[TreeNode] | None:
        """Returns None for an unreadable directory which is to be ignored."""
        entries: list[tuple[os.DirEntry, os.stat_result]] = []
        try:
            with os.scandir(path) as scan:
                for entry in scan:
                    try:
                        entries.append((entry, Tree._stat_entry(entry)))
                    except FileNotFoundError as error:
                        on_vanished(posixpath.join(from_root, entry.name), error)
        except PermissionError:
            on_unreadable(from_root)
            return None
        nodes: list[TreeNode] = []
        for entry, entry_stat in entries:
            relpath: str = posixpath.join(from_root, entry.name)
            try:
                calculated_size_on_disk: int = size_on_disk(os.path.join(path, entry.name), entry_stat)
                parents = junction_parents
                if Tree._is_junction(entry_stat):
                    parents = enter_junction(entry.path, relpath, junction_parents)
                    if parents is None:
                        continue
                nodes.extend(
                    Tree._process_node(
                        entry.path,
                        entry.is_dir(follow_symlinks=False),
                        entry_stat,
                        relpath,
                        depth,
                        calculated_size_on_disk,
                        on_unreadable,
                        on_vanished,
                        enter_junction,
                        parents,
                    )
                )
            except (FileNotFoundError, NotADirectoryError) as error:  # the latter if a file took its place
                on_vanished(relpath, error)
        return nodes

    @staticmethod
    def _stat_entry(entry: os.DirEntry) -> os.stat_result:
        if sys.platform == "win32":
            # the entry only has the size and time from the directory listing. They are outdated
            # for files which are still open or were changed through another hard link, and for directories
            return os.lstat(entry.path)
        return entry.stat(follow_symlinks=False)

    @staticmethod
    def _is_junction(entry_stat: os.stat_result) -> bool:
        # os.path.isjunction needs python 3.12
        return sys.platform == "win32" and entry_stat.st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT

    @staticmethod
    def _is_within(path: str, directory: str) -> bool:
        """Whether path is the directory or located inside it, both have to be real paths."""
        path, directory = os.path.normcase(path), os.path.normcase(directory)
        return path == directory or path.startswith(directory.rstrip(os.sep) + os.sep)

    @staticmethod
    def from_json(json_dct: dict):
        nodes: list[TreeNode] = []
        for node in json_dct["_nodes"].values():
            nodes.append(TreeNode.from_json(node))
        return Tree(json_dct["root"], nodes)
