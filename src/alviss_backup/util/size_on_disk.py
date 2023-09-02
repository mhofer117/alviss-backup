import math
import os
import sys

from .disk_block_size import disk_block_size


def size_on_disk(filepath: str, os_stat: os.stat_result) -> int:
    if os_stat.st_size == 0:
        return 0
    if sys.platform == "win32":
        return _win32_size_on_disk(filepath, os_stat)
    if hasattr(os_stat, "st_blocks"):
        calculated_size_on_disk: int = os_stat.st_blocks * 512
        if calculated_size_on_disk > 0 or os_stat.st_size == 0:
            return calculated_size_on_disk
    block_size: int = disk_block_size(filepath, os_stat)
    return block_size * math.ceil(os_stat.st_size * 1.0 / block_size)


def _win32_size_on_disk(filepath: str, os_stat: os.stat_result) -> int:
    cluster_size = disk_block_size(filepath, os_stat)
    return cluster_size * math.ceil(os_stat.st_size * 1.0 / cluster_size)
