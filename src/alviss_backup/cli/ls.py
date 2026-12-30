import posixpath
import stat
import sys
from datetime import datetime
from typing import Annotated

import typer
from rich.markup import escape
from rich.table import Table, box

import alviss_backup.logging
import alviss_backup.restore
from alviss_backup.constants import archive_directory
from alviss_backup.state import DirNode, State, Tree, TreeNode, init_state
from alviss_backup.util import PathPattern, any_depth, format_size

from ._app import app, common_arg_state_file

if sys.platform != "win32":
    from grp import getgrgid
    from pwd import getpwuid

log = alviss_backup.logging.log


def _match(query: str, tree: Tree) -> list[TreeNode]:
    """Parents come before their children."""
    root = tree.get_dir("")
    if not root:
        return []  # nothing has been backed up to this target yet
    query = query.rstrip("/")
    if not query:
        return [root]
    pattern = PathPattern(query)
    # it contains the same paths again, ** only searches it on request
    skip_archive = any_depth in pattern.parts and pattern.parts[0] != archive_directory
    result: list[TreeNode] = [root] if pattern.is_match(pattern.start()) else []

    def search(directory: DirNode, progress: frozenset[int]):
        for node in tree.children(directory):
            if skip_archive and node.path == archive_directory:
                continue
            next_progress = pattern.advance(progress, posixpath.basename(node.path))
            if pattern.is_match(next_progress):
                result.append(node)
            if next_progress and isinstance(node, DirNode):
                search(node, next_progress)

    search(root, pattern.start())
    return result


def _ls_tree(tree: Tree, query: str) -> dict:
    matches: dict = {}
    complete: set[str] = set()  # directories which are listed with all of their content
    for node in _match(query, tree):
        if isinstance(node, DirNode):
            matches[node] = tree.children(node)
            complete.add(node.path)
        elif posixpath.dirname(node.path) not in complete:
            matches.setdefault(tree.parent(node.path), []).append(node)
    return matches


def print_matches(matches: dict, target_name: str):
    parent_dir: DirNode
    target_matches: list[TreeNode]
    for parent_dir, target_matches in matches.items():
        path = parent_dir.path
        if not path:
            path = "."
        table = Table(
            title=escape(f"\n{path} ({target_name})"),
            title_justify="left",
            caption=f"total {len(target_matches)}",
            caption_justify="left",
            box=box.SIMPLE,
            show_header=False,
            show_footer=False,
            show_edge=False,
            show_lines=False,
        )
        for node in target_matches:
            mtime = datetime.fromtimestamp(node.mtime)
            time_or_year = mtime.strftime("%H:%M") if mtime.year == datetime.now().year else f"{mtime.year}"
            columns = [
                stat.filemode(node.mode),
            ]
            if sys.platform != "win32" and node.uid is not None and node.gid is not None:
                columns += [
                    _user_name(node.uid),
                    _group_name(node.gid),
                ]
            columns += [
                format_size(node.size_on_disk or 0),
                mtime.strftime("%b"),
                mtime.strftime("%d"),
                time_or_year,
                escape(posixpath.basename(node.path)),
            ]
            table.add_row(*columns)
        alviss_backup.logging.stdout.print(table)


if sys.platform != "win32":

    def _user_name(uid: int) -> str:
        try:
            return getpwuid(uid).pw_name
        except KeyError:
            return str(uid)

    def _group_name(gid: int) -> str:
        try:
            return getgrgid(gid).gr_name
        except KeyError:
            return str(gid)


@app.command()
def ls(
    state_file: common_arg_state_file,
    query: Annotated[
        str | None,
        typer.Argument(
            help="Path to list, relative to the target root. Each part may use the wildcards *, ? and [...], "
            "and ** stands for any number of directories."
        ),
    ] = None,
    include_archived: Annotated[bool, typer.Option("--include-archived")] = False,
    at_date: Annotated[
        datetime | None,
        typer.Option(
            "--at-date",
            show_default=False,
            help="List the files as they were at this local time, at their paths in the source. These are the ones which "
            "restore --at-date would restore. Cannot be combined with --include-archived.",
        ),
    ] = None,
):
    if at_date and include_archived:
        raise typer.BadParameter("cannot be combined with --include-archived", param_hint="--at-date")
    state: State = init_state(state_file)
    if not query:
        query = "/"

    query = query.strip("'").replace("\\", "/").lstrip("/")
    log.debug(f"Searching for {query}")
    plan: alviss_backup.restore.RestorePlan | None = None
    if at_date:
        selection = alviss_backup.restore.RestoreSelection([query] if query else None)
        plan = alviss_backup.restore.create_plan(state, selection, at_date)
    for target in state.targets:
        tree = alviss_backup.restore.create_plan_tree(plan, target) if plan else target
        matches = _ls_tree(tree, query)
        if include_archived:
            matches.update(_ls_tree(target, archive_directory + "/*/" + query))
        print_matches(matches, target.name)
