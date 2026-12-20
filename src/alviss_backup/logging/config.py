import logging

from rich.console import Console
from rich.logging import RichHandler

stdout: Console = Console(stderr=False)
stderr: Console = Console(stderr=True)

stdout_handler: RichHandler = RichHandler(level=logging.NOTSET, console=stdout,
                                          omit_repeated_times=False,
                                          show_path=False)
stdout_handler.addFilter(lambda rec: rec.levelno <= logging.INFO)
stderr_handler: RichHandler = RichHandler(level=logging.NOTSET, console=stderr,
                                          omit_repeated_times=False)
stderr_handler.addFilter(lambda rec: rec.levelno > logging.INFO)
logging.basicConfig(
    level=logging.DEBUG, format="%(message)s", datefmt="[%X]",
    handlers=[stdout_handler, stderr_handler]
)
log = logging.getLogger('rich')
