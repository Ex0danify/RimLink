"""The guided session: start the recorders, walk through the steps, write the bundle."""
import datetime
import json
import math
import re
import signal
import time
from importlib import resources
from pathlib import Path

from rimlink import __version__
from rimlink.backends.fanatec.protocol import denylist, devices, sysreport
from rimlink.core.bundle import Bundle
from rimlink.core.mqtt import Subscriber
from rimlink.core.redact import Redactor

from . import host, usbpcap
from .screen import Screen

INTRO = """
RimLink capture: records what the official Fanatec app does while you use it.

The tool itself sends nothing to your wheel and changes no settings.
It guides you through steps in the official Fanatec app (v1.7.2.3).
Many of these steps change settings, and nothing is put back for you.

Recorded:
- Local MQTT messages (every click and reply, which can include your list of games and profiles)
- The lines the app writes to its logs during the session
- Your answers
- Windows and Fanatec software versions
- USB traffic of Fanatec devices (only if you agree)

Removed automatically: user name, computer name, serial numbers, mail and LAN addresses.

You get a .zip file with everything collected. Nothing is uploaded.

Safety rules:
 * NEVER update firmware. Decline or close every update prompt.
 * Never run factory calibration or motor sensor functions.
 * Don't confirm a calibration dialog unless a step tells you to and you agree.
 * For steps that move the motor: base clamped down, hands and cables off the rim, someone at
   the power switch, force feedback set low (20) first.
 * Note your current settings or back up %PUBLIC%\\Fanatec\\OneFanatec before steps that change them.
"""
TIERS = {"P": "ordinary step", "M": "MOVES THE MOTOR", "C": "changes stored settings", "S": "optional"}
SETTLE_SECONDS = 3  # the app's replies can trail the tester; keep them inside the step
WAIT = re.compile(r"\[wait (\d+) s(?: after ([\w-]+))?\]")  # as written in the step tables
CONFIRM = {"M": "move", "C": "yes", "S": "yes"}
LOG_STEP = {"id": "S0-LOG", "tier": "C", "ask": [],
            "action": "In the Fanatec app open Settings, go to LOG SETTINGS and tick SELECT ALL. If it "
                      "is ticked already, untick it and tick it again."}
SYNC_FRAME = bytes.fromhex("01f80901170125")
SYNC_STEP = {"id": "S0-SYNC", "tier": "C", "ask": [],
             "action": "Set the clutch bite point to exactly 37 in the app (note the old value first). "
                       "This checks that the USB capture works. Skip if your rim has no clutch paddles."}
USB_STEP = {"id": "S0-USB", "tier": "P", "ask": [],
            "action": "The wheel base must be plugged in and switched on now: the tool checks that it "
                      "can record its USB traffic."}
USB_CHECK_SECONDS = 5
USB_HELP = """  If the base is plugged in and switched on:
  - Close Wireshark and every USBPcapCMD window: a USB hub can be recorded by one program only.
  - Plug the base into another USB port, directly on the computer (not through a USB hub).
  - Some USB controllers need this once, in an administrator prompt, and then a restart of Windows:
      "C:\\Program Files\\USBPcap\\USBPcapCMD.exe" -I"""


def all_logging_on(messages):
    """Did the app last report every log category as on? It does so when SELECT ALL is ticked."""
    for _, _, raw in reversed(messages):
        try:
            request = json.loads(raw)
            if request["Action"] == "LogLevelSettings":
                categories = json.loads(request["Message"])
                return bool(categories) and all(categories.values())
        except (ValueError, KeyError, TypeError, AttributeError):
            continue  # any other message
    return False


def load_sessions():
    text = resources.files(__package__).joinpath("sessions.json").read_text(encoding="utf-8")
    return json.loads(text)


class Stop(Exception):
    pass


def show_in_place(text):
    print("\r" + text, end="", flush=True)


