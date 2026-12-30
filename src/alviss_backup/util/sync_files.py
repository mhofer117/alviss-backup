import os
from concurrent.futures import ThreadPoolExecutor

from .flush_drive_cache import flush_drive_cache

# syncing many files at once is much faster than one after another
sync_threads = 64


def sync_files(paths: list[str]) -> dict[str, OSError | None]:
    """Writes the files to disk, returns the errors of the ones for which this failed."""
    if not paths:
        return {}
    with ThreadPoolExecutor(sync_threads) as pool:
        errors = {path: error for path, error in zip(paths, pool.map(_fsync, paths), strict=True) if error}
    synced = [path for path in paths if path not in errors]
    if synced:
        flush_drive_cache(synced[-1])
    return errors


def _fsync(path: str) -> OSError | None:
    try:
        with open(path, "r+b") as f:  # windows requires write access
            os.fsync(f.fileno())
    except OSError as error:
        return error
    return None
