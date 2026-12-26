import json
import socket
import struct
import time

import pytest

from rimlink.backends.fanatec import sim
from rimlink.backends.fanatec.protocol import leds
from rimlink.backends.fanatec.service import models
from rimlink.backends.fanatec.service.service import Service
from rimlink.core.telemetry import LOST_AFTER, Feed, Telemetry
from rimlink.games import assetto, fake, forza

CAR = {"rpm": 7200, "gear": 3, "speed": 150, "in_pits": True, "limiter": True}


def write(folder, prefix, pages):
    for name, page in pages.items():
        (folder / (prefix + name)).write_bytes(page)


def test_assetto_corsa(tmp_path):
    game = assetto.AssettoCorsa(tmp_path)
    assert game.poll() is None
    write(tmp_path, "acpmf_", fake.assetto_pages(CAR, 1))
    assert game.poll() is None  # could be left over from an earlier game
    write(tmp_path, "acpmf_", fake.assetto_pages(CAR, 2))
    assert game.poll() == Telemetry("Assetto Corsa", True, 7200, 8000, "3", 150, True, True)
    assert game.poll() is None
    write(tmp_path, "acpmf_", fake.assetto_pages(CAR, 3, status=3))
    assert not game.poll().is_driving
    (tmp_path / "acpmf_static").write_bytes(b"short")
    assert game.poll() is None


def test_the_limiter_of_assetto_corsa_does_not_flicker(tmp_path):
    now, seen = [0.0], []
    game = assetto.AssettoCorsa(tmp_path, lambda: now[0])
    steps = [(0.0, False), (0.1, False), (0.2, True), (0.3, False), (0.4, True), (0.8, False), (1.0, False)]
    for number, (now[0], limiter) in enumerate(steps):
        write(tmp_path, "acpmf_", fake.assetto_pages({**CAR, "limiter": limiter}, number))
        found = game.poll()
        seen.append(found and found.limiter)
    assert seen == [None, False, True, True, True, True, False]


@pytest.mark.parametrize("number, gear", [(0, "R"), (1, "N"), (2, "1"), (9, "8")])
def test_assetto_corsa_gears(number, gear):
    assert assetto._gear(number) == gear


def test_assetto_corsa_evo(tmp_path):
    game = assetto.AssettoCorsaEvo(tmp_path)
    for number in (1, 2):
        pages = fake.assetto_pages(CAR, number)
        struct.pack_into("<i", pages["physics"], 0x24C, 9000)
        pages["graphics"][0xC30] = number - 1
        write(tmp_path, "acevo_pmf_", pages)
        found = game.poll()
    assert found == Telemetry("Assetto Corsa EVO", True, 7200, 9000, "3", 150, True, True)


@pytest.mark.parametrize("size, name", [(311, "Forza Motorsport"), (331, "Forza Motorsport"),
                                        (324, "Forza Horizon")])
def test_forza(size, name):
    assert forza.parse(fake.forza_packet(CAR, size)) == Telemetry(name, True, 7200, 8000, "3", 150)


def test_strange_packets_are_ignored():
    broken = bytearray(fake.forza_packet(CAR))
    struct.pack_into("<f", broken, forza.RPM, float("nan"))
    assert [forza.parse(packet) for packet in (b"", b"x" * 232, bytes(broken))] == [None] * 3


def test_forza_gives_the_newest_packet_and_shares_no_port():
    game = forza.Forza(port=0)
    assert game.poll() is None
    other = forza.Forza(port=game.port)
    other.poll()
    assert other.is_blocked and not game.is_blocked
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as out:
        for rpm in (1000, 2000):
            out.sendto(fake.forza_packet({**CAR, "rpm": rpm}), ("127.0.0.1", game.port))
    seen, end = None, time.monotonic() + 2
    while not (seen and seen.rpm == 2000) and time.monotonic() < end:  # packets take a moment
        seen = game.poll() or seen
    assert seen.rpm == 2000
    game.close()


class Source:
    news = None

    def poll(self):
        if isinstance(self.news, Exception):
            raise self.news
        return self.news

    def close(self):
        pass


def test_the_first_game_stays_until_it_is_gone():
    now, seen = [0.0], []
    first, second = Source(), Source()
    feed = Feed([first, second], seen.append, lambda: now[0])
    one, two = Telemetry("one"), Telemetry("two")
    second.news = two
    feed.poll()
    first.news = one
    feed.poll()
    assert seen == [two]
    second.news = OSError()
    now[0] = LOST_AFTER / 2
    feed.poll()
    assert seen == [two]
    now[0] = LOST_AFTER + 0.1
    feed.poll()
    assert seen == [two, None, one]
    first.news = None
    now[0] *= 3
    feed.poll()
    assert seen == [two, None, one, None]


