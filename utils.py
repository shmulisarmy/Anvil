import ctypes


def highlight_range(text: str, start: int, end: int) -> str:
    """Color text[start:end] red, using zero-based character offsets."""
    if not 0 <= start <= end <= len(text):
        raise ValueError("Range must be within the text")
    if start == end:
        return text
    return f"{text[:start]}\033[1;31m{text[start:end]}\033[0m{text[end:]}"



def object_from_id(object_id: int) -> object:
    return ctypes.cast(object_id, ctypes.py_object).value


def blue(text) -> str:
    return f"\033[1;34m{text}\033[0m"
