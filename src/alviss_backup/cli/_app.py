import logging
from pathlib import Path
from typing import Annotated

import typer

from alviss_backup.logging import log

common_arg_state_file = Annotated[
    Path, typer.Argument(exists=False, file_okay=True, dir_okay=False, writable=True, readable=True, resolve_path=True)
]
common_arg_root = Annotated[
    Path | None, typer.Option(exists=True, file_okay=False, dir_okay=True, writable=False, readable=True, resolve_path=True)
]
common_arg_excludes = Annotated[
    list[str] | None,
    typer.Option(
        "--exclude",
        show_default=False,
        help="Regex exclusions from backup, paths are written with / on all systems. Matches will be ignored during backup!",
    ),
]

APP_NAME = "alviss-backup"
app = typer.Typer(name=APP_NAME, no_args_is_help=True)


@app.callback()
def common_options(
    verbose: Annotated[
        bool | None, typer.Option("--verbose", "-v", help="verbose mode (loglevel DEBUG), default loglevel is INFO")
    ] = False,
    quiet: Annotated[
        bool | None, typer.Option("--quiet", "-q", help="quiet mode (loglevel WARN), default loglevel is INFO")
    ] = False,
):
    if verbose:
        log.setLevel(logging.DEBUG)
    elif quiet:
        log.setLevel(logging.WARNING)
    else:
        log.setLevel(logging.INFO)
