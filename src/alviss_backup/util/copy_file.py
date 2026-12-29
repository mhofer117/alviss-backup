import os
import stat
from collections.abc import Callable


def copy_file(src: str, dst: str, size: int, mtime: float, progress: Callable[[int], None] | None = None):
    """Copies a file or symlink and sets its modification time, but not its permissions: the copy of a file is private.
    dst must not exist, nothing is left behind if this fails. The size is only used for buffering and progress."""
    try:
        if os.path.islink(src):
            # windows distinguishes links to directories, which is not detected if the target is not copied yet
            attributes = getattr(os.lstat(src), "st_file_attributes", 0)
            os.symlink(os.readlink(src), dst, target_is_directory=bool(attributes & stat.FILE_ATTRIBUTE_DIRECTORY))
            if progress:
                progress(size)
        else:
            # use 512 bytes up to 10MiB buffer size, depending on file size
            buffer_size = max(512, min(size, 10_485_760))
            with open(src, "rb") as fin, open(dst, "xb", opener=_open_private) as fout:
                while chunk := fin.read(buffer_size):
                    fout.write(chunk)
                    if progress:
                        progress(len(chunk))
        if not os.path.islink(dst):
            os.utime(dst, (mtime, mtime))  # should be (atime, mtime), but we don't care about atime
        elif os.utime in os.supports_follow_symlinks:
            os.utime(dst, (mtime, mtime), follow_symlinks=False)
    except BaseException:  # including interrupts
        if os.path.lexists(dst):
            os.remove(dst)
        raise


def _open_private(path: str, flags: int) -> int:
    # not readable by others until the permissions of the original are applied
    return os.open(path, flags, 0o600)
