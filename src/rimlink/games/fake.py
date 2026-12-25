"""Pretends to be a game, so everything behind it can be tried without one."""
import socket
import struct
import time
from pathlib import Path

from . import assetto, forza

MAX_RPM, IDLE_RPM, TOP_GEAR = 8000, 3500, 6
GEAR_TIME, PIT_TIME = 3.0, 5.0  # seconds
RATE = 60


def car_at(t):
    """Returns the state of the car after t seconds. It pulls through the gears and then visits the pits."""
    t %= TOP_GEAR * GEAR_TIME + PIT_TIME
    if t >= TOP_GEAR * GEAR_TIME:
        return {"rpm": 4000, "gear": 2, "speed": 60, "in_pits": True,
                "limiter": t >= TOP_GEAR * GEAR_TIME + PIT_TIME / 2}
    gear, part = int(t // GEAR_TIME) + 1, t % GEAR_TIME / GEAR_TIME
    return {"rpm": round(IDLE_RPM + (MAX_RPM - IDLE_RPM) * part), "gear": gear,
            "speed": round(40 * (gear - 1 + part)), "in_pits": False, "limiter": False}


def forza_packet(car, size=324):
    packet, shift = bytearray(size), forza.KINDS[size][1]
    struct.pack_into("<i", packet, forza.IS_RACE_ON, 1)
    struct.pack_into("<f", packet, forza.MAX_RPM, MAX_RPM)
    struct.pack_into("<f", packet, forza.RPM, car["rpm"])
    struct.pack_into("<f", packet, forza.SPEED + shift, car["speed"] / 3.6)
    packet[forza.GEAR + shift] = car["gear"]
    return bytes(packet)


def assetto_pages(car, number, status=assetto.LIVE):
    physics, graphics, static = bytearray(4096), bytearray(4096), bytearray(4096)
    for page, at, value in (
            (physics, assetto.PACKET, number), (physics, assetto.GEAR, car["gear"] + 1),
            (physics, assetto.RPM, car["rpm"]), (physics, assetto.LIMITER, car["limiter"]),
            (graphics, assetto.STATUS, status), (graphics, assetto.AssettoCorsa.IN_PIT_LANE, car["in_pits"]),
            (static, assetto.AssettoCorsa.MAX_RPM, MAX_RPM)):
        struct.pack_into("<i", page, at, value)
    struct.pack_into("<f", physics, assetto.SPEED, car["speed"])
    return {"physics": physics, "graphics": graphics, "static": static}


def _drive(send, seconds):
    start, number = time.monotonic(), 0
    while (passed := time.monotonic() - start) < seconds:
        number += 1
        send(car_at(passed), number)
        time.sleep(1 / RATE)


def play_forza(seconds, port=forza.PORT):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as out:
        _drive(lambda car, _number: out.sendto(forza_packet(car), ("127.0.0.1", port)), seconds)


def play_assetto(seconds, folder=assetto.SHM):
    """Raises FileExistsError if a real game may be using the files."""
    files = {}
    try:
        for name in ("physics", "graphics", "static"):
            path = Path(folder) / (assetto.AssettoCorsa.prefix + name)
            files[name] = path, open(path, "xb", buffering=0)

        def send(car, number):
            for name, page in assetto_pages(car, number).items():
                files[name][1].seek(0)
                files[name][1].write(page)

        _drive(send, seconds)
    finally:
        for path, file in files.values():
            file.close()
            path.unlink(missing_ok=True)


GAMES = {"ac": play_assetto, "forza": play_forza}
