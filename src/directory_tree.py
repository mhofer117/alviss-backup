import json
import os
from enum import Enum
from json import JSONEncoder
from typing import List


class NodeType(Enum):
    DIRECTORY, FILE = range(2)


class TreeNode:
    def __init__(self, type: NodeType, name: str, mtime: float):
        self.type = type
        self.name = name
        # self.mtime = str(datetime.datetime.utcfromtimestamp(mtime))
        self.mtime = mtime

    @staticmethod
    def from_json(json_dct):
        if json_dct['type'] == NodeType.DIRECTORY.name:
            children = list(map(TreeNode.from_json, json_dct['children']))
            return DirNode(json_dct['name'], json_dct['mtime'], children)
        if json_dct['type'] == NodeType.FILE.name:
            return FileNode(json_dct['name'], json_dct['mtime'], json_dct['size'])
        raise TypeError(f'JSON dictionary {json_dct} cannot be deserialized into TreeNode')


class DirNode(TreeNode):
    def __init__(self, name: str, mtime: float, children: List[TreeNode]):
        self.children = children
        TreeNode.__init__(self, NodeType.DIRECTORY, name, mtime)


class FileNode(TreeNode):
    def __init__(self, name: str, mtime: float, size: int):
        self.size = size
        TreeNode.__init__(self, NodeType.FILE, name, mtime)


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
