"""The client against a real Mosquitto, the broker the Fanatec app ships. Skipped without it."""
import os
import shutil
import socket
import subprocess
import time

import pytest
from paho.mqtt import client as paho
from paho.mqtt import publish

from rimlink.core.mqtt import Subscriber

MOSQUITTO = shutil.which(os.environ.get("MOSQUITTO", "mosquitto"))
PASSWD = shutil.which(os.environ.get("MOSQUITTO_PASSWD", "mosquitto_passwd"))
pytestmark = pytest.mark.skipif(not (MOSQUITTO and PASSWD), reason="mosquitto is not installed")


def wait_for(condition, seconds=15):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.05)


class Broker:
    def __init__(self, folder):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        passwords = folder / "passwords"
        for flags, user in ((["-c", "-b"], "sub_client"), (["-b"], "pub_client")):
            subprocess.run([PASSWD, *flags, passwords, user, "password"], check=True, capture_output=True)
        self.config = folder / "mosquitto.conf"
        self.config.write_text("listener %d 127.0.0.1\nallow_anonymous false\npassword_file %s\n"
                               % (self.port, passwords))
        self.process = None

    def start(self):
        self.process = subprocess.Popen([MOSQUITTO, "-c", self.config], stderr=subprocess.DEVNULL)

        def listening():
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=1).close()
            except OSError:
                return False
            return True

        wait_for(listening)

    def stop(self):
        self.process.terminate()
        self.process.wait(10)

    def publish(self, topic, payload):
        publish.single(topic, payload, qos=1, hostname="127.0.0.1", port=self.port,
                       auth={"username": "pub_client", "password": "password"})


@pytest.fixture
def broker(tmp_path):
    b = Broker(tmp_path)
    b.start()
    yield b
    b.stop()


def test_receives_every_topic_and_publishes_nothing(broker):
    seen, got = [], []
    observer = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id="observer")
    observer.username_pw_set("sub_client", "password")
    observer.on_connect = lambda c, *_: c.subscribe("#")
    observer.on_message = lambda _c, _u, m: seen.append(m.topic)
    subscribed = []
    observer.on_subscribe = lambda *_: subscribed.append(True)
    observer.connect("127.0.0.1", broker.port)
    observer.loop_start()
    wait_for(lambda: subscribed)

    sub = Subscriber(lambda t, topic, raw: got.append((topic, raw)), port=broker.port)
    sub.connect()
    broker.publish("HW_UI_DeviceInfo_GET", '{"a": 1}')
    wait_for(lambda: got and seen)
    sub.stop()
    observer.disconnect()
    observer.loop_stop()
    assert got == [("HW_UI_DeviceInfo_GET", b'{"a": 1}')]
    assert seen == ["HW_UI_DeviceInfo_GET"] and not sub.gaps


def test_wrong_password_is_reported(broker):
    with pytest.raises(ConnectionError, match="refused"):
        Subscriber(lambda *_: None, port=broker.port, password="wrong").connect()


def test_reconnects_and_resubscribes(broker):
    got = []
    sub = Subscriber(lambda t, topic, raw: got.append(topic), port=broker.port)
    sub.connect()
    broker.stop()
    wait_for(lambda: sub.gaps)
    broker.start()

    def arrived():
        broker.publish("again", "x")
        time.sleep(0.2)
        return got

    wait_for(arrived)
    sub.stop()
    assert len(sub.gaps) == 1
