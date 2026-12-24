"""Saving into a folder the user picked."""
from itertools import count
from pathlib import Path
from urllib.parse import unquote, urlsplit


def local_folder(url):
    parts = urlsplit(url)
    if parts.scheme != "file":
        raise ValueError("not a local folder")
    return Path(unquote(parts.path))


def save_new(folder, name, suffix, write):
    """Calls write with the first free path. It has to raise FileExistsError instead of overwriting."""
    for number in count(1):
        path = Path(folder) / ("%s%s%s" % (name, "-%d" % number if number > 1 else "", suffix))
        try:
            write(path)
            return path
        except FileExistsError:
            pass
