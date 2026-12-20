from datetime import datetime
from typing import Annotated

from ._app import app, common_arg_state_file, common_arg_root


@app.command()
def restore(
    state_file: common_arg_state_file,
    root: common_arg_root = None,
    path: Annotated[Path | None, typer.Option()] = None,
    at_date: datetime = date.now(),
):
    pass