def test_the_fake_game_uses_every_gear_and_the_pits():
    cars = [fake.car_at(t / 10) for t in range(230)]
    assert {car["gear"] for car in cars} == {1, 2, 3, 4, 5, 6}
    assert any(car["limiter"] for car in cars) and max(car["rpm"] for car in cars) > 7500


def test_the_fake_game_leaves_a_real_one_alone(tmp_path):
    (tmp_path / "acpmf_graphics").write_bytes(b"real")
    with pytest.raises(FileExistsError):
        fake.play_assetto(1, tmp_path)
    assert [path.name for path in tmp_path.iterdir()] == ["acpmf_graphics"]
    assert (tmp_path / "acpmf_graphics").read_bytes() == b"real"


class Wheel:
    def __init__(self, folder):
        self.sent, self.published = [], []
        self.service = Service(lambda topic, body: self.published.append((topic, body)),
                               lambda _key, report: self.sent.append(report), folder)
        self.device = sim.SimTransport(sim.SimBase())
        self.service.device_added("sim", self.device)
        while report := self.device.read(0):
            self.service.report("sim", report)
        self.sent.clear()

    def act(self, action, **values):
        self.service.message(json.dumps({"Action": action, "Message": json.dumps(values)}))

    def open(self, page):
        self.service.message(json.dumps({"Action": "SetPageContext", "Message": page}))

    def play(self, rpm=8000, driving=True, **values):
        self.service.telemetry(Telemetry("Game", driving, rpm, 8000, **{"gear": "3", **values}))
        self.service.tick()

    @property
    def lit(self):
        self.service.tick()
        return sum(map(bool, models.rev_leds(self.service.base.leds)["Shown"]))


@pytest.fixture
def wheel(tmp_path):
    return Wheel(tmp_path)


def test_games_do_not_touch_the_lights_unless_switched_on(wheel):
    wheel.play()
    assert (wheel.lit, wheel.sent) == (0, [])


def test_a_game_controls_the_lights_on_every_page(wheel):
    wheel.act("RevLedsChange", Name="live", Value=1)
    wheel.open("home")
    wheel.play(rpm=6800)  # 85 percent
    assert wheel.lit == 3
    wheel.act("RevLedsChange", Name="inRpm", Value=1)
    assert wheel.lit == 2  # above 6500 and 6700
    wheel.play(in_pits=True)
    assert wheel.lit == 4
    wheel.play(driving=False)
    assert wheel.lit == 0


def test_the_window_only_hears_of_the_lights_while_it_shows_them(wheel):
    wheel.act("RevLedsChange", Name="live", Value=1)
    wheel.open("home")
    wheel.published.clear()
    wheel.play(rpm=6800)
    assert wheel.sent and models.REV_LEDS not in dict(wheel.published)
    wheel.open("revleds")
    assert sum(map(bool, dict(wheel.published)[models.REV_LEDS]["Shown"])) == 3
    wheel.play(rpm=8000)
    assert dict(wheel.published)[models.REV_LEDS] == models.rev_leds(wheel.service.base.leds)


def test_the_lights_go_out_once_when_the_game_is_gone(wheel):
    wheel.act("RevLedsChange", Name="live", Value=1)
    wheel.play(rpm=6800)
    wheel.sent.clear()
    wheel.service.telemetry(None)
    for _ in range(3):
        wheel.service.tick()
    assert len(wheel.sent) == 1 and leds.is_command(wheel.sent[0])


def test_trying_the_settings_comes_before_the_game(wheel):
    wheel.act("RevLedsChange", Name="live", Value=1)
    wheel.open("revleds")
    wheel.play(rpm=8000)
    wheel.act("RevLedsTry", Revs=81)
    assert wheel.lit == 1
    wheel.act("RevLedsTry", Revs=0)
    wheel.play(rpm=6800)
    assert wheel.lit == 3


def test_a_failed_command_is_not_repeated_for_every_frame(wheel):
    wheel.act("RevLedsChange", Name="live", Value=1)
    wheel.play(rpm=6800)
    wheel.service.write_failed("sim", wheel.sent[-1])
    wheel.sent.clear()
    wheel.play(rpm=7500)
    assert wheel.sent == []
    wheel.service.telemetry(None)
    wheel.play(rpm=7500)
    assert wheel.sent


def test_the_defaults_keep_the_live_switch(wheel):
    wheel.act("RevLedsChange", Name="live", Value=1)
    wheel.act("RevLedsReset")
    assert wheel.service.base.leds.store.settings["live"] == 1
