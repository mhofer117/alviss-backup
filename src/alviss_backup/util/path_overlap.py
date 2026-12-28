import os


def paths_overlap(first: str, second: str) -> bool:
    """True if the paths are the same directory or one of them is located inside the other."""
    first, second = (os.path.normcase(os.path.realpath(path)) for path in (first, second))
    try:
        return os.path.commonpath([first, second]) in (first, second)
    except ValueError:
        return False  # e.g. different drives on windows
