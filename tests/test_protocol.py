import json
from pathlib import Path

import pytest

from rimlink.backends.fanatec.capture import specdiff
from rimlink.backends.fanatec.protocol import denylist, sysreport
from rimlink.backends.fanatec.protocol.devices import BaseType
from rimlink.core.redact import Redactor

SPEC = Path(__file__).resolve().parent.parent / ".local/rea/spec"


def frame(text):
    return bytes.fromhex(text).ljust(64, b"\0")


@pytest.mark.parametrize("report", ["01 f8 09 01 ff", "01 f8 09 01 fe", "00 fa 5f 01 ff",
                                    "01 f9 04 aa aa aa aa aa", "01 f9 04 bb bb bb bb bb"])
def test_dangerous_reports_are_refused(report):
    assert denylist.dangerous(frame(report))
    with pytest.raises(PermissionError):
        denylist.check(frame(report))


def test_windows_handshake_is_never_sent_but_not_dangerous():
    for text in ("01 ff ff ff ff ff ff ff", "01", "01 f1 f1 f1 f1 f1"):
        assert denylist.never_send(frame(text)) and not denylist.dangerous(frame(text))


def test_normal_reports_pass():
    for text in ("01 f8 09 01 17 01 32", "01 f9 05", "ff 03 00 01", "ff 01 02"):
        assert denylist.check(frame(text))


def test_system_report():
    data = bytearray(64)
    data[0:4] = b"\xff\x08\x0c\x00"
    data[5:9] = bytes([1, 2, 3, 4])
    data[24], data[25], data[38], data[49] = 9, 0xFF, 1, 2
    got = sysreport.parse(bytes(data))
    assert got.base_type is BaseType.CSDDPLUS
    assert (got.base_type_name, got.base_fw) == ("CSDDPLUS", "1.2.3.4")
    assert (got.rim_id, got.rim_variant, got.fullforce) == (9, -1, True)
    assert got.to_dict()["base_type_name"] == "CSDDPLUS"
    assert got == sysreport.parse(bytes(data))  # the capture relies on this to drop repeats
    assert sysreport.parse(frame("01 08")) is None


def test_redaction():
    r = Redactor(names=["alice", "RIG-PC"])
    msg = ('{"SerialNumber": "A1B2C3", "FirmwareVersion": "10.0.2.3", "Message": '
           '"{\\"Path\\": \\"C:\\\\\\\\Users\\\\\\\\alice\\\\\\\\x.pws\\", \\"ip\\": \\"10.0.0.2\\"}"}')
    out = r.payload(msg.encode())
    assert "A1B2C3" not in out and "alice" not in out and "10.0.0.2" not in out and "10.0.2.3" in out
    line = r.text(r"rig-pc alice@example.org 192.168.1.20 \\?\hid#vid_0eb7&pid_0020#7&abc123#{g}")
    assert line == r"<name> <email> <lan-ip> \\?\hid#vid_0eb7&pid_0020#<instance>#{g}"


def test_unknown_base_type_keeps_its_number():
    data = bytearray(64)
    data[0:4] = b"\xff\x08\x63\x00"
    got = sysreport.parse(bytes(data))
    assert (got.base_type, got.base_type_name) == (99, "?")
    assert json.loads(json.dumps(got.to_dict()))["base_type"] == 99


@pytest.mark.skipif(not SPEC.is_dir(), reason="spec not available (not part of the repository)")
def test_no_spec_vector_is_dangerous():
    vectors, _ = specdiff.load_vectors(SPEC)
    checked = 0
    for v in vectors:
        if v["kind"] in ("hid-out", "feature"):
            for pat in specdiff.parse_pattern(v.get("bytes", "")) or []:
                data = bytes(t if isinstance(t, int) and t >= 0 else 0x55 for t in pat["toks"])
                assert not denylist.dangerous(data), v["id"]
                checked += 1
    assert checked > 100
