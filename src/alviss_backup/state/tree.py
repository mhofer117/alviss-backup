import logging
import os
import stat
from enum import Enum
from typing import List, Optional

log = logging.getLogger("rich")


class BackupState(str, Enum):
    IGNORE = 'IGNORE'
    NOT_BACKED_UP = 'NOT_BACKED_UP'
    BACKED_UP = 'BACKED_UP'
    OBSOLETE = 'OBSOLETE'
    ARCHIVED = 'ARCHIVED'


class NodeType(str, Enum):
    DIRECTORY = 'DIRECTORY'
    FILE = 'FILE'


class TreeNode:
    def __init__(
        self,
        type: NodeType, path: str, depth: int, size: int, mtime: float, mode: int, uid: Optional[int], gid: Optional[int]
    ):
        self.type = type
        self.path = path
        # self.mtime = str(datetime.datetime.utcfromtimestamp(mtime))
        self.depth = depth
        self.size = size
        self.mtime = mtime
        self.mode = mode
        self.uid = uid
        self.gid = gid

    @staticmethod
    def from_json(json_dct: dict):
        path: str = json_dct.get('path', None)
        depth: int = json_dct.get('depth', None)
        size: int = json_dct.get('size', None)
        mtime: float = json_dct.get('mtime', None)
        mode: int = json_dct.get('mode', None)
        uid: int = json_dct.get('uid', None)
        gid: int = json_dct.get('gid', None)
        if json_dct['type'] == NodeType.DIRECTORY:
            children: List[str] = json_dct.get('children', [])
            return DirNode(path, depth, size, mtime, mode, uid, gid, children)
        if json_dct['type'] == NodeType.FILE:
            state: str = json_dct.get('state', BackupState.NOT_BACKED_UP)
            removed_at: float = json_dct.get('removed_at', None)
            return FileNode(path, depth, size, mtime, mode, uid, gid, BackupState(state), removed_at)
        raise TypeError(f'JSON dictionary {json_dct} cannot be deserialized into TreeNode')

    def equals(self, other: object):
        raise NotImplementedError(f"not implemented for {self}")

    def permissions_equal(self, other: object):
        return isinstance(other, TreeNode) and \
            stat.S_IMODE(self.mode) == stat.S_IMODE(other.mode) and \
            self.uid == other.uid and self.gid == other.gid


class DirNode(TreeNode):

    def __init__(
        self,
        path: str, depth: int, size: int, mtime: float, mode: int, uid: Optional[int], gid: Optional[int],
        children: List[str]
    ):
        self.children = children
        TreeNode.__init__(self, NodeType.DIRECTORY, path, depth, size, mtime, mode, uid, gid)

    def equals(self, other: object):
        return isinstance(other, DirNode) and \
            self.path == other.path and self.children == other.children


class FileNode(TreeNode):
    def __init__(
        self,
        path: str, depth: int, size: int, mtime: float, mode: int, uid: Optional[int], gid: Optional[int],
        state: BackupState = BackupState.NOT_BACKED_UP, removed_at: Optional[float] = None,
    ):
        self.state = state
        self.removed_at = removed_at
        TreeNode.__init__(self, NodeType.FILE, path, depth, size, mtime, mode, uid, gid)

    def equals(self, other: object):
        return isinstance(other, FileNode) and \
            self.path == other.path and self.mtime == other.mtime and self.size == other.size


