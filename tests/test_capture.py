"""End to end without Windows: fake MQTT client, synthetic USB capture, scripted tester."""
import importlib.util
import io
import json
import re
import struct
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import dpkt
import pytest
from rich.console import Console

from rimlink import cli
from rimlink.backends.fanatec.capture import host, runner, usbpcap
from rimlink.backends.fanatec.capture import screen as screen_module
from rimlink.backends.fanatec.capture.screen import Screen
from rimlink.core.bundle import Bundle
from rimlink.core.pcap import PcapStream
from rimlink.core.redact import Redactor

SPEC = Path(__file__).resolve().parent.parent / ".local/rea/spec"
FAKE_USBPCAPCMD = Path(__file__).resolve().parent / "fake_usbpcapcmd.py"


class FakeSubscriber:
    """Stands in for the MQTT client; tests/test_mqtt.py covers the real one."""

    def __init__(self, on_message, **_):
        self.on_message, self.gaps = on_message, []

    def connect(self):
        pass

    def stop(self):
        pass

    def publish(self, topic, payload):
        self.on_message(time.time(), topic, payload.encode())


def usb_packet(bus, dev, ep, xfer, data, done, irp=1, stage=None):
    """USBPcap record: its header (no library builds that one) plus the data."""
    hlen = 27 if stage is None else 28
    head = struct.pack("<HQIHBHHBBI", hlen, irp, 0, 9, done, bus, dev, ep, xfer, len(data))
    if stage is not None:
        head += bytes([stage])
    return head + data


def device_descriptor(dev, vid, pid):
    desc = struct.pack("<BBHBBBBHHHBBBB", 18, 1, 0x200, 0, 0, 0, 64, vid, pid, 0, 0, 0, 3, 1)
    return usb_packet(1, dev, 0x80, 2, desc, 1, stage=3)


def write_pcap(path, t, fanatec=True):
    system = bytearray(64)
    system[0:3], system[24] = b"\xff\x08\x0a", 7
    packets = [
        device_descriptor(5, 0x0EB7, 0x0020),
        device_descriptor(6, 0x046D, 0xC31C),
        usb_packet(1, 5, 0x01, 1, bytes.fromhex("01f80901170125").ljust(64, b"\0"), 0),
        usb_packet(1, 5, 0x81, 1, bytes(system), 1),
        usb_packet(1, 6, 0x81, 1, b"SECRETKEY", 1),  # the keyboard
        usb_packet(1, 9, 0x81, 1, b"UNKNOWNDEV", 1),  # no descriptor seen
    ]
    if not fanatec:
        packets = packets[1:2] + packets[4:5]
    with open(path, "wb") as f:
        writer = dpkt.pcap.Writer(f, linktype=249, snaplen=65535)
        for packet_bytes in packets:
            writer.writepkt(packet_bytes, ts=t)


def fake_hubs(monkeypatch, folder, hubs):
    """hubs: {hub name: "base" | "keyboard" | "busy" | "silent"} -> USBPcapCMD stand-ins."""
    folder.mkdir()
    for name, kind in hubs.items():
        if kind in ("base", "keyboard"):
            write_pcap(folder / (name + ".pcap"), time.time(), fanatec=kind == "base")
        elif kind == "busy":
            (folder / (name + ".err")).write_text("Couldn't open device - 32\n")
        elif kind == "silent":  # running, but has written nothing
            (folder / (name + ".err")).write_text("")
            (folder / (name + ".hang")).write_text("")
    monkeypatch.setattr(usbpcap, "interfaces", lambda exe: [r"\\.\%s" % n for n in hubs])
    monkeypatch.setattr(usbpcap, "command", lambda exe, device: [sys.executable, str(FAKE_USBPCAPCMD),
                                                                  str(folder), device])


