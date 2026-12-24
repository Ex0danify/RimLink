"""What each steering wheel rim can do, from the raw id the base reports."""
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

MODULES = {0: "none", 1: "PBME", 2: "PBMR"}


@dataclass(frozen=True)
class Rim:
    id: int  # the number the original app uses, 0 for no rim
    code: str
    name: str
    caps: frozenset


NO_RIM = Rim(0, "UNINITIALIZED", "", frozenset())


@lru_cache(maxsize=1)
def _table():
    return json.loads((Path(__file__).parent / "rims.json").read_text())


def name_of(rim_id):
    """The product name for the rim number the original app uses, or an empty string."""
    return next((rim["name"] for rim in _table().values() if rim["id"] == rim_id), "")


def lookup(raw_id, module=0):
    """The rim for the raw id the base reports."""
    if not raw_id:
        return NO_RIM
    entry = _table().get(str(raw_id))
    if not entry:
        return Rim(1, "UNKNOWN", "Fanatec Steering Wheel", frozenset())
    caps = entry["caps"].get(MODULES.get(module, "none"), [])
    return Rim(entry["id"], entry["code"], entry["name"], frozenset(caps))


def search(text):
    """Returns the raw id by product name for every rim that has all the words in its name."""
    words, found = set(text.lower().split()), {}
    for raw_id, rim in _table().items():
        if rim["name"].lower() == text.lower():
            return {rim["name"]: int(raw_id)}
        if words <= set(rim["name"].lower().split()):
            found.setdefault(rim["name"], int(raw_id))
    return found
