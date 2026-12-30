import posixpath
from copy import copy
from pathlib import PurePosixPath

from alviss_backup.state import BackupTarget, DirNode, FileNode, Tree

from .plan import RestorePlan, Version


def create_plan_tree(plan: RestorePlan, target: BackupTarget) -> Tree:
    """The planned files of which the target has a copy, at their paths in the source instead of the ones on the target."""
    tree = Tree(target.root, [])
    root = target.get_dir("")
    if not root:
        return tree  # nothing has been backed up to this target yet
    tree._add(_copy_directory(root, ""))
    for file in sorted(plan.files, key=lambda f: f.path):
        version = next((version for version in file.copies if version.target is target), None)
        if not version:
            continue
        parent = _require_directory(tree, posixpath.dirname(file.path), version, root)
        node: FileNode = copy(version.node)
        node.path = file.path
        node.depth = _depth(file.path)
        _add(tree, parent, node)
    return tree


def _require_directory(tree: Tree, path: str, version: Version, root: DirNode) -> DirNode:
    existing = tree.get_dir(path)
    if existing:
        return existing
    parent = _require_directory(tree, posixpath.dirname(path), version, root)
    # files which are not moved on the target yet may need a directory it does not have. Like the ones of
    # the archive, it gets the permissions of the target root then. The time is the one of its first file
    original = version.target.get_dir(posixpath.join(version.prefix, path))
    directory = _copy_directory(original or root, path)
    if not original:
        directory.mtime = version.node.mtime
    _add(tree, parent, directory)
    return directory


def _copy_directory(directory: DirNode, path: str) -> DirNode:
    result: DirNode = copy(directory)
    result.path = path
    result.depth = _depth(path)
    result.children = []
    return result


def _add(tree: Tree, parent: DirNode, node: DirNode | FileNode):
    # a directory which replaced a file is noticed by the next backup, both may count as existing until then
    if not tree.get(node.path):
        parent.children.append(posixpath.basename(node.path))
    tree._add(node)


def _depth(path: str) -> int:
    return len(PurePosixPath(path).parents) - 1
