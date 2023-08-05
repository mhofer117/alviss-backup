import json
import os
from enum import Enum
from json import JSONEncoder
from typing import List, Optional


class BackupState(str, Enum):
    IGNORE = 'IGNORE'
    NOT_BACKED_UP = 'NOT_BACKED_UP'
    BACKED_UP = 'BACKED_UP'
    OBSOLETE = 'OBSOLETE'


class NodeType(str, Enum):
    DIRECTORY = 'DIRECTORY'
    FILE = 'FILE'


class TreeNode:
    def __init__(self, type: NodeType, path: str, mtime: float, depth: int, size: int):
        self.type = type
        self.path = path
        # self.mtime = str(datetime.datetime.utcfromtimestamp(mtime))
        self.mtime = mtime
        self.depth = depth
        self.size = size

    def parent(self):
        return os.path.dirname(self.path)

    @staticmethod
    def from_json(json_dct):
        if json_dct['type'] == NodeType.DIRECTORY:
            return DirNode(json_dct['path'], json_dct['mtime'], json_dct['depth'], json_dct['size'], json_dct['children'])
        if json_dct['type'] == NodeType.FILE:
            return FileNode(json_dct['path'], json_dct['mtime'], json_dct['depth'], json_dct['size'],
                            BackupState(json_dct['state']))
        raise TypeError(f'JSON dictionary {json_dct} cannot be deserialized into TreeNode')


class DirNode(TreeNode):

    def __init__(self, path: str, mtime: float, depth: int, size: int, children: List[str]):
        self.children = children
        TreeNode.__init__(self, NodeType.DIRECTORY, path, mtime, depth, size)

    def equals(self, other: TreeNode):
        return isinstance(other, DirNode) and self.path == other.path


class FileNode(TreeNode):
    def __init__(self, path: str, mtime: float, depth: int, size: int, state: BackupState = BackupState.NOT_BACKED_UP):
        self.state = state
        TreeNode.__init__(self, NodeType.FILE, path, mtime, depth, size)

    def equals(self, other: TreeNode):
        return isinstance(other,
                          FileNode) and self.path == other.path and self.mtime == other.mtime and self.size == other.size


class Tree:
    def __init__(self, root: str, nodes: List[TreeNode]):
        self.root = root
        self._nodes: dict = {}
        self.add_all(nodes)

    def add(self, node: TreeNode):
        self._nodes[node.path] = node

    def add_all(self, nodes: List[TreeNode]):
        for node in nodes:
            self._nodes[node.path] = node

    def all(self) -> List[TreeNode]:
        nodes: List[TreeNode] = []
        for node in self._nodes.values():
            if isinstance(node, TreeNode):
                nodes.append(node)
        return nodes

    def all_files(self) -> List[FileNode]:
        nodes: List[FileNode] = []
        for node in self.all():
            if isinstance(node, FileNode):
                nodes.append(node)
        return nodes

    def all_dirs(self) -> List[DirNode]:
        nodes: List[DirNode] = []
        for node in self.all():
            if isinstance(node, DirNode):
                nodes.append(node)
        return nodes

    def get(self, path: str) -> Optional[TreeNode]:
        if path in self._nodes.keys():
            return self._nodes[path]
        else:
            return None

    def get_file(self, path: str) -> Optional[FileNode]:
        file = self.get(path)
        if isinstance(file, FileNode):
            return file
        else:
            return None

    def at_depth(self, depth: int) -> List[TreeNode]:
        # TODO: add root node to tree instead
        nodes: List[TreeNode] = []
        for node in self.all():
            if node.depth == depth:
                nodes.append(node)
        return nodes

    def parent(self, node: TreeNode) -> Optional[DirNode]:
        return self.get(node.parent())

    def parents(self, node: TreeNode) -> List[DirNode]:
        parents: List[DirNode] = []
        while parent := self.parent(node):
            if not isinstance(parent, DirNode):
                break
            parents.append(parent)
        return parents

    def children(self, node: DirNode) -> List[TreeNode]:
        children: List[TreeNode] = []
        for child in node.children:
            children.append(self.get(os.path.join(node.path, child)))
        return children

    def all_files_below(self, below: List[TreeNode]) -> List[FileNode]:
        files: List[FileNode] = []
        for node in below:
            if isinstance(node, DirNode):
                files.extend(self.all_files_below(self.children(node)))
            if isinstance(node, FileNode):
                files.append(node)
        return files

    def refresh(self):
        self._nodes = {}
        self.add_all(Tree._walk(self.root))

    @staticmethod
    def from_source_dir(path: str):
        # TODO: check for magic file and raise error
        return Tree(path, Tree._walk(path))

    @staticmethod
    def from_target_dir(path: str):
        # TODO: check for magic file and warn
        return Tree(path, Tree._walk(path))

    @staticmethod
    # TODO: allow ignoring files by filter
    def _walk(path: str, from_root="", depth=0) -> List[TreeNode]:
        results: List[TreeNode] = []
        for entry in os.scandir(path):
            stat = entry.stat(follow_symlinks=False)
            relpath = os.path.join(from_root, entry.name)
            if entry.is_dir(follow_symlinks=False):
                children: List[TreeNode] = Tree._walk(entry.path, relpath, depth + 1)
                direct_children: List[str] = list(filter(lambda c: c.depth == depth + 1, children))
                size: int = sum(c.size for c in direct_children)
                results.append(DirNode(
                    relpath, stat.st_mtime, depth, size,
                    list(map(lambda c: os.path.basename(c.path), direct_children))
                ))
                results.extend(children)
            else:
                results.append(FileNode(relpath, stat.st_mtime, depth, stat.st_size))
        return results

    @staticmethod
    def from_json(json_dct: dict):
        nodes: List[TreeNode] = []
        # print(json_dct)
        for node in json_dct['_nodes'].values():
            nodes.append(TreeNode.from_json(node))
        return Tree(json_dct['root'], nodes)
