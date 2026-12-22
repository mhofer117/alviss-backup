import os
import sys

import pidfile
import typer

from alviss_backup.cli import APP_NAME, app


def cli():
    try:
        app_dir = typer.get_app_dir(APP_NAME)
        if not os.path.isdir(app_dir):
            os.makedirs(app_dir, mode=0o700)
        pid = os.path.join(app_dir, "lock.pid")
        with pidfile.PIDFile(pid):
            app()
    except pidfile.AlreadyRunningError:
        print('Already running.', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    cli()