class Runner:
    def __init__(self, ask=input, say=print, clock=time.time, include_optional=False, sleep=time.sleep,
                 tick=show_in_place, screen=None):
        self._ask, self.say, self.clock, self.sleep, self.tick = ask, say, clock, sleep, tick
        self.include_optional = include_optional
        self.screen, self.sections, self.section = screen, [], None
        self.declined, self.notes = set(), []  # sections answered with "n"; warnings to keep in view
        self.logging_on = False
        self.usb = None  # usbpcap.UsbRecorder while USB is recorded
        self.events = []
        self.messages = []  # filled by the MQTT thread

    def ask(self, prompt):
        try:
            return self._ask(prompt).strip()
        except (EOFError, KeyboardInterrupt):
            raise Stop from None

    def mark(self, step, event, text=""):
        entry = {"t": self.clock(), "step": step, "event": event}
        if text:
            entry["text"] = text
        self.events.append(entry)

    def wait(self, sid, seconds, after=None):
        """Count down while recording goes on; Ctrl+C ends this wait only, not the session."""
        if after:  # measured from the end of an earlier step, if that one was done
            done = [e["t"] for e in self.events if e["step"] == after and e["event"] == "done"]
            if done:
                seconds = max(0, seconds - (self.clock() - done[-1]))
        end = self.clock() + seconds
        try:
            while (left := end - self.clock()) > 0:
                self.tick("  recording, %d:%02d left (Ctrl+C = stop waiting) " % divmod(math.ceil(left), 60))
                self.sleep(min(1.0, left))
        except KeyboardInterrupt:
            self.mark(sid, "cut", "wait stopped %d s early" % (end - self.clock()))
            self.say("\n  stopped waiting")
        else:
            self.say("\a\n  time is up")  # with a bell: the tester may be at the wheel

    def listed(self, section):
        return [s for s in section["steps"] if s["tier"] != "S" or self.include_optional]

    def draw(self, current=None):
        """A fresh screen with the checklist of the running section; nothing without a screen."""
        if not (self.screen and self.section):
            return
        state = {e["step"]: e["event"] for e in self.events if e["event"] in ("done", "skip")}
        for section in self.sections:
            if section["id"] in self.declined:
                state[section["id"]] = "skip"
            elif all(s["id"] in state for s in self.listed(section)):
                state[section["id"]] = "done"
        steps = [(s["id"], WAIT.sub(r"(wait \1 s)", s["action"])) for s in self.listed(self.section)]
        self.screen.show(self.sections, self.section, steps, state, current, self.notes,
                         len(self.messages), self.usb.report_count() if self.usb else None)

    def step(self, step):
        sid, tier = step["id"], step["tier"]
        if tier == "S" and not self.include_optional:
            return
        self.draw(sid)
        pieces = WAIT.split(step["action"])  # text, seconds, after, text, ...
        texts = [t.strip() for t in pieces[::3]]
        waits = list(zip(pieces[1::3], pieces[2::3], strict=True))
        unattended = tier == "P" and not any(texts)
        shown = "Don't touch anything." if unattended else WAIT.sub(r"(wait \1 s)", step["action"])
        self.say("\n[%s] (%s)\n  %s" % (sid, TIERS[tier], shown))
        if not unattended:
            need = CONFIRM.get(tier)
            prompt = ("  Type '%s' to do this step, Enter to skip it, q to finish: " % need if need
                      else "  Enter = start, s = skip, q = finish: ")
            reply = self.ask(prompt).lower()
            if reply == "q":
                raise Stop
            if (reply != need) if need else (reply == "s"):
                self.mark(sid, "skip")
                return
        before, usb_before = len(self.messages), self.usb_count()
        self.mark(sid, "start")
        for i, text in enumerate(texts):
            if text and waits:
                self.say("  Now: " + text)
            if text:  # the tester says when a wait may begin; after it the tool carries on alone
                self.ask("  Do it now, then press Enter to start the %s s countdown: " % waits[i][0]
                         if i < len(waits) else "  Do it now. Press Enter when done: ")
            if i < len(waits):
                self.wait(sid, int(waits[i][0]), waits[i][1])
        if texts[-1]:  # ends with something the tester did: give the app time to answer
            self.say("  one moment, still recording ...")
            self.sleep(SETTLE_SECONDS)
        self.mark(sid, "done")
        self.say("  recorded %d app messages" % (len(self.messages) - before)
                 + (", %d USB reports" % (self.usb_count() - usb_before) if self.usb else ""))
        # a step that ends with a wait carries on by itself; remarks are asked for at the end
        for question in step["ask"] + (["Anything unexpected?"] if texts[-1] else []):
            answer = self.ask("  %s (Enter = nothing to report): " % question)
            if answer:
                self.mark(sid, "answer", "%s -> %s" % (question, answer))

    def usb_count(self):
        return self.usb.report_count() if self.usb else 0

    def require_usb(self):
        """Before anything else: can USBPcap see the wheel base?."""
        sid = USB_STEP["id"]
        self.draw(sid)
        self.say("\n[%s] (USB check)\n  %s" % (sid, USB_STEP["action"]))
        self.mark(sid, "start")
        while not self.usb.wait_for_fanatec(USB_CHECK_SECONDS, clock=self.clock, sleep=self.sleep):
            self.say("\n  No Fanatec device found on any USB hub.")
            for problem in self.usb.problems():
                self.say("  " + problem)
            self.say(USB_HELP)
            reply = self.ask("  Enter = check again, n = go on without USB, q = finish: ").lower()
            if reply == "q":
                raise Stop
            if reply == "n":
                self.notes.append("USB recording switched off: no Fanatec device found")
                self.mark(sid, "skip")
                self.usb.stop()
                self.usb = None
                return
        found = self.usb.describe()
        self.say("  Found %s" % found)
        self.mark(sid, "done", found)

    def check_sync(self):
        """After S0-SYNC: was the app's clutch command to the base recorded?"""
        if not any(e["step"] == SYNC_STEP["id"] and e["event"] == "done" for e in self.events):
            return
        self.sleep(1)  # the decoder may still be one record behind
        if self.usb.seen_out(SYNC_FRAME):
            self.say("  USB check passed: the app's command to the base was recorded.")
        else:
            self.notes.append("the clutch bite point command was not seen on USB")
            self.say("  The app's command to the base was NOT recorded. Was the value exactly 37?")

    def require_logging(self):
        """Always the first step: without it the app writes next to nothing into its logs."""
        sid = LOG_STEP["id"]
        self.draw(sid)
        self.say("\n[%s] (required)\n  %s" % (sid, LOG_STEP["action"]))
        self.mark(sid, "start")
        before = len(self.messages)
        prompt = "  Press Enter when SELECT ALL is ticked (q = finish): "
        while True:
            reply = self.ask(prompt).lower()
            if reply == "q":
                raise Stop
            if reply == "c":
                self.notes.append("full app logging was not switched on")
                self.mark(sid, "skip")
                return
            self.sleep(SETTLE_SECONDS)
            if all_logging_on(self.messages[before:]):
                self.logging_on = True
                self.mark(sid, "done")
                return
            self.say("  The app has not reported that everything is on.")
            prompt = "  Untick SELECT ALL, tick it again, press Enter (c = go on without it, q = finish): "

    def walk(self, sessions, only=None, setup=True):
        usb = self.usb is not None
        first = {"id": "S0", "title": "Set up the recording", "before": "",
                 "steps": [USB_STEP] * usb + [LOG_STEP] + [SYNC_STEP] * usb}
        self.sections = [first] * setup + [s for s in sessions if not only or s["id"] in only]
        try:
            for s in self.sections:
                self.section = s
                self.draw()
                if not self.screen:
                    self.say("\n=== %s: %s ===" % (s["id"], s["title"]))
                if s.get("before"):
                    self.say(s["before"])
                if s is first:
                    for step in s["steps"]:
                        if step is USB_STEP:
                            self.require_usb()
                        elif step is LOG_STEP:
                            self.require_logging()
                        elif self.usb:  # the sync step
                            self.step(step)
                            self.check_sync()
                        else:  # USB was switched off at the check
                            self.mark(step["id"], "skip")
                    continue
                if not only:
                    reply = self.ask("Run this section? [Y/n, q = finish]: ").lower()
                    if reply == "q":
                        break
                    if reply == "n":
                        self.declined.add(s["id"])
                        continue
                elif self.screen and s.get("before"):  # the first step's screen would wipe the note
                    self.ask("Press Enter to continue: ")
                for step in s["steps"]:
                    self.step(step)
        except (Stop, KeyboardInterrupt):
            self.say("\nFinishing and saving.")
        try:
            remark = self.ask("\nAnything else you noticed during the session? (Enter = no): ")
            if remark:
                self.mark("end", "answer", remark)
        except (Stop, KeyboardInterrupt):
            pass

    def hardware(self):
        answers = {}
        for key, label in (("base", "Wheel base"), ("rim", "Rim / steering wheel (and button module)"),
                           ("pedals", "Pedals"), ("others", "Shifter, handbrake, adapters")):
            answers[key] = self.ask("%s (Enter = none/unknown): " % label)
        return answers


