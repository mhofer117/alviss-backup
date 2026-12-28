from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer

from ._app import app, common_arg_root, common_arg_state_file


@app.command()
def restore(
    state_file: common_arg_state_file,
    root: common_arg_root = None,
    path: Annotated[Path | None, typer.Option()] = None,
    at_date: datetime | None = None,
):
    pass
