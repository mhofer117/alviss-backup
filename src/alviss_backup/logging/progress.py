from rich.progress import (
    DownloadColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)
from rich.table import Column


def create_copy_progress() -> Progress:
    """For tasks which are measured in bytes, with the fields suffix (current file), current, count and count_len."""
    return Progress(
        SpinnerColumn(),
        TextColumn(
            "{task.description} Processing {task.fields[suffix]}",
            table_column=Column(max_width=70, overflow="fold"),
            markup=False,
        ),  # file names are not markup
        TextColumn(
            "{task.fields[current]:{task.fields[count_len]}d}/{task.fields[count]}",
            style="progress.download",
        ),  # custom MofNCompleteColumn
        TaskProgressColumn(),
        TimeRemainingColumn(),
        DownloadColumn(binary_units=True),
        TransferSpeedColumn(),
        TimeElapsedColumn(),
        expand=True,
    )
