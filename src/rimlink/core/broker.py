"""Starts a private Mosquitto that only this computer can reach."""
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path

USERS = ("pub_client", "sub_client")  # the names and password the original apps expect
PASSWORD = "password"
DEFAULT_PORT = 1883


class BrokerError(RuntimeError):
    pass


def _listening(port):
    with socket.socket() as sock:
        return sock.connect_ex(("127.0.0.1", port)) == 0


class Broker:
    def __init__(self, port=DEFAULT_PORT):
        self.port = port
        self._folder = self._process = None

    def start(self):
        program = shutil.which("mosquitto") or shutil.which("mosquitto", path="/usr/sbin")
        passwd = shutil.which("mosquitto_passwd")
        if not program or not passwd:
            raise BrokerError("Mosquitto is not installed")
        if _listening(self.port):
            raise BrokerError("port %d is in use, choose another with --port" % self.port)
        self._folder = tempfile.TemporaryDirectory(prefix="rimlink-broker-")
        folder = Path(self._folder.name)
        for number, user in enumerate(USERS):
            create = [] if number else ["-c"]
            subprocess.run([passwd, "-b", *create, str(folder / "passwd"), user, PASSWORD], check=True,
                           capture_output=True)
        config = ["listener %d 127.0.0.1" % self.port, "allow_anonymous false",
                  "password_file %s" % (folder / "passwd")]
        (folder / "mosquitto.conf").write_text("\n".join(config) + "\n")
        with open(folder / "mosquitto.log", "wb") as output:
            self._process = subprocess.Popen([program, "-c", str(folder / "mosquitto.conf")],
                                             stdout=output, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 5
        while not _listening(self.port):
            if self._process.poll() is not None or time.monotonic() > deadline:
                said = (folder / "mosquitto.log").read_text(errors="replace").strip().splitlines()
                self.stop()
                raise BrokerError("\n".join(["Mosquitto did not start", *said[-5:]]))
            time.sleep(0.05)

    def stop(self):
        if self._process:
            self._process.terminate()
            self._process.wait(5)
            self._process = None
        if self._folder:
            self._folder.cleanup()
            self._folder = None
