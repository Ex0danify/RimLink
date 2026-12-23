"""The MQTT connection of the service and the UI. The capture tool has its own, subscribe-only."""
import json

from paho.mqtt import client as paho

from .broker import DEFAULT_PORT, PASSWORD


class Bus:
    """Calls on_message(topic, payload text) and on_connect() on paho's network thread."""

    def __init__(self, user, topics, on_message, on_connect=None, port=DEFAULT_PORT, will=None):
        self.port = port
        self._client = paho.Client(paho.CallbackAPIVersion.VERSION2, protocol=paho.MQTTv5)
        self._client.username_pw_set(user, PASSWORD)
        if will:
            self._client.will_set(will[0], json.dumps(will[1]))

        def connected(client, _userdata, _flags, reason, _properties):
            if reason.is_failure:
                return
            for topic in topics:  # here, so a reconnect subscribes again
                client.subscribe(topic)
            if on_connect:
                on_connect()

        self._client.on_connect = connected
        self._client.on_message = lambda _c, _u, m: on_message(m.topic, m.payload.decode("utf-8", "replace"))

    def start(self):
        self._client.connect_async("127.0.0.1", self.port)
        self._client.loop_start()

    def publish(self, topic, body):
        """Sends a JSON body and returns the text that went out."""
        text = json.dumps(body, separators=(",", ":"))
        self._client.publish(topic, text)
        return text

    def stop(self):
        self._client.disconnect()
        self._client.loop_stop()
