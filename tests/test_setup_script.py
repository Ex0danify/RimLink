import os
import select
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "setup.sh"
pytestmark = pytest.mark.skipif(sys.platform != "linux" or not shutil.which("bash") or os.geteuid() == 0,
                                reason="needs Linux, bash and a normal user")


@pytest.fixture
def home(tmp_path):
    """Looks like an installed RimLink with saved files."""
    for path in (".local/share/rimlink/venv/bin/python", ".local/share/rimlink/commit", ".local/bin/rimlink",
                 ".config/rimlink/backups/slot.json"):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).touch()
    return tmp_path


def environment(home):
    return {"HOME": str(home), "PATH": "/usr/bin:/bin", "TERM": "xterm"}


def uninstall(home, answer):
    """Answers every question the same way, in a terminal of its own."""
    import pty

    script = home / "setup.sh"
    # the rule of this computer has nothing to do with the test
    script.write_text(SCRIPT.read_text().replace('RULE="/etc/udev', 'RULE="$HOME/etc/udev'))
    terminal, inside = pty.openpty()
    process = subprocess.Popen(["bash", str(script), "--uninstall"], env=environment(home), stdin=inside,
                               stdout=inside, stderr=inside)
    os.close(inside)
    output, is_answered, deadline = b"", False, time.monotonic() + 10
    while time.monotonic() < deadline:
        if not select.select([terminal], [], [], 0.2)[0]:
            continue
        try:
            output += os.read(terminal, 4096)
        except OSError:  # it has ended
            break
        if b"Delete them too?" in output and not is_answered:
            os.write(terminal, answer)
            is_answered = True
    os.close(terminal)
    return process.wait(5), output.decode(errors="replace")


@pytest.mark.parametrize("answer, is_kept", [(b"\r", True), (b"n\r", True), (b"y\r", False)])
def test_uninstall_deletes_the_saved_files_only_after_a_yes(home, answer, is_kept):
    status, output = uninstall(home, answer)
    assert (status, "Delete them too?" in output) == (0, True)
    assert not (home / ".local/share/rimlink").exists() and not (home / ".local/bin/rimlink").exists()
    assert (home / ".config/rimlink/backups/slot.json").exists() is is_kept


def test_uninstall_without_a_terminal_keeps_the_saved_files(home):
    done = subprocess.run(["bash", str(SCRIPT), "--uninstall"], env=environment(home), capture_output=True,
                          stdin=subprocess.DEVNULL)
    assert done.returncode == 0
    assert (home / ".config/rimlink/backups/slot.json").exists()


def test_a_failed_update_leaves_everything_in_place(home):
    before = sorted(home.rglob("*"))
    env = {**environment(home), "RIMLINK_COMMIT_URL": "file:///nowhere"}
    done = subprocess.run(["bash", str(SCRIPT), "--update"], env=env, capture_output=True,
                          stdin=subprocess.DEVNULL)
    assert done.returncode == 1
    assert sorted(home.rglob("*")) == before
