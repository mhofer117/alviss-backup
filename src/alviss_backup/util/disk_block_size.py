import ctypes
import os
import sys
from pathlib import Path

_win32_cluster_size_cache: dict = {}


def disk_block_size(filepath: str, os_stat: os.stat_result) -> int:
    if sys.platform == "win32":
        return _win32_disk_block_size(filepath)
    if hasattr(os_stat, "st_blksize"):
        return os_stat.st_blksize
    raise Exception(f'Unable to calculate disk block size for {filepath}')


def _win32_disk_block_size(filepath: str) -> int:
    drive_root = Path(filepath).anchor
    if drive_root not in _win32_cluster_size_cache.keys():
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