def build_bundle(runner, redactor, hid, logs, manifest):
    warnings = manifest.setdefault("warnings", [])
    mqtt = [{"t": t, "topic": topic, "payload": redactor.payload(raw)}
            for t, topic, raw in list(runner.messages)]
    steps = [{**e, "text": redactor.text(e["text"])} if "text" in e else e for e in runner.events]
    reports, seen = [], []
    for r in hid:
        reports.append({"t": r["t"], "pid": "0x%04x" % r["pid"], "dev": list(r["dev"]), "ep": r["ep"],
                        "dir": r["dir"], "how": r["how"], "data": r["data"].hex()})
        system = sysreport.parse(r["data"]) if r["dir"] == "in" else None
        if system and system not in seen:
            seen.append(system)
    pids = sorted({r["pid"] for r in hid})
    manifest["debug_logging"] = runner.logging_on
    manifest["devices"] = [{"pid": "0x%04x" % p, "name": devices.product_name(p)} for p in pids]
    manifest["system_reports"] = [s.to_dict() for s in seen]
    unknown = ["0x%04x" % p for p in pids if p not in devices.PIDS]
    if unknown:
        warnings.append("device(s) in an unknown state: %s" % ", ".join(unknown))
    bad = sorted({r["data"][:8].hex(" ") for r in hid if r["dir"] == "out" and denylist.dangerous(r["data"])})
    if bad:
        warnings.append("DENY-LISTED reports were sent by the app (firmware/calibration): %s" % bad)
    if any(e["step"] == "S0-SYNC" and e["event"] == "done" for e in steps):
        manifest["usb_sync_ok"] = any(r["data"].startswith(SYNC_FRAME) for r in hid if r["dir"] == "out")
        if not manifest["usb_sync_ok"]:
            warnings.append("the sync frame was not found: the USB capture may miss this device")
    manifest["counts"] = {"mqtt": len(mqtt), "hid": len(reports), "log_files": len(logs)}
    return Bundle(manifest, steps=steps, mqtt=mqtt, hid=reports, logs=logs)


