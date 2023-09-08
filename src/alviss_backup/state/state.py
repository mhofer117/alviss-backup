import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import click
import typer

from alviss_backup.constants import archive_directory, target_state_file
from alviss_backup.util import format_size, format_duration
from .target import BackupTarget
from .tree import Tree, FileNode, BackupState

log = logging.getLogger("rich")


class State:
    def __init__(self, tree: Tree, targets: List[BackupTarget], timestamp: Optional[str] = None):
        self.version: int = 1
        self.timestamp: Optional[str] = timestamp
        self.tree: Tree = tree
        self.targets: List[BackupTarget] = targets
        self.magic_files: List[str] = []

    def check_available(self) -> bool:
        for magic_file in self.magic_files:
            if not os.path.exists(os.path.join(self.tree.root, magic_file)):
                log.error(f'source is offline. magic file "{magic_file}" not found in {self.tree.root}')
                exit(1)
        return True

    def refresh(self, excludes: Optional[List[str]]):
        self.check_available()
        self.timestamp = datetime.now(timezone.utc).astimezone().isoformat()
        log.info(f'loading file tree from source {self.tree.root}')
        refresh_start = time.time()
        self.tree.refresh()
        tree_refresh_end = time.time()
        log.debug(f'refreshing {self.tree.root} took {format_duration(tree_refresh_end - refresh_start)}')
        for target in self.targets:
            target.refresh()
        target_refresh_end = time.time()
        log.debug(f'refreshing targets took {format_duration(target_refresh_end - tree_refresh_end)}')
        self.update_states(excludes)
        update_states_end = time.time()
        log.debug(f'updating states took {format_duration(update_states_end - target_refresh_end)}')
        # actual size may be a few bytes bigger due added info by StateEncoder
        state_file_size = len(json.dumps(self, default=lambda x: x.__dict__))
        for target in self.targets:
            # state file should only grow 3 times in extreme cases, but we want to be on the safer side
            # ignore possible issues due to small file / big disk block sizes for now
            target.reserved_size = state_file_size * 3
        refresh_end = time.time()
        log.debug(f'total refresh duration was {format_duration(refresh_end - refresh_start)}')

    def update_states(self, excludes: Optional[List[str]]):
        if not excludes:
            excludes = []
        excludes.append(f'^{re.escape(target_state_file)}$')
        exclude_patterns: List[re.Pattern] = list(map(re.compile, excludes))
        for file in self.tree.all_files():
            if any(pattern.search(file.path) for pattern in exclude_patterns):
                log.debug(f"ignoring source file {file.path}")
                file.state = BackupState.IGNORE
            else:
                file.state = BackupState.NOT_BACKED_UP
        for target in self.targets:
            for node in target.all_files():
                current_item: FileNode = self.tree.get_file(node.path)
                if any(pattern.search(node.path) for pattern in exclude_patterns):
                    log.debug(f"ignoring target file {node.path}")
                    node.state = BackupState.IGNORE
                elif current_item and node.equals(current_item):
                    node.state = BackupState.BACKED_UP
                    # also mark original node as backed up
                    current_item.state = BackupState.BACKED_UP
                elif node.path.startswith(archive_directory):
                    node.state = BackupState.ARCHIVED
                elif node.state != BackupState.OBSOLETE:
                    node.state = BackupState.OBSOLETE
                    node.removed_at = time.time()

    def status(self):
        self.check_available()
        if not self.timestamp:
            log.error(f'alviss backup not yet initialized at {self.tree.root}')
            return
        log.info("Total source size: {} at {}".format(format_size(self.size()), self.timestamp))
        total_target_size = sum(t.size for t in self.targets)
        log.info("Total target size: {}".format(format_size(total_target_size)))
        all_files = list(filter(lambda file: file.state != BackupState.IGNORE, self.tree.all_files()))
        all_files_size = sum(f.size for f in all_files)
        backed_up = list(filter(lambda node: node.state == BackupState.BACKED_UP, all_files))
        backed_up_size = sum(f.size for f in backed_up)
        log.info(
            "Total backed up: {}/{}, {}/{}"
            .format(len(backed_up), len(all_files), format_size(backed_up_size), format_size(all_files_size))
        )
        for target in self.targets:
            status = "AVAILABLE"
            if not target.is_available():
                status = "OFFLINE"
            log.info(
                f'{target.name} ({status}), size: {format_size(target.size)}, '
                f'available {format_size(target.size - target.used_size - target.reserved_size)}'
            )
            backed_up = target.get_backed_up()
            backed_up_size = sum(c.size for c in backed_up)
            log.info(" -> {:n} backed up, size: {}".format(len(backed_up), format_size(backed_up_size)))
            archived = target.get_archived()
            archived_size = sum(c.size for c in archived)
            log.info(" -> {:n} archived, size: {}".format(len(archived), format_size(archived_size)))
            obsolete = target.get_obsolete()
            obsolete_size = sum(c.size for c in obsolete)
            log.info(" -> {:n} obsolete, size: {}".format(len(obsolete), format_size(obsolete_size)))
            ignored = target.get_ignored()
            ignored_size = sum(c.size for c in ignored)
            log.info(" -> {:n} ignored, size: {}".format(len(ignored), format_size(ignored_size)))

    def size(self) -> int:
        return sum(f.size for f in self.tree.all_files())

    @staticmethod
    def init(state_file_path: Path, source_root_path: Optional[Path] = None):
        state_file = f'{state_file_path.absolute()}'
        if os.path.isfile(state_file):
            log.info(f'loading state file {state_file}')
            with open(state_file) as f:
                state: State = json.load(f, object_hook=State.from_json)
                if source_root_path:
                    root = f'{source_root_path.absolute()}'
                    if state.tree.root != root:
                        typer.confirm(
                            f'Root path has changed, are you sure you want to continue? (old path: {state.tree.root})',
                            abort=True
                        )
                        state.tree.root = root
                log.info(f'backup root directory is {state.tree.root}')
                return state
        else:
            log.info(f'creating state file {state_file}')
            if not source_root_path:
                source_root_path = typer.prompt("Please enter root path to back up", type=click.types.Path(
                    exists=True, file_okay=False, dir_okay=True, writable=True, readable=True, resolve_path=True
                ))
            root = f'{source_root_path.absolute()}'
            state: State = State(Tree(root, []), [])
            log.info(f'backup root directory is {state.tree.root}')
            return state

    @staticmethod
    def from_json(json_dct: dict):
        if '@type' in json_dct and json_dct['@type'] == 'State':
            tree = Tree.from_json(json_dct['tree'])
            targets = list(map(BackupTarget.from_json, json_dct['targets']))
            return State(tree, targets, json_dct['timestamp'])
        return json_dct
