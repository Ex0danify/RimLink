"""USB product ids, wheel base types and pedal types."""
from enum import IntEnum

VID = 0x0EB7

# Anything not listed is in an unknown state. Code that writes to devices must only write to these.
PIDS = {
    0x0001: "ClubSport Wheel Base V2", 0x0004: "ClubSport Wheel Base V2.5",
    0x0002: "CSL Elite Wheel Base (old PID)", 0x0005: "CSL Elite Wheel Base+ PS4",
    0x0006: "Podium DD1", 0x0007: "Podium DD2", 0x0011: "CSR Elite",
    0x0020: "DD base in PC mode (model in the system report)", 0x0197: "Porsche 911 wheel",
    0x038E: "ClubSport Wheel Base V1", 0x0E03: "CSL Elite Wheel Base PC",
    0x0E04: "CSL Elite+ (PS mode)", 0x0E05: "Podium DD1 (PS mode)", 0x0E06: "Podium DD2 (PS mode)",
    0x0E07: "GT DD Pro / CSL DD (PS mode)",
    0x1839: "ClubSport Pedals V1/V2", 0x183B: "ClubSport Pedals V3", 0x1A92: "ClubSport Shifter",
    0x1A93: "ClubSport Handbrake", 0x1A95: "CSL Elite Pedals", 0x6204: "CSL Elite Pedals LC",
    0x6205: "CSL Pedals Load Cell", 0x6206: "CSL Elite Pedals V2", 0x6207: "Podium Pedals",
}

class BaseType(IntEnum):
    """Wheel base model, as the base itself reports it."""

    UNINITIALIZED = 0
    CSWV2 = 1
    CSWV25 = 2
    CSLE_1_0 = 3
    CSLE_1_1 = 4
    CSLEPS4 = 5
    PDD1 = 6
    PDD1_PS4 = 7
    PDD2 = 8
    GTDDPRO = 9
    CSLDD = 10
    CSDD = 11
    CSDDPLUS = 12
    PDD25 = 13
    PDD25PLUS = 14
    MIATA = 15
    MIATAPS = 16


def product_name(pid):
    return PIDS.get(pid, "Unknown device or hardware state")
