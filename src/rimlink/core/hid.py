"""Reads HID report descriptors far enough to decode input reports."""
from dataclasses import dataclass

BUTTON_PAGE, DESKTOP_PAGE = 0x09, 0x01

# item tags from the HID specification
GLOBALS = {0x04: "page", 0x14: "min", 0x74: "size", 0x84: "id", 0x94: "count"}
LOGICAL_MIN, PUSH, POP = 0x14, 0xA4, 0xB4
USAGE, USAGE_MIN, USAGE_MAX = 0x08, 0x18, 0x28
INPUT, LONG_ITEM = 0x80, 0xFE


@dataclass(frozen=True)
class Field:
    page: int
    usage: int
    offset: int  # bits, from the start of the report as read from hidraw
    size: int  # bits
    signed: bool

    def read(self, report):
        value = int.from_bytes(report, "little") >> self.offset & (1 << self.size) - 1
        if self.signed and value >> (self.size - 1):
            value -= 1 << self.size
        return value


def _items(descriptor):
    """Yields the tag and data bytes of every short item."""
    i = 0
    while i < len(descriptor):
        prefix = descriptor[i]
        if prefix == LONG_ITEM:  # nothing here needs those
            i += 3 + descriptor[i + 1]
            continue
        size = (0, 1, 2, 4)[prefix & 3]
        yield prefix & 0xFC, descriptor[i + 1:i + 1 + size]
        i += 1 + size


def _variables(glob, usages, at):
    """The fields of one variable input item that starts at bit `at`."""
    count = glob["count"]
    if glob["page"] == BUTTON_PAGE:  # Fanatec puts other data in the bits after the last button
        count = min(count, len(usages))
    for n in range(count):
        usage = usages[min(n, len(usages) - 1)]  # the last usage repeats
        yield Field(usage >> 16 or glob["page"], usage & 0xFFFF, at + n * glob["size"], glob["size"],
                    glob["min"] < 0)


def input_fields(descriptor):
    """Returns the input fields per report id, with 0 for unnumbered reports.

    Padding and array items are left out."""
    fields, offsets, stack = {}, {}, []
    glob = dict.fromkeys(GLOBALS.values(), 0)
    usages, usage_min = [], None
    for tag, raw in _items(descriptor):
        value = int.from_bytes(raw, "little", signed=tag == LOGICAL_MIN)
        if tag in GLOBALS:
            glob[GLOBALS[tag]] = value
        elif tag == PUSH:
            stack.append(dict(glob))
        elif tag == POP:
            glob = stack.pop()
        elif tag == USAGE:
            usages.append(value)
        elif tag == USAGE_MIN:
            usage_min = value
        elif tag == USAGE_MAX and usage_min is not None:
            usages.extend(range(usage_min, value + 1))
        elif tag & 0x0C == 0:  # a main item ends the usage list
            if tag == INPUT:
                rid = glob["id"]
                at = offsets.get(rid, 8 if rid else 0)  # the id takes the first byte
                if value & 0x03 == 0x02 and usages:  # data and variable
                    fields.setdefault(rid, []).extend(_variables(glob, usages, at))
                offsets[rid] = at + glob["size"] * glob["count"]
            usages, usage_min = [], None
    return fields
