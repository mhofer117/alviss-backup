import os
from typing import List

from tree import BackupState


class BackupNode:
    def __init__(self, path: str, mtime: float, size: int, state: BackupState = BackupState.PLANNED):
        self.path = path
        self.mtime = mtime
        self.size = size
        self.state = state

    @staticmethod
    def from_json(json_dct):
        return BackupNode(json_dct['path'], json_dct['mtime'], json_dct['size'], BackupState(json_dct['state']))


class BackupTarget:
    def __init__(self, name: str, root: str, size: int, nodes: List[BackupNode]):
        self.name = name
        self.root = root
        self.size = size
        self.nodes = nodes

    def is_available(self):
        return os.path.exists(os.path.join(self.root, ".incremental-spanning-backup-target"))

    @staticmethod
    def from_json(json_dct):
        nodes = list(map(BackupNode.from_json, json_dct['nodes']))
        return BackupTarget(json_dct['name'], json_dct['root'], json_dct['size'], nodes)
