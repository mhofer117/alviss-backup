from typing import Optional


def format_duration(duration: float, force: Optional[str] = None) -> str:
    if abs(duration) < 1 or force == 'ms':
        return "{:.2f}ms".format(duration * 1000)
    elif abs(duration) < 60 or force == 's':
        return "{:.2f}s".format(duration)
    elif abs(duration) < 3_600 or force == 'm':
        return "{:.0f}m".format(duration / 60.0) + " " + format_duration(duration, 's')
    elif abs(duration) < 86_400 or force == 'h':
        return "{:.0f}h".format(duration / 3_600.0) + " " + format_duration(duration, 'm')
    elif abs(duration) < 31_536_000 or force == 'd':
        return "{:.0f}h".format(duration / 86_400.0) + " " + format_duration(duration, 'h')
    else:
        return "{:.0f}y".format(size / 31_536_000.0) + " " + format_duration(duration, 'd')
