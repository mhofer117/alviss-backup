import json
import logging
import os
import posixpath
import re
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from pydantic import AfterValidator

from alviss_backup.constants import (
    archive_directory,
    copy_staging_prefix,
    move_staging_prefix,
    target_own_files,
)
from alviss_backup.util import PathValidator, format_size

from .target import BackupTarget
from .tree import BackupState, FileNode, Tree

log = logging.getLogger("rich")


class State:
    def __init__(self, tree: Tree, targets: list[BackupTarget], timestamp: str | None = None):
        self.version: int = 1
        self.timestamp: str | None = timestamp  # start of the last scan
        # whether everything found by the last scan is backed up. Not derived from the times, clocks may be set back
        self.is_complete: bool = False
        # when all files of the source were backed up for the last time
        self.last_complete_backup: str | None = None
        self.tree: Tree = tree  # the source, only its root is saved. Without nodes until it is scanned by refresh()
        self.targets: list[BackupTarget] = targets
        self.magic_files: list[str] = []

    def check_available(self, terminate: bool = True) -> bool:
        for magic_file in self.magic_files:
            if not os.path.lexists(os.path.join(self.tree.root, magic_file)):
                log.error(f'source is offline. magic file "{magic_file}" not found in {self.tree.root}')
                if terminate:
                    sys.exit(1)
                return False
        return True

    def check_still_available(self):
        """Aborts if the source went offline since it was scanned, files which are missing now were not deleted then."""
        self.check_available()
        if not self.tree.is_still_available():
            log.error(f"source went offline: {self.tree.root}")
            sys.exit(1)

    def update_last_complete_backup(self, is_complete: bool):
        """To be called after the last change of a run, with whether all files of the source are backed up now."""
        self.is_complete = is_complete
        if is_complete:
            self.last_complete_backup = datetime.now(UTC).astimezone().isoformat()

    def forget_complete_backup(self):
        """To be called when backed up files are lost, there is no time anymore at which everything is available."""
        self.is_complete = False
        self.last_complete_backup = None

    def refresh(self, excludes: list[str] | None):
        self.check_available()
        self.timestamp = datetime.now(UTC).astimezone().isoformat()
        self.is_complete = False  # until the run is finished, it may be aborted
        log.info(f"loading file tree from source {self.tree.root}")
        exclude_patterns: list[re.Pattern] = list(map(re.compile, excludes or []))

        def is_excluded_directory(path: str) -> bool:
            return any(pattern.search(path) or pattern.search(path + "/") for pattern in exclude_patterns)

        # the source may be in use, targets must not change while being scanned
        self.tree.refresh(
            may_skip=is_excluded_directory, loop_roots=[target.root for target in self.targets], skip_vanished=True
        )
        # if the source went offline during the scan, its files must not be taken as deleted
        self.check_still_available()
        for target in self.targets:
            target.refresh(may_skip=is_excluded_directory)
            self._check_junctions(target, is_excluded_directory)
        self.update_states(excludes)
        state_file_size = self.estimate_state_file_size()
        for target in self.targets:
            # state file should only grow 3 times in extreme cases, but we want to be on the safer side
            # ignore possible issues due to small file / big disk block sizes for now
            target.reserved_size = state_file_size * 3

    def _check_junctions(self, target: BackupTarget, is_excluded: Callable[[str], bool]):
        """Junctions on targets are left alone. Aborts if the backup would need the path of one."""
        if not target.junctions:
            return
        # normcase, because windows does not distinguish upper and lower case
        source = {os.path.normcase(node.path): node for node in self.tree.all()}
        archive = os.path.normcase(archive_directory)
        for path in sorted(target.junctions):
            if is_excluded(path):
                target.skipped.add(path)
                continue
            parts = os.path.normcase(path).split(os.sep)
            parents = [source.get(os.sep.join(parts[:length])) for length in range(1, len(parts))]
            junction = os.path.normpath(os.path.join(target.root, path))
            if parts[0] == archive or os.sep.join(parts) in source or any(isinstance(p, FileNode) for p in parents):
                log.error(f'junction "{junction}" is in the way of the backup, remove it or exclude it with --exclude')
                sys.exit(1)
            log.warning(f'not following junction "{junction}" in target {target.name}, leaving it as it is')

    def estimate_state_file_size(self) -> int:
        # Upper-bound estimate of the serialized state size, avoiding a full (expensive) serialization.
        # Per node the path is written twice (dict key and "path" field) plus all fixed fields, which are
        # rounded up generously; moved_to and directory children names are added explicitly.
        node_overhead = 256
        size = 1024 + len(self.tree.root) + sum(len(m) + 4 for m in self.magic_files)
        # the source is not saved, but each of its files may be added to a target
        trees = [self.tree, *self.targets]
        for tree in trees:
            size += 512 + 2 * len(tree.root)
            for node in tree._nodes.values():
                # non-ASCII characters are escaped as up to 12 bytes (surrogate pair) by the json encoder
                path_len = len(node.path) if node.path.isascii() else 12 * len(node.path)
                size += node_overhead + 2 * path_len
                moved_to = getattr(node, "moved_to", None)
                if moved_to:
                    size += len(moved_to) if moved_to.isascii() else 12 * len(moved_to)
                children = getattr(node, "children", None)
                if children:
                    size += sum(len(c) if c.isascii() else 12 * len(c) for c in children) + 4 * len(children)
        return size

    def update_states(self, excludes: list[str] | None):  # ruff: ignore[C901]
        exclude_patterns: list[re.Pattern] = list(map(re.compile, excludes or []))
        # ignored directories which could not be read are ignored on all sides, nothing below them counts as removed
        skipped: set = self.tree.skipped.union(*(target.skipped for target in self.targets))

        def is_ignored(path: str) -> bool:
            # incomplete copies are neither backed up nor considered as backup, the next backup run removes them
            return (
                path in target_own_files
                or posixpath.basename(path).startswith(copy_staging_prefix)
                or any(pattern.search(path) for pattern in exclude_patterns)
                or any(path == directory or path.startswith(directory + "/") for directory in skipped)
            )

        def is_in_the_way(path: str) -> bool:
            # a file on a target where the source needs a directory
            directory = self.tree.get_dir(path)
            if directory and any(file.state != BackupState.IGNORE for file in self.tree.all_files_below([directory])):
                return True
            # or a file in a directory on a target where the source needs a file
            while path := posixpath.dirname(path):
                file = self.tree.get_file(path)
                if file and file.state != BackupState.IGNORE:
                    return True
            return False

        # mark source tree files as IGNORED or NOT_BACKED_UP
        for file in self.tree.all_files():
            if is_ignored(file.path):
                log.debug(f"ignoring source file {file.path}")
                file.state = BackupState.IGNORE
            else:
                file.state = BackupState.NOT_BACKED_UP
        # archived files which were back in the source when it was scanned for the last time
        restored = [n for target in self.targets for n in target.get_moved() if BackupTarget.is_archive_path(n.path)]
        # detect IGNORED/ARCHIVED/BACKED_UP, otherwise mark as OBSOLETE and set removed_at
        for target in self.targets:
            for node in target.all_files():
                current_item: FileNode | None = self.tree.get_file(node.path)
                # do not verify MOVED state here, shall be re-calculated later
                # leftovers of interrupted moves must never be ignored, or they would not be picked up again
                # ignored files which are in the way are obsolete, they could not be kept without blocking the backup
                if not node.path.startswith(move_staging_prefix) and is_ignored(node.path) and not is_in_the_way(node.path):
                    log.debug(f"ignoring target file {node.path}")
                    node.state = BackupState.IGNORE
                elif BackupTarget.is_archive_path(node.path):
                    node.state = BackupState.ARCHIVED
                elif current_item and node.equals(current_item):
                    node.state = BackupState.BACKED_UP
                    # all other files keep the time of their removal, even while they are archived or ignored
                    node.removed_at = None
                    node.moved_to = None
                    # also mark original node as backed up
                    current_item.state = BackupState.BACKED_UP
                elif node.state != BackupState.OBSOLETE:
                    node.state = BackupState.OBSOLETE
                    # already set if it was taken for a moved file or ignored until now
                    node.removed_at = node.removed_at or time.time()
        self._detect_restored()
        for node in restored:
            if node.state != BackupState.MOVED:
                node.removed_at = time.time()  # removed or replaced again, the time in the archive is the previous one
        # detect MOVED files by comparing source NOT_BACKED_UP and target OBSOLETE
        not_backed_up: list[FileNode] = list(
            filter(lambda file: file.state == BackupState.NOT_BACKED_UP, self.tree.all_files())
        )
        obsolete: list[FileNode] = []
        for target in self.targets:
            obsolete.extend(target.get_obsolete())
        obsolete_hashmap: dict = {}
        for node in obsolete:
            obsolete_hashmap.setdefault(node.size, []).append(node)
        not_backed_up_hashmap: dict = {}
        for node in not_backed_up:
            not_backed_up_hashmap.setdefault(node.size, []).append(node)
        for size, obsolete_nodes in obsolete_hashmap.items():
            pendants: list[FileNode] = not_backed_up_hashmap.get(size, [])
            for moved_node in obsolete_nodes:
                # only pair unambiguous matches (mtimes may differ within tolerance)
                candidates = [p for p in pendants if moved_node.size_mtime_equals(p)]
                if len(candidates) != 1:
                    continue
                pendant = candidates[0]
                if sum(1 for o in obsolete_nodes if o.size_mtime_equals(pendant)) != 1:
                    # more than one possible match in obsolete nodes...
                    continue
                moved_node.moved_to = pendant.path
                # keeps removed_at until it is actually moved, it is still needed if the content does not match
                moved_node.state = BackupState.MOVED
                # also mark original node as backed up
                pendant.state = BackupState.BACKED_UP

    def _detect_restored(self):
        """Marks archived files as MOVED if they are back in the source at their original path, one for each of them."""
        # targets which are online first, the others would have to be mounted again to complete the move
        for target in sorted(self.targets, key=lambda t: not t.is_available()):
            for node in target.get_archived():
                archived = BackupTarget.split_archive_path(node.path)
                original = self.tree.get_file(archived[1]) if archived else None
                if original and original.state == BackupState.NOT_BACKED_UP and node.size_mtime_equals(original):
                    node.moved_to = original.path
                    node.state = BackupState.MOVED
                    original.state = BackupState.BACKED_UP

    def status(self):
        self.check_available()
        if not self.timestamp:
            log.error(f"alviss backup not yet initialized at {self.tree.root}")
            return
        if self.tree.all():
            log.info(f"Total source size: {format_size(self.size())} at {self.timestamp}")
        else:
            log.info(f"Last scan of the source: {self.timestamp}")
        log.info(f"Last complete backup: {self.last_complete_backup or 'unknown'}")
        total_target_size = sum(t.size for t in self.targets)
        log.info(f"Total target size: {format_size(total_target_size)}")
        if self.tree.all():
            self._source_status()
        for target in self.targets:
            status = "AVAILABLE"
            if not target.is_available():
                status = "OFFLINE"
            log.info(
                f"{target.name} ({status}), size: {format_size(target.size)}, "
                f"available {format_size(target.size - target.used_size - target.reserved_size)}"
            )
            moved = target.get_moved()
            backed_up = target.get_backed_up()
            backed_up_size = sum(c.size for c in backed_up + moved)
            log.info(
                f" -> {len(backed_up + moved)} backed up, size: {format_size(backed_up_size)}, {len(moved)} files moved"
            )
            archived = target.get_archived()
            archived_size = sum(c.size for c in archived)
            log.info(f" -> {len(archived)} archived, size: {format_size(archived_size)}")
            obsolete = target.get_obsolete()
            obsolete_size = sum(c.size for c in obsolete)
            log.info(f" -> {len(obsolete)} obsolete, size: {format_size(obsolete_size)}")
            ignored = target.get_ignored()
            ignored_size = sum(c.size for c in ignored)
            log.info(f" -> {len(ignored)} ignored, size: {format_size(ignored_size)}")

    def _source_status(self):
        all_files = list(filter(lambda f: f.state != BackupState.IGNORE, self.tree.all_files()))
        all_files_size = sum(f.size for f in all_files)
        backed_up = list(filter(lambda n: n.state == BackupState.BACKED_UP, all_files))
        backed_up_size = sum(f.size for f in backed_up)
        log.info(
            f"Total backed up: {len(backed_up)}/{len(all_files)}, "
            f"{format_size(backed_up_size)}/{format_size(all_files_size)}"
        )
        for file in all_files:
            if file.state != BackupState.BACKED_UP:
                log.debug(f"{file.state}: {file.path} ({format_size(file.size)})")

    def size(self) -> int:
        return sum(f.size for f in self.tree.all_files())

    @staticmethod
    def init(state_file_path: Path, source_root_path: Path | None = None, create: bool = False):
        state_file = f"{state_file_path.absolute()}"
        if os.path.isfile(state_file):
            log.info(f"loading state file {state_file}")
            state: State
            try:
                with open(state_file, encoding="utf-8") as f:
                    state = json.load(f, object_hook=State.from_json)
            except (json.JSONDecodeError, TypeError) as error:
                raise ValueError(f'Invalid state file "{state_file}": {error}') from error
            if source_root_path:
                root = f"{source_root_path.absolute()}"
                if state.tree.root != root:
                    typer.confirm(
                        f"Root path has changed, are you sure you want to continue? (old path: {state.tree.root})",
                        abort=True,
                    )
                    state.tree.root = root
            log.info(f"backup root directory is {state.tree.root}")
            return state
        if not create:
            log.error(f'state file {state_file} does not exist, use "init" to create it')
            sys.exit(1)
        log.info(f"creating state file {state_file}")
        if not source_root_path:
            source_root_path = typer.prompt(
                "Please enter root path to back up",
                type=Annotated[
                    Path,
                    AfterValidator(
                        PathValidator(
                            exists=True, file_okay=False, dir_okay=True, writable=False, readable=True, resolve_path=True
                        ).validate
                    ),
                ],
            )
        root = f"{source_root_path.absolute()}"
        state = State(Tree(root, []), [])
        log.info(f"backup root directory is {state.tree.root}")
        return state

    @staticmethod
    def from_json(json_dct: dict):
        if "@type" in json_dct and json_dct["@type"] == "State":
            tree = Tree(json_dct["tree"]["root"], [])  # only root is preserved from source tree
            targets = list(map(BackupTarget.from_json, json_dct["targets"]))
            version = json_dct.get("version", 1)
            if version > 1:
                raise ValueError(f"state file version {version} is newer than supported version 1")
            state = State(tree, targets, json_dct["timestamp"])
            state.is_complete = json_dct.get("is_complete", False)
            state.last_complete_backup = json_dct.get("last_complete_backup")
            state.magic_files = json_dct.get("magic_files", [])
            return state
        return json_dct
