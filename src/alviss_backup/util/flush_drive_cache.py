import logging
import sys

if sys.platform == "darwin":
    import fcntl

log = logging.getLogger("rich")


def flush_drive_cache(path: str):
    """On macOS, fsync leaves data in the cache of the drive. F_FULLFSYNC on any file flushes this whole cache."""
    if sys.platform == "darwin":
        try:
            with open(path, "r+b") as f:
                fcntl.fcntl(f.fileno(), fcntl.F_FULLFSYNC)
        except OSError as error:
            log.warning(f"could not flush the drive cache: {error}")
