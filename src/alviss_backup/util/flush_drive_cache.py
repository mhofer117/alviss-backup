import logging

try:
    import fcntl
except ImportError:  # windows
    fcntl = None

log = logging.getLogger("rich")


def flush_drive_cache(path: str):
    """On macOS, fsync leaves data in the cache of the drive. F_FULLFSYNC on any file flushes this whole cache."""
    if not hasattr(fcntl, 'F_FULLFSYNC'):
        return
    try:
        with open(path, 'r+b') as f:
            fcntl.fcntl(f.fileno(), fcntl.F_FULLFSYNC)
    except OSError as error:
        log.warning(f'could not flush the drive cache: {error}')
