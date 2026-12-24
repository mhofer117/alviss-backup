import os
import signal
import sys

import pidfile
import typer

from alviss_backup.cli import APP_NAME, app


def _interrupt(signum, frame):
    # handle like ctrl+c, so that the same cleanup is done
    raise KeyboardInterrupt


def cli():
    # redirected output is not utf-8 on windows, escape file names it cannot encode instead of crashing
    if sys.stdout:
        sys.stdout.reconfigure(errors='backslashreplace')
    for name in ('SIGTERM', 'SIGHUP', 'SIGBREAK'):  # SIGHUP is unix only, SIGBREAK windows only
        signum = getattr(signal, name, None)
        if signum and signal.getsignal(signum) != signal.SIG_IGN:  # keeps nohup working
            signal.signal(signum, _interrupt)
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
