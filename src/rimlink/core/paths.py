"""Where RimLink keeps things."""
import os
import sys
from pathlib import Path


def config_dir():
    """What belongs to the user. An update never touches it."""
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "rimlink"


def program_dir():
    """Where setup.sh installs RimLink."""
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "rimlink"


def installed_commit():
    """The commit setup.sh installed, or an empty string when run from anywhere else."""
    if Path(sys.prefix).resolve() != (program_dir() / "venv").resolve():
        return ""
    try:
        return (program_dir() / "commit").read_text(encoding="utf-8").strip()
    except OSError:
        return ""
