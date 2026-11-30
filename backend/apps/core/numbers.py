def to_int(value, default=0):
    """Whole number from a form or query value; blank or junk input falls back to the default instead of crashing."""
    if value is None or value == "":
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default
