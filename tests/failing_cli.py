"""Runs alviss-backup, but fails right before one of its write operations. Without changes to the actual code.

usage: failing_cli.py ACTION WHERE ROOT ARGUMENTS...

ACTION     "kill" terminates the process immediately, like SIGKILL or a power loss
           "interrupt" does the same as ctrl+c
           "record" only writes the operations to the file WHERE
WHERE      the number of the write operation below ROOT, starting at 1,
           or the end of a path if a file is about to be renamed to it
"""

import os
import sys
from itertools import count

WRITE_EVENTS = {
    "os.chmod",
    "os.chown",
    "os.link",
    "os.mkdir",
    "os.remove",
    "os.rename",
    "os.rmdir",
    "os.symlink",
    "os.truncate",
    "os.utime",
}
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT

action, where, root = sys.argv[1:4]
del sys.argv[1:4]
root = os.path.normcase(root)
numbers = count(1)
operations = []


def fail():
    if action == "interrupt":
        raise KeyboardInterrupt
    os._exit(137)


def hook(event: str, args: tuple):
    if event == "open":
        path, _, flags = args
        if not isinstance(flags, int) or not flags & WRITE_FLAGS:
            return
    elif event in WRITE_EVENTS:
        path = args[0]
    else:
        return
    if not isinstance(path, str) or root not in os.path.normcase(path):
        return
    number = next(numbers)
    if action == "record":
        operations.append(f"{event} {path}\n")
    elif where.isdigit():
        if number == int(where):
            fail()
    elif event == "os.rename" and os.path.normcase(args[1]).endswith(os.path.normcase(where)):
        fail()


# before the hook is added, importing may write bytecode
from alviss_backup.main import cli  # ruff: ignore[E402]

sys.addaudithook(hook)
try:
    cli()
finally:
    if action == "record":
        content = "".join(operations)  # before opening the file, which may be recorded as well
        with open(where, "w", encoding="utf-8") as file:
            file.write(content)
