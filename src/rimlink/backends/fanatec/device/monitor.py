"""Turn input reports into readable changes."""
from ....core import hid
from ..protocol import sysreport

AXIS_NAMES = {0x30: "x", 0x31: "y", 0x32: "z", 0x33: "rx", 0x34: "ry", 0x35: "rz", 0x36: "slider",
              0x37: "dial", 0x39: "hat"}


class Decoder:
    def __init__(self, descriptor):
        self.fields = hid.input_fields(descriptor)
        self.numbered = any(self.fields)
        self.state = {}

    def feed(self, report):
        """Returns the new value of everything this report changed, by name."""
        system = sysreport.parse(report)
        if system:
            values = {k: v for k, v in system.to_dict().items() if k != "base_type"}
        else:
            fields = self.fields.get(report[0] if self.numbered else 0, [])
            buttons = [f for f in fields if f.page == hid.BUTTON_PAGE]
            values = {AXIS_NAMES[f.usage]: f.read(report) for f in fields
                      if f.page == hid.DESKTOP_PAGE and f.usage in AXIS_NAMES}
            if buttons:
                values["buttons"] = [f.usage for f in buttons if f.read(report)]
        changed = {k: v for k, v in values.items() if self.state.get(k) != v}
        self.state.update(changed)
        return changed
