import io
import signal
import sys

from alviss_backup.cli import app


def _interrupt(signum, frame):
    # handle like ctrl+c, so that the same cleanup is done
    raise KeyboardInterrupt


def cli():
    # redirected output is not utf-8 on windows, escape file names it cannot encode instead of crashing
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")
    for name in ("SIGTERM", "SIGHUP", "SIGBREAK"):  # SIGHUP is unix only, SIGBREAK windows only
        signum = getattr(signal, name, None)
        if signum and signal.getsignal(signum) != signal.SIG_IGN:  # keeps nohup working
            signal.signal(signum, _interrupt)
    app()


if __name__ == "__main__":
    cli()
