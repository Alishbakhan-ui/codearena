"""Small display helpers shared by templates (judge_ui), tasks and JSON. No Django needed."""


def format_memory(kb):
    """
    Peak memory for display: "512 KB" below 1024 KB, "12.3 MB" (one decimal)
    from 1024 KB up. 0, None or anything unusable means "not measured": "–".
    """
    try:
        kb = int(kb or 0)
    except (TypeError, ValueError):
        return "–"
    if kb <= 0:
        return "–"
    if kb < 1024:
        return f"{kb} KB"
    return f"{kb / 1024:.1f} MB"
