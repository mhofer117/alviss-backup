import fnmatch
import os
import stat
import sys
from datetime import date, datetime
from typing import Optional, List

import typer
from rich.table import Table, box
from typing_extensions import Annotated

import alviss_backup.logging
from alviss_backup.state import State, init_state, DirNode, TreeNode
from alviss_backup.util import format_size
from ._app import app, common_arg_state_file

if sys.platform != "win32":
    from grp import getgrgid
    from pwd import getpwuid

log = alviss_backup.logging.log


@app.command()
def ls(
    state_file: common_arg_state_file,
    query: Annotated[Optional[str], typer.Argument(
        help='Regex exclusions from archiving. matches will be deleted instead of archived!'
    )] = None,
):
    if not query:
        query = '/'

    query = query.strip('\'').replace('\\', '/')
    state: State = init_state(state_file)
    log.debug(f'Searching for {query}')
    for target in state.targets:
        matches: dict = {}
        if query.endswith('/'):
            node = target.get(query.rstrip('/'))
            if node and isinstance(node, DirNode):
                matches[node] = target.children(node)
        else:
            node_dir = target.get_dir(os.path.dirname(query))
            if not node_dir:
                log.debug(f'{os.path.dirname(query)} not found in {target.name}')
                continue
            for node in target.children(node_dir):
                if fnmatch.fnmatch(node.path, query):
                    if node and isinstance(node, DirNode):
                        matches[node] = target.children(node)
                    else:
                        if not matches.get(node_dir, None):
                            matches[node_dir] = []
                        matches[node_dir].append(node)
        parent_dir: DirNode
        target_matches: List[TreeNode]
        for parent_dir, target_matches in matches.items():
            path = parent_dir.path
            if not path:
                path = '.'
            table = Table(
                title=f'\n{path} ({target.name})',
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
                mtime = date.fromtimestamp(node.mtime)
                year = mtime.year
                if year == datetime.now().year:
                    year = mtime.strftime('%H:%M')
                columns = [
                    stat.filemode(node.mode),
                ]
                if sys.platform != "win32":
                    columns += [
                        getpwuid(node.uid).pw_name,
                        getgrgid(node.gid).gr_name,
                    ]
                columns += [
                    format_size(node.size_on_disk),
                    mtime.strftime('%b'),
                    mtime.strftime('%d'),
                    f'{year}',
                    os.path.basename(node.path),
                ]
                table.add_row(*columns)
            alviss_backup.logging.stdout.print(table)
