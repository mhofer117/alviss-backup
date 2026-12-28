import ctypes
import os
import sys
from pathlib import Path

_win32_cluster_size_cache: dict = {}


def disk_block_size(filepath: str) -> int:
    if sys.platform == "win32":
        return _win32_disk_block_size(filepath)
    # statvfs follows symlinks, which may be broken or lead to another file system, so query their directory instead
    if os.path.islink(filepath):
        filepath = os.path.dirname(filepath) or "."
    stats = os.statvfs(filepath)
    return stats.f_frsize or stats.f_bsize


if sys.platform == "win32":

    def _win32_disk_block_size(filepath: str) -> int:
        drive_root = Path(filepath).anchor
        if drive_root not in _win32_cluster_size_cache:
            sectors_per_cluster = ctypes.c_ulonglong(0)
            bytes_per_sector = ctypes.c_ulonglong(0)
            root_path_name = ctypes.c_wchar_p(drive_root)
            ctypes.windll.kernel32.GetDiskFreeSpaceW(
                root_path_name,
                ctypes.pointer(sectors_per_cluster),
                ctypes.pointer(bytes_per_sector),
                None,
                None,
            )
            _win32_cluster_size_cache[drive_root] = bytes_per_sector.value * sectors_per_cluster.value
        return _win32_cluster_size_cache[drive_root]
