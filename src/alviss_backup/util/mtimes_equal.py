# granularities in seconds of file systems with coarse times: FAT, HFS+ and some network shares, exFAT, others
_coarse_granularities = (2.0, 1.0, 0.01, 0.001)
# times are stored as float, which cannot hold nanoseconds. NTFS only stores multiples of 100 ns
_precision = 1e-6


def mtimes_equal(copy_mtime: float, original_mtime: float) -> bool:
    """
    Compares the modification time of a copy to the one of its original. A difference is only tolerated if the file system
    of the copy may be responsible for it, which is the case if the time of the copy is a multiple of its granularity.
    """
    tolerance = _precision
    for granularity in _coarse_granularities:
        multiple = copy_mtime / granularity
        if abs(multiple - round(multiple)) * granularity <= _precision:
            tolerance += granularity
            break
    return abs(copy_mtime - original_mtime) <= tolerance
