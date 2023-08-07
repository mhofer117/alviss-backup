
def format_size(size: int) -> str:
    if abs(size) < 1_024:
        return "{} B".format(size)
    elif abs(size) < 1_048_576:
        return "{:.2f} KB".format(size / 1_024.0)
    elif abs(size) < 1_073_741_824:
        return "{:.2f} MB".format(size / 1_048_576.0)
    elif abs(size) < 1_099_511_627_776:
        return "{:.2f} GB".format(size / 1_073_741_824.0)
    elif abs(size) < 1_125_899_906_842_624:
        return "{:.2f} TB".format(size / 1_099_511_627_776.0)
    else:
        return "{:.2f} PB".format(size / 1_125_899_906_842_624.0)
