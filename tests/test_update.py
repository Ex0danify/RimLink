import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from rimlink.core import update

OLD, NEW, LOCAL = "a" * 40, "b" * 40, "c" * 40


@pytest.fixture
def github(monkeypatch):
    """Knows two commits and answers with the text in latest."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            name = self.path.rsplit("/", 1)[1]
            text = self.server.latest if name == "master" else name
            self.send_response(200 if text != LOCAL else 422)
            self.end_headers()
            self.wfile.write(text.encode())

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.latest = NEW
    threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    monkeypatch.setenv("RIMLINK_COMMIT_URL", "http://127.0.0.1:%d/commits/master" % server.server_port)
    yield server
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("installed, expected", [
    (NEW, "current"), (OLD, "available"), ("unknown", "available"),
    (LOCAL, "unpublished"), (OLD + "-modified", "unpublished")])
def test_only_an_older_version_gets_the_update(github, installed, expected):
    assert update.look(installed) == expected


def test_a_strange_answer_is_not_a_version(github):
    github.latest = "<html>"
    with pytest.raises(ValueError):
        update.look(OLD)


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """An installed RimLink. Returns a function that decides what its setup.sh does."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    program = tmp_path / "rimlink"
    (program / "venv").mkdir(parents=True)
    (program / "commit").write_text(OLD)
    monkeypatch.setattr(sys, "prefix", str(program / "venv"))

    def script(text):
        (program / "setup.sh").write_text(text)
    script("exit 0")
    return script


@pytest.fixture
def create():
    pytest.importorskip("PySide6.QtCore")
    from PySide6.QtCore import QCoreApplication

    from rimlink.ui.updater import Updater
    app = QCoreApplication.instance() or QCoreApplication([])

    def wait(updater, state):
        deadline = time.monotonic() + 10
        while updater.state != state and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert updater.state == state
    return Updater, wait


def test_a_development_copy_cannot_update(create):
    updater = create[0]()
    updater.check()
    updater.install()
    assert updater.state == "hidden"


@pytest.mark.skipif(sys.platform != "linux", reason="setup.sh is for Linux")
def test_check_update_fail_and_try_again(github, installed, create):
    updater, wait = create[0](), create[1]
    updater.install()
    assert updater.state == "idle"  # there is nothing to install yet
    updater.check()
    wait(updater, "available")

    installed('echo "no space left"; exit 1')
    updater.install()
    assert updater.isBusy and updater.locksPages
    wait(updater, "failed")
    assert (updater.output, updater.locksPages) == ("no space left", False)

    # a question would wait forever, so there must be nobody to ask
    installed('[[ "$1" == --update ]] && ! read -r && echo "  step"')
    updater.install()
    wait(updater, "done")
    assert (updater.step, updater.locksPages) == ("step", True)


def test_the_check_can_be_repeated(github, installed, create):
    updater, wait = create[0](), create[1]
    github.latest = OLD
    updater.check()
    wait(updater, "current")
    github.latest = NEW
    updater.check()
    wait(updater, "available")
    github.latest = ""
    updater.check()
    wait(updater, "unreachable")