def capture(args, ask=input, say=print):
    """-> process exit code."""
    screen = Screen() if say is print else None
    runner = Runner(ask=ask, say=say, include_optional=args.include_optional, screen=screen)
    sessions = load_sessions()["sessions"]
    only = [s.strip().upper() for s in args.sessions.split(",")] if args.sessions else None
    unknown = sorted(set(only or ()) - {s["id"] for s in sessions})
    if unknown:
        say("Unknown section(s): %s. See: rimlink capture --list" % ", ".join(unknown))
        return 1
    say(INTRO)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("raw-*"):  # left by a killed run of a version that wrote raw files
        for f in usbpcap.remove_raw(old):
            say("WARNING: delete this old raw capture yourself: %s" % f)
    try:
        if runner.ask("Type 'yes' to accept and continue: ").lower() != "yes":
            return 1
        exe = None if args.usb is False else usbpcap.find_exe()
        if exe and args.usb is None:
            say("\nUSBPcap found. It can record the bytes sent to your Fanatec devices. Other devices "
                "are dropped as they arrive, nothing of them is saved. Close Wireshark and any other "
                "USB capture first.")
            if runner.ask("Record USB traffic too? [y/N]: ").lower() != "y":
                exe = None
        if args.usb and not exe:
            say("USBPcap is not installed (https://desowin.org/usbpcap/, reboot after installing).")
            return 1
        if exe and not usbpcap.is_admin():
            say("USB capture needs an administrator prompt. Start the tool from one, or use --no-usb.")
            return 1
        hardware = runner.hardware()
    except Stop:
        return 1

    say("\nConnecting to the app and starting the recording, one moment ...")
    host_name, _, port = args.broker.partition(":")
    sub = Subscriber(lambda t, topic, raw: runner.messages.append((t, topic, raw)),
                     host=host_name, port=int(port or 1883), password=args.password)
    try:
        sub.connect()
    except OSError as e:
        say("\nCannot connect to the app's message broker at %s: %s" % (args.broker, e))
        say("Is the official Fanatec app installed and running?")
        return 2

    logs_at = Path(args.log_dir) if args.log_dir else host.log_dir()
    tail = host.LogTail(logs_at)
    manifest = {"tool": "rimlink " + __version__, "spec_app_version": "1.7.2.3",
                "created": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                "windows": host.windows_version(), "software": host.fanatec_software(),
                "usb": bool(exe), "warnings": []}
    if not logs_at.is_dir():
        manifest["warnings"].append("app log folder not found")
        say("Note: no log folder at %s; logs will not be included." % logs_at)

    usb = usbpcap.UsbRecorder(exe) if exe else None
    hid, redactor = [], Redactor()
    on_interrupt = signal.getsignal(signal.SIGINT)
    try:
        if usb:
            try:
                usb.start()
            except (OSError, RuntimeError) as e:
                say("USB capture failed: %s. Continuing without it." % e)
                manifest["warnings"].append("USB capture failed to start: %s" % e)
                usb.stop()
                usb = None
        runner.usb = usb
        runner.notes = manifest["warnings"]  # stay in view although the screen is cleared
        runner.walk(sessions, only)
    finally:
        # from here on a late Ctrl+C (Windows delivers it twice) must not lose the session
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        sub.stop()
        if usb:
            usb.stop()
    say("\nProcessing ...")
    manifest["usb"] = runner.usb is not None  # false as well when the USB check was given up
    if usb:
        hid, warnings = usb.collect()
        manifest["usb_hubs"] = usb.status()
        if runner.usb:
            manifest["warnings"] += warnings
    if sub.gaps:
        manifest["warnings"].append("broker connection dropped %d time(s)" % len(sub.gaps))
    manifest["hardware"] = {k: redactor.text(v) for k, v in hardware.items()}
    logs = tail.collect(redactor, manifest["warnings"])
    bundle = build_bundle(runner, redactor, hid, logs, manifest)
    signal.signal(signal.SIGINT, on_interrupt)

    name = "rimlink-capture-%s.zip" % datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = bundle.save(out_dir / name)
    for w in bundle.manifest["warnings"]:
        say("Warning: " + w)
    if runner.logging_on:
        say("\nNOW SET THE APP BACK: Settings > LOG SETTINGS > untick SELECT ALL (or DEFAULT LOG "
            "SETTINGS). Otherwise its log files keep growing quickly.")
    say("\nSaved %s\n%d app messages, %d USB reports, %d log files." %
        (path.resolve(), len(bundle.mqtt), len(bundle.hid), len(bundle.logs)))
    say("Check the contents before sharing: rimlink bundle show \"%s\" (or just open the zip)." % path)
    return 0
