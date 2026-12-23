import math
import os

from .disk_block_size import disk_block_size


def size_on_disk(filepath: str, os_stat: os.stat_result) -> int:
    if os_stat.st_size == 0:
        return 0
    # the allocated blocks are exact, but not available on windows and zero e.g. for short symlinks
    blocks = getattr(os_stat, 'st_blocks', 0)
    if blocks:
        return blocks * 512  # st_blocks always counts 512 byte units, not blocks of the file system
    block_size = disk_block_size(filepath)
    return block_size * math.ceil(os_stat.st_size * 1.0 / block_size)
