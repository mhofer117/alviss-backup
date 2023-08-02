import json
import os
from enum import Enum
from json import JSONEncoder
from typing import List

class BackupState(str, Enum):
    NOT_BACKED_UP = 'NOT_BACKED_UP'
    PLANNED = 'PLANNED'
    BACKED_UP = 'BACKED_UP'
    OBSOLETE = 'OBSOLETE'


class NodeType(str, Enum):
    DIRECTORY = 'DIRECTORY'
    FILE = 'FILE'


class TreeNode:
    def __init__(self, type: NodeType, path: str, mtime: float):
        self.type = type
        self.path = path
        # self.mtime = str(datetime.datetime.utcfromtimestamp(mtime))
        self.mtime = mtime

    @staticmethod
    def from_json(json_dct):
        if json_dct['type'] == NodeType.DIRECTORY:
            children = list(map(TreeNode.from_json, json_dct['children']))
            return DirNode(json_dct['path'], json_dct['mtime'], children)
        if json_dct['type'] == NodeType.FILE:
            return FileNode(json_dct['path'], json_dct['mtime'], json_dct['size'], BackupState(json_dct['state']))
        raise TypeError(f'JSON dictionary {json_dct} cannot be deserialized into TreeNode')


class DirNode(TreeNode):
    _size: int = None

    def __init__(self, path: str, mtime: float, children: List[TreeNode]):
        self.children = children
        TreeNode.__init__(self, NodeType.DIRECTORY, path, mtime)

    def equals(self, other: TreeNode):
        return isinstance(other, DirNode) and self.path == other.path

    def get_size(self):
        if self._size is None:
            self._size = DirNode._sum(self.children)
        return self._size

    @staticmethod
    def _sum(tree: List[TreeNode]):
        size = 0
        for node in tree:
            if isinstance(node, DirNode):
                size += DirNode._sum(node.children)
            if isinstance(node, FileNode):
                size += node.size
        return size


class FileNode(TreeNode):
    def __init__(self, path: str, mtime: float, size: int, state: BackupState = BackupState.NOT_BACKED_UP):
        self.size = size
        self.state = state
        TreeNode.__init__(self, NodeType.FILE, path, mtime)

    def get_size(self):
        return self.size

    def equals(self, other: TreeNode):
        return isinstance(other,
                          FileNode) and self.path == other.path and self.mtime == other.mtime and self.size == other.size


# TODO: ignore magic file, allow ignoring files by filter
def walk(path, from_root=""):
    results = []
    for entry in os.scandir(path):
        stat = entry.stat(follow_symlinks=False)
        relpath = os.path.join(from_root, entry.name)
        if entry.is_dir(follow_symlinks=False):
            results.append(
                DirNode(relpath, stat.st_mtime, walk(entry.path, relpath))
            )
        else:
            results.append(
                FileNode(relpath, stat.st_mtime, stat.st_size)
            )
    return results
