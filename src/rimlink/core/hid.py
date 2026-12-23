"""HID report descriptors: just enough to read input reports (no output or feature reports)."""
from dataclasses import dataclass

BUTTON_PAGE, DESKTOP_PAGE = 0x09, 0x01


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


def input_fields(descriptor):
    """-> {report id (0 = unnumbered): [Field]}. Padding and array items are skipped."""
    fields, offsets, stack = {}, {}, []
    glob = {"page": 0, "min": 0, "size": 0, "id": 0, "count": 0}
    usages, usage_min = [], None
    i = 0
    while i < len(descriptor):
        prefix = descriptor[i]
        if prefix == 0xFE:  # long item: skip
            i += 3 + descriptor[i + 1]
            continue
        size = (0, 1, 2, 4)[prefix & 3]
        raw = descriptor[i + 1:i + 1 + size]
        value = int.from_bytes(raw, "little")
        tag = prefix & 0xFC
        i += 1 + size
        if tag == 0x04:
            glob["page"] = value
        elif tag == 0x14:
            glob["min"] = int.from_bytes(raw, "little", signed=True)
        elif tag == 0x74:
            glob["size"] = value
        elif tag == 0x84:
            glob["id"] = value
        elif tag == 0x94:
            glob["count"] = value
        elif tag == 0xA4:
            stack.append(dict(glob))
        elif tag == 0xB4:
            glob = stack.pop()
        elif tag == 0x08:
            usages.append(value)
        elif tag == 0x18:
            usage_min = value
        elif tag == 0x28 and usage_min is not None:
            usages.extend(range(usage_min, value + 1))
        elif tag & 0x0C == 0:  # main item
            if tag == 0x80:
                rid = glob["id"]
                at = offsets.get(rid, 8 if rid else 0)
                if value & 0x03 == 0x02 and usages:  # data, variable
                    for n in range(glob["count"]):
                        usage = usages[min(n, len(usages) - 1)]
                        page = usage >> 16 or glob["page"]
                        fields.setdefault(rid, []).append(
                            Field(page, usage & 0xFFFF, at + n * glob["size"], glob["size"], glob["min"] < 0))
                offsets[rid] = at + glob["size"] * glob["count"]
            usages, usage_min = [], None
    return fields
