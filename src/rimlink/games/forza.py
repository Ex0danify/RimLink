"""Forza Motorsport and Forza Horizon, which send "Data Out" packets over the network."""
import logging
import math
import socket
import struct
import time

from ..core.telemetry import Telemetry

PORT = 20888
RETRY_EVERY = 5.0  # seconds
# size of a packet -> name and how far the second half is shifted
KINDS = {311: ("Forza Motorsport", 0), 331: ("Forza Motorsport", 0), 324: ("Forza Horizon", 12)}
IS_RACE_ON, MAX_RPM, RPM, SPEED, GEAR = 0x00, 0x08, 0x10, 0xF4, 0x133
log = logging.getLogger(__name__)


def parse(packet):
    """Returns None for anything that is not a Forza packet."""
    if len(packet) not in KINDS:
        return None
    name, shift = KINDS[len(packet)]
    max_rpm, rpm = (struct.unpack_from("<f", packet, at)[0] for at in (MAX_RPM, RPM))
    speed = struct.unpack_from("<f", packet, SPEED + shift)[0]
    if not all(map(math.isfinite, (max_rpm, rpm, speed))):
        return None
    gear = packet[GEAR + shift]
    return Telemetry(name, is_driving=struct.unpack_from("<i", packet, IS_RACE_ON)[0] != 0,
                     rpm=max(0, round(rpm)), max_rpm=round(max_rpm) or None,
                     gear="R" if gear == 0 else "N" if gear > 10 else str(gear), speed=round(speed * 3.6))


class Forza:
    def __init__(self, port=PORT, clock=time.monotonic):
        self.port, self._clock = port, clock
        self._socket, self._retry = None, 0.0
        self.is_blocked = False  # another program uses the port

    def _open(self):
        if self._socket or self._clock() < self._retry:
            return
        self._retry = self._clock() + RETRY_EVERY
        fresh = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            fresh.bind(("127.0.0.1", self.port))
        except OSError as error:
            fresh.close()
            if not self.is_blocked:
                log.warning("cannot listen for Forza on port %d: %s", self.port, error)
            self.is_blocked = True
            return
        fresh.setblocking(False)
        self._socket, self.is_blocked = fresh, False
        self.port = fresh.getsockname()[1]

    def poll(self):
        self._open()
        latest = None
        while self._socket:
            try:
                latest = parse(self._socket.recv(2048)) or latest
            except BlockingIOError:
                break
        return latest

    def close(self):
        if self._socket:
            self._socket.close()
            self._socket = None
