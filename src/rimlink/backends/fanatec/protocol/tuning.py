"""The tuning menu of the wheel base. Positions are those of the input report `ff 03`."""
from dataclasses import dataclass

from .devices import BaseType

LENGTH = 64
SLOT = 2
STANDARD = 0x80  # mode bit in the slot byte
AUTO_SLOT = 1
SETUPS = 5
SEN_AUTO_RAW = 0x7E  # direct drive only


@dataclass(frozen=True)
class Setting:
    at: int
    high: int
    step: int = 1
    low: int = 0


SETTINGS = {
    "SEN": Setting(3, 2520, 90, 90), "FFB": Setting(4, 100), "FUL": Setting(22, 100),
    "NDP": Setting(13, 100), "NFR": Setting(14, 100), "NIN": Setting(21, 100), "INT": Setting(20, 20),
    "FEI": Setting(17, 100, 10), "FOR": Setting(10, 120, 10), "SPR": Setting(11, 120, 10),
    "DPR": Setting(12, 120, 10), "DRI": Setting(9, 3, 1, -5), "FFS": Setting(7, 1),
}
IN_TENS = ("FOR", "SPR", "DPR")  # stored divided by ten
STANDARD_LOWS = {"SEN": 180, "FFB": 5, "NDP": 25}

DIRECT_DRIVE = {
    0x0006: (BaseType.PDD1, BaseType.PDD1_PS4), 0x0007: (BaseType.PDD2,),
    0x0020: (BaseType.GTDDPRO, BaseType.CSLDD, BaseType.CSDD, BaseType.CSDDPLUS, BaseType.PDD25,
             BaseType.PDD25PLUS, BaseType.MIATA, BaseType.MIATAPS),
}
BELT = {0x0004: BaseType.CSWV25, 0x0005: BaseType.CSLEPS4}
PIDS = frozenset({*DIRECT_DRIVE, *BELT})  # devices we write to


def command(*head):
    return bytes(head).ljust(LENGTH, b"\0")


DESCRIBE = (command(0xFF, 0x08, 0x01, 0xFF), command(0xFF, 0x08, 0x02))
REQUEST = command(0xFF, 0x03, 0x02)
TOGGLE_MODE = command(0xFF, 0x03, 0x06)


def select(slot):
    return command(0xFF, 0x03, 0x01, slot)


@dataclass(frozen=True)
class Menu:
    direct: bool  # direct drive or belt
    sen_auto: int  # the angle that stands for AUTO
    auto_setup: bool
    fullforce: bool = False
    scaling: bool = False  # has FFS
    compatibility: bool = False

    def names(self, standard):
        hidden = {"DRI"} if self.direct else {"NDP", "NFR", "NIN", "INT"}
        if standard:
            hidden |= {"NFR", "NIN", "INT", "FEI", "FOR", "SPR", "DPR", "FFS"}
        if not self.fullforce:
            hidden.add("FUL")
        if not self.scaling:
            hidden.add("FFS")
        return [name for name in SETTINGS if name not in hidden]


def menu_for(pid, system):
    """Returns None for a base we do not know."""
    base = system.base_type
    if pid not in PIDS or not isinstance(base, BaseType):
        return None
    firmware = [int(part) for part in system.base_fw.split(".")]
    if BELT.get(pid) == base:
        legacy = firmware[0] | firmware[1] << 8  # a single version number
        return Menu(False, 910 if pid == 0x0004 else 1090, legacy >= 688, system.fullforce)
    compatibility = pid in BELT and base >= BaseType.PDD1
    if not compatibility and base not in DIRECT_DRIVE.get(pid, ()):
        return None
    legacy = base <= BaseType.PDD2 and firmware[3] == 0
    if base in (BaseType.CSLDD, BaseType.GTDDPRO):
        scaling = not system.boost_kit
    else:
        scaling = not system.fullforce
    return Menu(True, 2530, legacy or firmware[:2] >= [1, 1], system.fullforce, scaling, compatibility)


def is_report(data):
    return len(data) == LENGTH and data[0] == 0xFF and data[1] == 0x03


def is_standard(report):
    return bool(report[SLOT] & STANDARD)


def slot_of(report):
    return report[SLOT] & ~STANDARD


def setup_of(report, menu):
    """0 is the auto setup."""
    return slot_of(report) - menu.auto_setup


def limits(name, menu, standard):
    setting = SETTINGS[name]
    low, high, step = setting.low, setting.high, setting.step
    if name == "SEN":
        high = 1090 if standard and menu.sen_auto > 1090 else menu.sen_auto
        step = 90 if high > 1090 else 10
    if standard:
        low = STANDARD_LOWS.get(name, low)
        high = 0 if name == "DRI" else high
    return low, high, step


def decode(name, report, menu):
    raw = report[SETTINGS[name].at]
    if name == "SEN":
        return min((raw + 0x7F & 0xFF if menu.direct else raw) * 10, menu.sen_auto)
    if name == "DRI":
        return raw - 256 if raw > 127 else raw
    return raw * 10 if name in IN_TENS else raw


def encode(name, value, menu, standard=False):
    setting = SETTINGS[name]
    low, high, _ = limits(name, menu, standard)
    if name == "SEN":
        if value >= high:
            return SEN_AUTO_RAW if menu.direct else menu.sen_auto // 10
        tens = max(low, value) // 10
        return tens - 0x7F & 0xFF if menu.direct else tens
    value = min(max(value, low), high)
    if name in IN_TENS:
        return value // 10
    return value // setting.step * setting.step & 0xFF


def changed(report, values, menu):
    data = bytearray(report)
    for name, value in values.items():
        if value != decode(name, report, menu):
            data[SETTINGS[name].at] = encode(name, value, menu, is_standard(report))
    return bytes(data)


def write(report):
    """A write carries the same bytes as the report, one position later."""
    return bytes((0xFF, 0x03, 0x00, slot_of(report))) + report[SLOT + 1:LENGTH - 1]


def confirms(sent, report):
    return slot_of(report) == sent[SLOT + 1] and report[SLOT + 1:LENGTH - 1] == sent[SLOT + 2:]


def is_valid(report, menu):
    for name in menu.names(standard=False):
        low, high, _ = limits(name, menu, standard=False)
        if not low <= decode(name, report, menu) <= high:
            return False
    return True