def run(tmp_path, monkeypatch, argv, tester):
    made = []
    monkeypatch.setattr(runner, "Subscriber",
                        lambda *a, **k: made.append(FakeSubscriber(*a, **k)) or made[-1])
    logs = tmp_path / "logs"
    logs.mkdir()
    log = logs / "OneFanatecLog-2026-12-23.log"
    log.write_text("old history\n")
    monkeypatch.setattr(host, "windows_version", lambda: "test")
    monkeypatch.setattr(runner, "SETTLE_SECONDS", 0)

    def ask(prompt):
        return tester(prompt, made[-1] if made else None, log)

    args = cli.parser().parse_args(["capture", "--log-dir", str(logs), "--out", str(tmp_path / "out"),
                                    *argv])
    code = runner.capture(args, ask=ask, say=lambda *_: None)
    files = list((tmp_path / "out").iterdir())
    assert code == 0 and len(files) == 1, files  # the raw folder is gone
    return Bundle.load(files[0])


def test_session_with_usb(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(usbpcap, "find_exe", lambda: "USBPcapCMD.exe")
    monkeypatch.setattr(usbpcap, "is_admin", lambda: True)
    fake_hubs(monkeypatch, tmp_path / "hubs", {"USBPcap1": "busy", "USBPcap2": "base"})

    def tester(prompt, broker, log):
        if "accept" in prompt:
            return "yes"
        if "SELECT ALL" in prompt:
            broker.publish("UI_HW_FanatecService_POST", log_settings(Info=True, Message=True))
        if "Type 'yes' to do" in prompt:
            return "yes"
        if prompt.strip().startswith("Do it now"):
            broker.publish("HW_UI_DeviceInfo_GET", '{"SerialNumber": "XYZ999"}')
            with log.open("a") as f:
                f.write("new line\n")
        return ""

    b = run(tmp_path, monkeypatch, ["--usb", "--sessions", "c"], tester)
    assert b.manifest["usb_sync_ok"] and not b.manifest["warnings"], b.manifest
    assert [(s["event"], s.get("text")) for s in b.steps if s["step"] == "S0-USB"] == [
        ("start", None), ("done", "USBPcap2: 0x0020 " + usbpcap.product_name(0x20))]
    hubs = {h["hub"]: h for h in b.manifest["usb_hubs"]}
    assert not hubs["USBPcap1"]["opened"] and "Couldn't open device - 32" in hubs["USBPcap1"]["errors"]
    assert hubs["USBPcap2"]["fanatec"] == ["0x0020"] and hubs["USBPcap2"]["unidentified_reports"] == 1
    assert [d["pid"] for d in b.manifest["devices"]] == ["0x0020"]
    assert b.manifest["system_reports"][0]["base_type_name"] == "CSLDD"
    assert {h["pid"] for h in b.hid} == {"0x0020"} and len(b.hid) == 2
    assert b.mqtt and "XYZ999" not in json.dumps(b.mqtt)
    replies = [m for m in b.mqtt if m["topic"] == "HW_UI_DeviceInfo_GET"]
    assert list(b.logs.values()) == ["new line\n" * len(replies)] and b.manifest["debug_logging"]
    assert [s["event"] for s in b.steps if s["step"] == "C-04"] == ["start", "done"]
    assert [s["event"] for s in b.steps if s["step"] == "C-01"] == ["start", "done"]
    assert "HW_UI_DeviceInfo_GET" in b.summary()
    if SPEC.is_dir():  # developer side: the bundle goes through the spec comparison
        bundle = next((tmp_path / "out").iterdir())
        capsys.readouterr()
        assert cli.main(["bundle", "check", str(bundle), "--spec", str(SPEC)]) == 0
        assert "clutch-bite-point-50" in capsys.readouterr().out


def test_usb_check_explains_and_lets_the_tester_go_on_without(tmp_path, monkeypatch):
    monkeypatch.setattr(usbpcap, "find_exe", lambda: "USBPcapCMD.exe")
    monkeypatch.setattr(usbpcap, "is_admin", lambda: True)
    monkeypatch.setattr(runner, "USB_CHECK_SECONDS", 0.5)
    fake_hubs(monkeypatch, tmp_path / "hubs", {"USBPcap1": "busy", "USBPcap2": "keyboard"})
    checks = []

    def tester(prompt, broker, log):
        if "accept" in prompt:
            return "yes"
        if "check again" in prompt:
            checks.append(prompt)
            return "" if len(checks) == 1 else "n"  # look once more, then give up
        if "SELECT ALL" in prompt:
            return "c"
        return "q" if "Run this section" in prompt else ""

    b = run(tmp_path, monkeypatch, ["--usb"], tester)
    assert len(checks) == 2 and not b.manifest["usb"] and not b.hid
    assert "USB recording switched off: no Fanatec device found" in b.manifest["warnings"]
    assert [(s["step"], s["event"]) for s in b.steps if s["step"] in ("S0-USB", "S0-SYNC")] == [
        ("S0-USB", "start"), ("S0-USB", "skip"), ("S0-SYNC", "skip")]
    hubs = {h["hub"]: h for h in b.manifest["usb_hubs"]}
    assert hubs["USBPcap2"]["opened"] and hubs["USBPcap2"]["devices"] == 1 and not hubs["USBPcap2"]["fanatec"]


def test_recorder_names_the_hub_with_the_base_and_why_others_record_nothing(tmp_path, monkeypatch):
    fake_hubs(monkeypatch, tmp_path / "hubs", {"USBPcap1": "busy", "USBPcap2": "base", "USBPcap3": "silent"})
    usb = usbpcap.UsbRecorder("USBPcapCMD.exe")
    usb.start()
    try:
        assert usb.wait_for_fanatec(10)
        deadline = time.monotonic() + 10
        while len(usb.problems()) < 2 and time.monotonic() < deadline:
            time.sleep(0.05)
        assert usb.fanatec() == {"USBPcap2": [0x0020]}
        assert usb.problems() == [
            "USBPcap1: another program is recording this hub (Wireshark or a USBPcapCMD window): close it",
            "USBPcap3: USBPcapCMD has sent nothing"]
        assert usb.seen_out(runner.SYNC_FRAME)
    finally:
        usb.stop()
    reports, warnings = usb.collect()
    assert [(r["dir"], r["pid"], r["file"]) for r in reports] == [("out", 0x20, "USBPcap2"),
                                                                  ("in", 0x20, "USBPcap2")]
    assert not warnings and b"SECRETKEY" not in b"".join(r["data"] for r in reports)
    assert [h["opened"] for h in usb.status()] == [False, True, False]


@pytest.mark.parametrize("cut", [0, 10, 30, 51])
def test_live_stream_ends_after_the_last_whole_record(tmp_path, cut):
    path = tmp_path / "hub.pcap"
    write_pcap(path, 1000.0)
    raw = path.read_bytes()
    stream = PcapStream(io.BytesIO(raw[:len(raw) - cut]))
    got = list(stream)
    assert stream.opened and len(got) == (6 if cut == 0 else 5) and got[0][1] == 249
    assert not list(PcapStream(io.BytesIO(raw[:20])))  # header cut off: nothing, no error
    with pytest.raises(ValueError):
        list(PcapStream(io.BytesIO(b"Couldn't open device - 32\r\n" + bytes(40))))


def test_motor_step_needs_consent_and_quit_saves(tmp_path, monkeypatch):
    monkeypatch.setattr(usbpcap, "find_exe", lambda: None)
    replies = iter(["yes", "CSL DD", "", "", "", "", "move", "", "", ""])

    def tester(prompt, broker, log):
        if "SELECT ALL" in prompt:
            return "c"
        try:
            return next(replies)
        except StopIteration:
            raise KeyboardInterrupt from None

    b = run(tmp_path, monkeypatch, ["--sessions", "I"], tester)
    assert [(s["step"], s["event"]) for s in b.steps if s["step"].startswith("I-")][:2] == [
        ("I-01", "skip"), ("I-02", "start")]
    assert b.manifest["hardware"]["base"] == "CSL DD" and not b.manifest["usb"]
    assert not b.manifest["debug_logging"]
    assert "full app logging was not switched on" in b.manifest["warnings"]


def log_settings(**categories):
    return json.dumps({"Action": "LogLevelSettings", "Message": json.dumps(categories)})


def test_full_logging_is_asked_until_the_app_confirms_it():
    prompts = []
    sent = iter([None, log_settings(Info=True, XML=False), log_settings(Info=True, XML=True)])

    def ask(prompt):
        prompts.append(prompt)
        payload = next(sent)
        if payload:
            r.messages.append((0, "UI_HW_FanatecService_POST", payload.encode()))
        return ""

    r = runner.Runner(ask=ask, say=lambda *_: None, sleep=lambda _: None)
    r.require_logging()
    assert len(prompts) == 3 and r.logging_on
    assert [e["event"] for e in r.events] == ["start", "done"]


def test_rotated_log_keeps_only_what_is_new(tmp_path):
    name = tmp_path / "OneFanatecLog-2026-12-23.log"
    name.write_text("old\n")
    tail = host.LogTail(tmp_path)
    name.write_text("old\nfirst\n")
    name.rename(tmp_path / "OneFanatecLog-2026-12-23_1.log")  # the app rotates a full file away
    name.write_text("2nd\n")
    warnings = []
    logs = tail.collect(Redactor(names=[]), warnings)
    assert sorted(logs.values()) == ["2nd\n", "first\n"] and not warnings


@pytest.mark.parametrize("interval", [0.05])
def test_thin_keeps_changes(interval):
    def r(t, data):
        return {"t": t, "dir": "in", "dev": (1, 5), "ep": 0x81, "data": data}

    got = usbpcap.thin([r(0, b"\1\0"), r(0.01, b"\1\1"), r(0.02, b"\1\0"), r(0.1, b"\1\1"), r(0.2, b"\1\1")],
                       interval)
    assert [x["t"] for x in got] == [0, 0.1]


def test_step_list_matches_the_readme():
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("gen_sessions", root / "tools/gen_sessions.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    built = gen.render(gen.parse(gen.SOURCE.read_text(encoding="utf-8")))
    assert gen.OUT.read_text(encoding="utf-8") == built, "run python3 tools/gen_sessions.py"


@pytest.mark.parametrize("cut", [1, 40, 91, 100])
def test_capture_cut_off_while_writing(tmp_path, cut):
    """The last record (two ignored devices precede it) is damaged; earlier reports survive."""
    path = tmp_path / "raw-usb-1.pcap"
    write_pcap(path, 1000.0)
    path.write_bytes(path.read_bytes()[:-cut])
    reports, warnings = usbpcap.read_captures([path])
    assert [r["dir"] for r in reports] == ["out", "in"] and not warnings


def test_windows_launcher_keeps_crlf():
    raw = (Path(__file__).resolve().parent.parent / "capture.bat").read_bytes()
    assert raw.count(b"\r\n") == raw.count(b"\n") > 0, "cmd.exe needs CRLF line endings"


def test_unknown_device_is_recorded_and_flagged():
    report = {"t": 1.0, "pid": 0x0704, "dev": (1, 5), "ep": 0x81, "dir": "in", "how": "interrupt",
              "data": b"\x01\x00"}
    bundle = runner.build_bundle(runner.Runner(), Redactor(names=[]), [report], {}, {})
    assert bundle.manifest["devices"] == [{"pid": "0x0704", "name": "Unknown device or hardware state"}]
    assert bundle.manifest["warnings"] == ["device(s) in an unknown state: 0x0704"]
    assert [h["pid"] for h in bundle.hid] == ["0x0704"]


def test_tool_waits_for_late_replies_itself():
    calls = []
    r = runner.Runner(ask=lambda prompt: calls.append(prompt) or "", say=lambda *_: None,
                      sleep=calls.append, clock=lambda: len(calls))
    r.step({"id": "A-03", "tier": "P", "action": "Visit each page", "ask": []})
    assert calls[2] == runner.SETTLE_SECONDS  # after "Press Enter", before the step is closed
    assert [(e["event"], e["t"]) for e in r.events] == [("start", 1), ("done", 3)]
    assert not any("3 seconds" in c for c in calls if isinstance(c, str))


def timed(action, ask=None, after_done=None):
    """Run one step on a fake clock -> (what happened in order, runner)."""
    now, seen = [1000.0], []

    def sleep(seconds):
        now[0] += seconds

    def answer(prompt):
        seen.append(prompt.strip())
        return ask(prompt) if ask else ""

    r = runner.Runner(ask=answer, say=lambda *_: None, clock=lambda: now[0], sleep=sleep,
                      tick=lambda text: seen.append(text.split(",")[1].split(" left")[0].strip()))
    if after_done:
        r.events.append({"t": now[0] - after_done, "step": "J-02", "event": "done"})
    r.step({"id": "X-01", "tier": "P", "action": action, "ask": []})
    return seen, r


def test_a_pure_wait_needs_no_input():
    seen, r = timed("[wait 3 s]")
    assert seen == ["0:03", "0:02", "0:01"]
    assert [(e["event"], e["t"]) for e in r.events] == [("start", 1000), ("done", 1003)]


def test_wait_between_two_actions_and_at_the_end():
    seen, _ = timed("Switch off [wait 2 s] Switch on")
    assert [s.split(" (")[0].split(".")[0] for s in seen] == [
        "Enter = start, s = skip, q = finish:", "Do it now, then press Enter to start the 2 s countdown:",
        "0:02", "0:01", "Do it now", "Anything unexpected?"]
    seen, r = timed("Quit the game [wait 2 s]")
    assert seen[2:] == ["0:02", "0:01"] and r.events[-1]["event"] == "done"  # nothing asked afterwards


def test_wait_counted_from_an_earlier_step():
    seen, _ = timed("[wait 600 s after J-02] Trigger a flag", after_done=598)
    assert [s for s in seen if ":" in s[:3]] == ["0:02", "0:01"]


def test_ctrl_c_ends_the_wait_not_the_session():
    def interrupted(_):
        raise KeyboardInterrupt

    r = runner.Runner(say=lambda *_: None, sleep=interrupted, tick=lambda _: None)
    r.step({"id": "A-04", "tier": "P", "action": "[wait 60 s]", "ask": []})
    assert [e["event"] for e in r.events] == ["start", "cut", "done"]


def test_every_wait_in_the_step_list_is_one_the_tool_runs():
    for session in runner.load_sessions()["sessions"]:
        for step in session["steps"]:
            rest = runner.WAIT.sub("", step["action"])
            assert not re.search(r"wait|\d+ (seconds|minutes)", rest), step["id"]


def test_each_task_gets_a_screen_with_the_checklist():
    console = Console(record=True, width=60, file=io.StringIO())
    steps = [{"id": "C-0%d" % n, "tier": "P", "action": "Task %d, described at some length. " % n * 3,
              "ask": []} for n in (1, 2, 3)]
    replies = iter(["", "", "", "s"])  # do the first, skip the second, finish at the third
    r = runner.Runner(ask=lambda _: next(replies, "q"), say=lambda *_: None, sleep=lambda _: None,
                      screen=Screen(console))
    r.walk([{"id": "C", "title": "Steering", "before": "", "steps": steps}], only=["C"], setup=False)
    last = console.export_text().split("RimLink capture")[-1]
    assert "C: Steering  (section 1 of 1)" in last
    assert "[x] C-01" in last and "[-] C-02" in last and " >  C-03" in last
    assert max(map(len, last.splitlines())) <= 60  # a long task is cut: one line each


@pytest.mark.parametrize("system, expected", [("nt", ["cls"]), ("posix", [])])
def test_screen_is_wiped_with_cls_on_windows(monkeypatch, system, expected):
    ran = []
    monkeypatch.setattr(screen_module, "os", SimpleNamespace(name=system, system=ran.append))
    out = io.StringIO()
    Screen(Console(file=out, force_terminal=True, legacy_windows=False)).clear()
    assert ran == expected
    assert ("\x1b[2J" in out.getvalue()) == (system == "posix")  # elsewhere rich clears by itself
