def format_size(size: int) -> str:
    if abs(size) < 1_024:
        return f"{size}B"
    elif abs(size) < 1_048_576:
        return f"{size / 1_024.0:.2f}KB"
    elif abs(size) < 1_073_741_824:
        return f"{size / 1_048_576.0:.2f}MB"
    elif abs(size) < 1_099_511_627_776:
        return f"{size / 1_073_741_824.0:.2f}GB"
    elif abs(size) < 1_125_899_906_842_624:
        return f"{size / 1_099_511_627_776.0:.2f}TB"
    else:
        return f"{size / 1_125_899_906_842_624.0:.2f}PB"
