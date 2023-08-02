import json
import os
from enum import Enum
from json import JSONEncoder
from typing import List


class BackupState(Enum):
    NOT_BACKED_UP, PLANNED, BACKED_UP, OBSOLETE = range(4)


class NodeType(Enum):
    DIRECTORY, FILE = range(2)


class TreeNode:
    def __init__(self, type: NodeType, name: str, mtime: float, state: BackupState = BackupState.NOT_BACKED_UP):
        self.type = type
        self.name = name
        # self.mtime = str(datetime.datetime.utcfromtimestamp(mtime))
        self.mtime = mtime
        self.state = state

    @staticmethod
    def from_json(json_dct):
        if json_dct['type'] == NodeType.DIRECTORY.name:
            children = list(map(TreeNode.from_json, json_dct['children']))
            return DirNode(json_dct['name'], json_dct['mtime'], children, json_dct['state'])
        if json_dct['type'] == NodeType.FILE.name:
            return FileNode(json_dct['name'], json_dct['mtime'], json_dct['size'], json_dct['state'])
        raise TypeError(f'JSON dictionary {json_dct} cannot be deserialized into TreeNode')


class DirNode(TreeNode):
    _size: int = None

    def __init__(self, name: str, mtime: float, children: List[TreeNode], state: BackupState = BackupState.NOT_BACKED_UP):
        self.children = children
        TreeNode.__init__(self, NodeType.DIRECTORY, name, mtime, state)

    def equals(self, other: TreeNode):
        return isinstance(other, DirNode) and self.name == other.name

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
    def __init__(self, name: str, mtime: float, size: int, state: BackupState = BackupState.NOT_BACKED_UP):
        self.size = size
        TreeNode.__init__(self, NodeType.FILE, name, mtime, state)

    def get_size(self):
        return self.size

    def equals(self, other: TreeNode):
        return isinstance(other, FileNode) and self.name == other.name and self.mtime == other.mtime and self.size == other.size


def walk(path):
    results = []
    for entry in os.scandir(path):
        stat = entry.stat(follow_symlinks=False)
        if entry.is_dir(follow_symlinks=False):
            results.append(
                DirNode(entry.name, stat.st_mtime, walk(entry.path))
            )
        else:
            results.append(
                FileNode(entry.name, stat.st_mtime, stat.st_size)
            )
    return results
