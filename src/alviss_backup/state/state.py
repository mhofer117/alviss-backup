import json
import logging
import os
import re
from datetime import datetime, timezone
from json import JSONEncoder
from typing import List, Optional

from alviss_backup.constants import archive_directory, state_file, \
    target_state_file
from alviss_backup.util import format_size
from .target import BackupTarget
from .tree import Tree, TreeNode, FileNode, BackupState


class State:
    def __init__(self, tree: Tree, targets: List[BackupTarget], timestamp: Optional[str] = None):
        self.version: int = 1
        self.timestamp = timestamp
        self.tree = tree
        self.targets = targets
        self.magic_files: List[str] = []

    def check_available(self) -> bool:
        for magic_file in self.magic_files:
            if not os.path.exists(os.path.join(self.tree.root, magic_file)):
                logging.error(f'source is offline. magic file "{magic_file}" not found in {self.tree.root}')
                exit(1)
        return True

    def refresh(self, excludes: Optional[List[str]]):
        self.check_available()
        self.timestamp = datetime.now(timezone.utc).astimezone().isoformat()
        self.tree.refresh()
        for target in self.targets:
            target.refresh()
        self.update_states(excludes)
        self.save()

    def update_states(self, excludes: Optional[List[str]]):
        if not excludes:
            excludes = []
        excludes.append(f'^{re.escape(state_file)}$')
        excludes.append(f'^{re.escape(target_state_file)}$')
        exclude_patterns: List[re.Pattern] = list(map(re.compile, excludes))
        for file in self.tree.all_files():
            if any(pattern.search(file.path) for pattern in exclude_patterns):
                logging.debug(f"ignoring source file {file.path}")
                file.state = BackupState.IGNORE
            else:
                file.state = BackupState.NOT_BACKED_UP
        for target in self.targets:
            for node in target.all_files():
                current_item: FileNode = self.tree.get_file(node.path)
                if any(pattern.search(node.path) for pattern in exclude_patterns):
                    logging.debug(f"ignoring target file {node.path}")
                    node.state = BackupState.IGNORE
                elif current_item and node.equals(current_item):
                    node.state = BackupState.BACKED_UP
                    # also mark original node as backed up
                    current_item.state = BackupState.BACKED_UP
                elif node.path.startswith(archive_directory):
                    node.state = BackupState.IGNORE
                else:
                    node.state = BackupState.OBSOLETE

    def json(self) -> str:
        return json.dumps(self, indent=4, cls=StateEncoder)

    def status(self):
        self.check_available()
        if not self.timestamp:
            logging.error(f'alviss backup not yet initialized at {self.tree.root}')
            return
        logging.info("Total source size: {} at {}".format(format_size(self.size()), self.timestamp))
        total_target_size = sum(t.size for t in self.targets)
        logging.info("Total target size: {}".format(format_size(total_target_size)))
        all_files = list(filter(lambda file: file.state != BackupState.IGNORE, self.tree.all_files()))
        all_files_size = sum(f.size for f in all_files)
        backed_up = list(filter(lambda node: node.state == BackupState.BACKED_UP, all_files))
        backed_up_size = sum(f.size for f in backed_up)
        logging.info(
            "Total backed up: {}/{}, {}/{}"
            .format(len(backed_up), len(all_files), format_size(backed_up_size), format_size(all_files_size))
        )
        for target in self.targets:
            status = "AVAILABLE"
            if not target.is_available():
                status = "OFFLINE"
            logging.info(
                "{} ({}), size: {}, available {}"
                .format(target.name, status, format_size(target.size), format_size(target.size - target.used_size))
            )
            backed_up = target.get_backed_up()
            backed_up_size = sum(c.size for c in backed_up)
            logging.info(" -> {:n} backed up, size: {}".format(len(backed_up), format_size(backed_up_size)))
            archived = target.get_archived()
            archived_size = sum(c.size for c in archived)
            logging.info(" -> {:n} archived, size: {}".format(len(archived), format_size(archived_size)))
            obsolete = target.get_obsolete()
            obsolete_size = sum(c.size for c in obsolete)
            # logging.debug(json.dumps(obsolete, indent=4, cls=StateEncoder))
            logging.info(" -> {:n} obsolete, size: {}".format(len(obsolete), format_size(obsolete_size)))
            ignored = target.get_ignored()
            ignored_size = sum(c.size for c in ignored)
            # logging.debug(json.dumps(ignored, indent=4, cls=StateEncoder))
            logging.info(" -> {:n} ignored, size: {}".format(len(ignored), format_size(ignored_size)))

    def size(self):
        return self.tree.get_dir("").size

    def save(self):
        if not os.path.isdir(self.tree.root):
            raise Exception("Invalid source path {}".format(self.tree.root))
        state_encoded = json.dumps(self, indent=None, cls=StateEncoder)
        with open(os.path.join(self.tree.root, state_file), 'w') as f:
            f.write(state_encoded)
            f.close()
        for target in self.targets:
            target.save_state(state_encoded)

    @staticmethod
    def init(source_root: str):
        state_file_path = os.path.join(source_root, state_file)
        if os.path.isfile(state_file_path):
            with open(state_file_path) as f:
                state: State = json.load(f, object_hook=State.from_json)
                # update source root in case the mountpoint has changed
                state.tree.root = source_root
                return state
        else:
            state: State = State(Tree(source_root, []), [])
            state.save()
            return state

    @staticmethod
    def from_json(json_dct: dict):
        if '@type' in json_dct and json_dct['@type'] == 'State':
            tree = Tree.from_json(json_dct['tree'])
            targets = list(map(BackupTarget.from_json, json_dct['targets']))
            return State(tree, targets, json_dct['timestamp'])
        return json_dct


class StateEncoder(JSONEncoder):
    def default(self, obj):
        if isinstance(obj, State):
            return {'@type': obj.__class__.__name__, **obj.__dict__}
        if isinstance(obj, TreeNode) or isinstance(obj, BackupTarget) or isinstance(obj, Tree):
            return obj.__dict__
        return json.JSONEncoder.default(self, obj)
