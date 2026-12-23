"""MQTT subscriber on top of paho-mqtt. Subscribe-only: it offers no way to publish."""
import os
import threading
import time

from paho.mqtt import client as paho


class Subscriber:
    """Calls on_message(time, topic, payload_bytes) for every topic; paho reconnects until stop()."""

    def __init__(self, on_message, host="127.0.0.1", port=1883, user="sub_client", password="password"):
        self.addr = (host, port)
        self.gaps = []  # times the connection dropped
        self._ready = threading.Event()
        self._refused = None
        self._stopping = False
        self._client = paho.Client(paho.CallbackAPIVersion.VERSION2,
                                   client_id="rimlink-capture-%d" % os.getpid())
        self._client.username_pw_set(user, password)
        self._client.reconnect_delay_set(1, 5)
        self._client.on_connect = self._connected
        self._client.on_subscribe = lambda *_: self._ready.set()
        self._client.on_disconnect = self._disconnected
        self._client.on_message = lambda _c, _u, msg: on_message(time.time(), msg.topic, msg.payload)

    def connect(self, timeout=5):
        """Connect and subscribe to everything; raises OSError if that does not work."""
        self._client.connect(*self.addr, keepalive=30)
        self._client.loop_start()
        if not self._ready.wait(timeout) or self._refused:
            self.stop()
            raise ConnectionError(self._refused or "no answer from the broker")

    def stop(self):
        self._stopping = True
        self._client.disconnect()
        self._client.loop_stop()

    def _connected(self, client, _userdata, _flags, reason, _properties):
        if reason.is_failure:
            self._refused = "broker refused the login: %s" % reason
            self._ready.set()
        else:
            client.subscribe("#")  # here, so a reconnect subscribes again

    def _disconnected(self, *_):
        if self._ready.is_set() and not (self._stopping or self._refused):
            self.gaps.append(time.time())
