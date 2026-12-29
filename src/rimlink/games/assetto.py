"""Assetto Corsa and Assetto Corsa EVO. Winecarte copies their shared memory to /dev/shm."""
import struct
import time
from pathlib import Path

from ..core.telemetry import Telemetry

SHM = Path("/dev/shm")
LIVE = 2  # the other states are off, replay and pause
LIMITER_HOLD = 0.5  # the game switches its limiter on and off all the time in the pit lane

# physics, the same in both games
PACKET, GEAR, RPM, SPEED, LIMITER = 0x00, 0x10, 0x14, 0x1C, 0xF8
STATUS = 0x04  # graphics, the same in both games


def _int(data, at):
    return struct.unpack_from("<i", data, at)[0]


def _gear(number):
    return {0: "R", 1: "N"}.get(number, str(number - 1))


class _Shared:
    name = prefix = ""
    sizes = {}  # how much we need of each file

    def __init__(self, folder=SHM, clock=time.monotonic):
        self._folder = Path(folder)
        self._clock = clock
        self._packet = self._limited_at = None

    def poll(self):
        pages = self._read()
        if not pages:
            self._packet = self._limited_at = None
            return None
        packet, before = _int(pages["physics"], PACKET), self._packet
        self._packet = packet
        # the files can outlive the game, only a changing number shows that it runs
        if before is None or packet == before:
            return None
        physics = pages["physics"]
        return Telemetry(
            self.name, is_driving=_int(pages["graphics"], STATUS) == LIVE,
            rpm=max(0, _int(physics, RPM)), max_rpm=self.max_rpm(pages) or None,
            gear=_gear(_int(physics, GEAR)), speed=round(struct.unpack_from("<f", physics, SPEED)[0]),
            in_pits=self.in_pits(pages), limiter=self._limiter(_int(physics, LIMITER)))

    def _limiter(self, is_on):
        now = self._clock()
        if is_on:
            self._limited_at = now
        return self._limited_at is not None and now - self._limited_at < LIMITER_HOLD

    def _read(self):
        pages = {}
        for name, size in self.sizes.items():
            try:
                with open(self._folder / (self.prefix + name), "rb") as file:
                    pages[name] = file.read(size)
            except OSError:
                return None
            if len(pages[name]) < size:
                return None
        return pages

    def close(self):
        pass


class AssettoCorsa(_Shared):
    name, prefix = "Assetto Corsa", "acpmf_"
    IN_PIT, IN_PIT_LANE, MAX_RPM = 0xA0, 0x114, 0x19C
    sizes = {"physics": 0xFC, "graphics": 0x118, "static": 0x1A0}

    def max_rpm(self, pages):
        return _int(pages["static"], self.MAX_RPM)

    def in_pits(self, pages):
        # other games of the series use the same file names but keep something else here
        return 1 in (_int(pages["graphics"], self.IN_PIT), _int(pages["graphics"], self.IN_PIT_LANE))


class AssettoCorsaEvo(_Shared):
    name, prefix = "Assetto Corsa EVO", "acevo_pmf_"
    MAX_RPM, IN_PIT, IN_PIT_LANE = 0x24C, 0xC2F, 0xC30
    sizes = {"physics": 0x250, "graphics": 0xC31}

    def max_rpm(self, pages):
        return _int(pages["physics"], self.MAX_RPM)

    def in_pits(self, pages):
        return any(pages["graphics"][self.IN_PIT:self.IN_PIT_LANE + 1])