class Tree:
    def __init__(self, root: str, nodes: List[TreeNode]):
        self.root = root
        self._nodes: dict = {}
        self._add_all(nodes)

    def _add(self, node: TreeNode):
        self._nodes[node.path] = node

    def _add_all(self, nodes: List[TreeNode]):
        for node in nodes:
            self._nodes[node.path] = node

    def all(self) -> List[TreeNode]:
        nodes: List[TreeNode] = []
        for node in self._nodes.values():
            if node.path == "":
                continue  # ignore root node
            if isinstance(node, TreeNode):
                nodes.append(node)
            else:
                log.error(f"Invalid node in tree: {node}")
        return nodes

    def all_dirs(self) -> List[DirNode]:
        nodes: List[DirNode] = []
        for node in self.all():
            if isinstance(node, DirNode):
                nodes.append(node)
        return nodes

    def all_files(self) -> List[FileNode]:
        nodes: List[FileNode] = []
        for node in self.all():
            if isinstance(node, FileNode):
                nodes.append(node)
        return nodes

    def get(self, path: str) -> Optional[TreeNode]:
        if path in self._nodes.keys():
            return self._nodes[path]
        else:
            return None

    def get_dir(self, path: str) -> Optional[DirNode]:
        node = self.get(path)
        if isinstance(node, DirNode):
            return node
        else:
            return None

    def get_file(self, path: str) -> Optional[FileNode]:
        node = self.get(path)
        if isinstance(node, FileNode):
            return node
        else:
            return None

    def children(self, node: DirNode) -> List[TreeNode]:
        children: List[TreeNode] = []
        for child in node.children:
            child_found = self.get(os.path.join(node.path, child))
            if not child_found:
                raise Exception(f"Could not find child '{child}' in '{node.path}'")
            children.append(child_found)
        return children

    def all_files_below(self, below: List[TreeNode]) -> List[FileNode]:
        files: List[FileNode] = []
        for node in below:
            if isinstance(node, DirNode):
                files.extend(self.all_files_below(self.children(node)))
            if isinstance(node, FileNode):
                files.append(node)
        return files

    def parent(self, node: TreeNode) -> Optional[DirNode]:
        parent = self.get_dir(os.path.dirname(node.path))
        return parent

    def refresh(self):
        self._nodes: dict = {}
        self._add_all(Tree._build(self.root))

    @staticmethod
    def _build(path: str) -> List[TreeNode]:
        entry_stat = os.stat(path, follow_symlinks=False)
        return Tree._process_node(path, True, entry_stat, "", -1)

    @staticmethod
    def _process_node(path: str, is_dir: bool, entry_stat: os.stat_result, relpath, depth: int) -> List[TreeNode]:
        nodes: List[TreeNode] = []
        size: int = entry_stat.st_size
        mtime: float = entry_stat.st_mtime
        mode: int = entry_stat.st_mode
        uid: Optional[int] = None
        gid: Optional[int] = None
        if getattr(os, 'chown', False):
            uid: int = entry_stat.st_uid
            gid: int = entry_stat.st_gid
        if is_dir:
            children: List[TreeNode] = Tree._walk_dir(path, from_root=relpath, depth=depth + 1)
            direct_children: List[str] = list(filter(lambda c: c.depth == depth + 1, children))
            size: int = sum(c.size for c in direct_children)
            nodes.append(DirNode(
                relpath, depth, size, mtime, mode, uid, gid,
                list(map(lambda c: os.path.basename(c.path), direct_children))
            ))
            nodes.extend(children)
        else:
            nodes.append(FileNode(relpath, depth, size, mtime, mode, uid, gid))
        return nodes

    @staticmethod
    def _walk_dir(path: str, from_root: str, depth: int) -> List[TreeNode]:
        nodes: List[TreeNode] = []
        entry: os.DirEntry
        for entry in os.scandir(path):
            entry_stat: os.stat_result = entry.stat(follow_symlinks=False)
            relpath = os.path.join(from_root, entry.name)
            nodes.extend(
                Tree._process_node(entry.path, entry.is_dir(follow_symlinks=False), entry_stat, relpath, depth)
            )
        return nodes

    @staticmethod
    def from_json(json_dct: dict):
        nodes: List[TreeNode] = []
        for node in json_dct['_nodes'].values():
            nodes.append(TreeNode.from_json(node))
        return Tree(json_dct['root'], nodes)
