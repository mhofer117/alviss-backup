import fnmatch
import posixpath
import stat
import sys
from datetime import datetime
from typing import Annotated, Optional, List
from alviss_backup.constants import archive_directory

import typer
from rich.markup import escape
from rich.table import Table, box

import alviss_backup.logging
from alviss_backup.state import State, init_state, DirNode, TreeNode, BackupTarget
from alviss_backup.util import format_size
from ._app import app, common_arg_state_file

if sys.platform != "win32":
    from grp import getgrgid
    from pwd import getpwuid

log = alviss_backup.logging.log


def match(query: str, target: BackupTarget, root: Optional[DirNode] = None) -> List[TreeNode]:
    query_parts = query.rstrip('/').split('/')
    start_node: DirNode | None = root if root else target.get_dir('')
    if not start_node:
        return []  # nothing has been backed up to this target yet
    result: List[TreeNode] = []
    if query_parts:
        query_part = query_parts.pop(0)
        if query_part == '':
            return [start_node]
        for node in target.children(start_node):
            if fnmatch.fnmatch(posixpath.basename(node.path), query_part):
                if not query_parts:
                    result.append(node)
                elif isinstance(node, DirNode):
                    result += match('/'.join(query_parts), target, node)
    return result


def ls_target(target: BackupTarget, query: str) -> dict:
    matches: dict = {}
    for node in match(query, target):
        if node and isinstance(node, DirNode):
            matches[node] = target.children(node)
        else:
            parent = target.parent(node.path)
            if not matches.get(parent):
                matches[parent] = []
            matches[parent].append(node)
    return matches


def print_matches(matches: dict, target_name: str):
    parent_dir: DirNode
    target_matches: List[TreeNode]
    for parent_dir, target_matches in matches.items():
        path = parent_dir.path
        if not path:
            path = '.'
        table = Table(
            title=escape(f'\n{path} ({target_name})'),
            title_justify='left',
            caption=f'total {len(target_matches)}',
            caption_justify='left',
            box=box.SIMPLE,
            show_header=False,
            show_footer=False,
            show_edge=False,
            show_lines=False
        )
        for node in target_matches:
            mtime = datetime.fromtimestamp(node.mtime)
            time_or_year = mtime.strftime('%H:%M') if mtime.year == datetime.now().year else f'{mtime.year}'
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
                mtime.strftime('%b'),
                mtime.strftime('%d'),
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
    query: Annotated[Optional[str], typer.Argument(
        help='Path to list, relative to the target root. Each part may use the wildcards *, ? and [...]'
    )] = None,
    include_archived: Annotated[bool, typer.Option("--include-archived")] = False,
):
    state: State = init_state(state_file)
    if not query:
        query = '/'

    query = query.strip('\'').replace('\\', '/').lstrip('/')
    log.debug(f'Searching for {query}')
    for target in state.targets:
        matches = ls_target(target, query)
        if include_archived:
            matches.update(
                ls_target(target, archive_directory + '/*/' + query)
            )
        print_matches(matches, target.name)
