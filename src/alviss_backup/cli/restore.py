from ._app import app, common_arg_state_file, common_arg_root, \
    common_arg_excludes


@app.command()
def restore(
    state_file: common_arg_state_file,
    root: common_arg_root = None,
    path: Annotated[str],
    from: Annotatef[Date] = date.now(),
    magic_files: Annotated[Optional[List[str]], typer.Option(
        "--magic-file",
        show_default=False,
        help='Magic files that mus' 
    )]
:
    pass
