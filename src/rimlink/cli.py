"""Command line entry point."""
import argparse
import json
import os
import sys


def parser():
    ap = argparse.ArgumentParser(prog="rimlink")
    sub = ap.add_subparsers(dest="command", required=True)
    cap = sub.add_parser("capture", help="Windows: record the official Fanatec app in a guided session")
    cap.add_argument("--list", action="store_true", help="show the sections and steps, record nothing")
    cap.add_argument("--sessions", help="only these sections, e.g. A,B,E")
    cap.add_argument("--include-optional", action="store_true", help="also run optional steps")
    usb = cap.add_mutually_exclusive_group()
    usb.add_argument("--usb", action="store_true", default=None, help="record USB bytes (USBPcap, admin)")
    usb.add_argument("--no-usb", dest="usb", action="store_false")
    cap.add_argument("--broker", default="127.0.0.1:1883")
    cap.add_argument("--password", default="password", help="broker password (the app's shipped default)")
    cap.add_argument("--log-dir", help="default: %%PUBLIC%%\\Fanatec Logs")
    cap.add_argument("--out", default=".", help="folder for the result")
    mon = sub.add_parser("monitor", help="Linux: show what the wheel does (read-only)")
    mon.add_argument("--sim", action="store_true", help="use the built-in virtual base")
    mon.add_argument("--record", metavar="DIR", help="also write a device log bundle to this folder")
    mon.add_argument("--seconds", type=float, help="stop after this time (default: Ctrl+C)")
    rec = sub.add_parser("record", help="Linux: guided recording of wheel base, steering wheel and pedals")
    rec.add_argument("--out", default=".", help="folder for the result")
    rec.add_argument("--parts", help="only these, e.g. rim,pedals (default: ask)")
    rec.add_argument("--sim", action="store_true", help="use the built-in virtual base")
    sub.add_parser("virtual", help="Linux, root: create a virtual base as a hidraw device")
    run = sub.add_parser("run", help="Linux: start the service and the window")
    run.add_argument("--sim", action="store_true", help="use the built-in virtual base")
    run.add_argument("--base", choices=("csl-dd", "clubsport-dd", "clubsport-dd+"),
                     help="with --sim: the wheel base to simulate")
    run.add_argument("--rim", metavar="NAME", help="with --sim: the steering wheel, e.g. \"formula v2\", "
                                                   "or \"list\" to see all")
    run.add_argument("--record", metavar="DIR", help="write a device log bundle to this folder")
    run.add_argument("--port", type=int, default=1883, help="port of the private broker")
    run.add_argument("--no-ui", action="store_true", help="service only, stop with Ctrl+C")
    window = sub.add_parser("ui", help="Linux: open only the window")
    window.add_argument("--port", type=int, default=1883)
    tel = sub.add_parser("telemetry", help="Linux: show the live data of a running game")
    tel.add_argument("--seconds", type=float, help="stop after this time (default: Ctrl+C)")
    fake = sub.add_parser("fakegame", help="Linux: pretend to be a game, to try things without one")
    fake.add_argument("game", choices=("ac", "forza"))
    fake.add_argument("--seconds", type=float, default=float("inf"),
                      help="stop after this time (default: Ctrl+C)")
    sub.add_parser("update", help="Linux: install the latest version")
    sub.add_parser("uninstall", help="Linux: remove RimLink")
    bun = sub.add_parser("bundle", help="inspect or check a capture bundle")
    bsub = bun.add_subparsers(dest="action", required=True)
    bsub.add_parser("show", help="what is in it").add_argument("file")
    tim = bsub.add_parser("timeline", help="what happened, in order")
    tim.add_argument("file")
    tim.add_argument("--all", action="store_true", help="also repeated inputs and messages to the window")
    chk = bsub.add_parser("check", help="developers: compare with the spec's test vectors")
    chk.add_argument("file")
    chk.add_argument("--spec", required=True, help="spec folder with the vector blocks")
    chk.add_argument("--only", help="comma-separated vector ids")
    chk.add_argument("--md", help="write the report here")
    chk.add_argument("--json", help="write the full result here")
    return ap


def check(args):
    from rimlink.backends.fanatec.capture import specdiff
    from rimlink.core.bundle import Bundle

    b = Bundle.load(args.file)
    reports = [{**h, "dev": tuple(h["dev"]), "data": bytes.fromhex(h["data"]), "file": "bundle"}
               for h in b.hid]
    # specdiff names the input each message came from
    msgs = [{"t": m["t"], "topic": m["topic"], "payload": specdiff.parse_payload(m["payload"])}
            for m in b.mqtt]
    msgs += [{"t": s["t"], "topic": specdiff.MARK_TOPIC, "payload": {"step": s["step"]}}
             for s in b.steps if s["event"] == "start"]
    for m in msgs:
        m["file"] = "bundle"
    vectors, covers = specdiff.load_vectors(args.spec)
    if not vectors:
        print("no vector blocks under %s" % args.spec, file=sys.stderr)
        return 2
    ids = {"%d.%d" % tuple(h["dev"]): "0eb7:%s" % h["pid"][2:] for h in b.hid}
    rep = specdiff.run(vectors, covers, reports, msgs, only=set(args.only.split(",")) if args.only else None,
                       ids=ids, inputs=[args.file], warnings=b.manifest.get("warnings", []))
    text = specdiff.markdown(rep, mark=True)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=1)
    if args.md:
        with open(args.md, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    return 0


REPORTS_PER_TURN = 100


def drain(number, dev, decoder, log):
    """Handles what has arrived and returns False once the device is gone."""
    from rimlink.backends.fanatec.protocol import tuning

    timeout = 0.05
    for _ in range(REPORTS_PER_TURN):  # a busy device must not starve the others
        try:
            report = dev.read(timeout)
        except OSError:
            return False
        if not report:
            return True
        if log:
            log.record(number, dev.info, report, keep=tuning.is_report(report))
        for name, value in decoder.feed(report).items():
            print("%d: %s = %s" % (number, name, value))
        timeout = 0
    return True


def simulated(args):
    """Returns the virtual base, or None after telling what went wrong."""
    from rimlink.backends.fanatec import sim
    from rimlink.backends.fanatec.protocol import rims
    from rimlink.backends.fanatec.protocol.devices import BaseType

    bases = {"csl-dd": BaseType.CSLDD, "clubsport-dd": BaseType.CSDD, "clubsport-dd+": BaseType.CSDDPLUS}
    choice = {}
    if args.base:
        choice["base_type"] = bases[args.base]
    if args.rim:
        found = rims.search("" if args.rim == "list" else args.rim)
        if len(found) != 1 or args.rim == "list":
            if args.rim != "list":
                print("%s steering wheel is called that. Choose one of these:"
                      % ("More than one" if found else "No"), file=sys.stderr)
            print("\n".join(sorted(found or rims.search(""))))
            return None
        choice["rim_id"] = next(iter(found.values()))
    return sim.SimBase(**choice)


def monitor(args):
    import time

    from rimlink.backends.fanatec import sim
    from rimlink.backends.fanatec.device import hidraw
    from rimlink.backends.fanatec.device.monitor import Decoder
    from rimlink.core.devicelog import DeviceLog

    try:
        devices = ([sim.SimTransport(sim.SimBase())] if args.sim
                   else [hidraw.Hidraw(info) for info in hidraw.find()])
    except PermissionError as e:
        print("no permission to read %s (udev rule missing?)" % e.filename, file=sys.stderr)
        return 1
    if not devices:
        print("no Fanatec hidraw device found", file=sys.stderr)
        return 1
    log = DeviceLog(args.record) if args.record else None
    decoders = []
    for n, dev in enumerate(devices):
        print("%d: %s pid %04x%s" % (n, dev.info.path, dev.info.pid, " virtual" if dev.info.virtual else ""))
        decoders.append(Decoder(dev.descriptor))
        if log:
            log.device(n, dev.info, dev.descriptor)
    end = time.monotonic() + args.seconds if args.seconds else float("inf")
    step = 0
    connected = dict(enumerate(devices))
    try:
        while connected and time.monotonic() < end:
            if args.sim:
                devices[0].base.demo(step)
                devices[0].update()
                step += 1
            for n, dev in list(connected.items()):
                if not drain(n, dev, decoders[n], log):
                    print("%d: disconnected" % n)
                    connected.pop(n).close()
    except KeyboardInterrupt:
        pass
    finally:
        for dev in connected.values():
            dev.close()
        if log:
            print(log.close())
    return 0


def record(args):
    from rimlink.backends.fanatec.service import record as recording
    from rimlink.backends.fanatec.service.guide import PARTS

    parts = [part.strip().lower() for part in args.parts.split(",")] if args.parts else None
    unknown = sorted(set(parts or ()) - set(PARTS))
    if unknown:
        print("unknown part: %s. Choose from %s" % (", ".join(unknown), ", ".join(PARTS)), file=sys.stderr)
        return 1
    return recording.record(args.out, parts, args.sim)


def run_app(args):
    import time

    if hasattr(os, "geteuid") and os.geteuid() == 0:
        print("run RimLink as your own user, not with sudo", file=sys.stderr)
        return 1
    if (args.base or args.rim) and not args.sim:
        print("--base and --rim only work together with --sim", file=sys.stderr)
        return 1
    sim_base = simulated(args) if args.sim else None
    if args.sim and not sim_base:
        return 0 if args.rim == "list" else 1

    from rimlink.backends.fanatec.service.runner import Runner
    from rimlink.backends.fanatec.ui import PAGES
    from rimlink.core.broker import Broker, BrokerError

    ui = None
    if not args.no_ui:
        try:
            from rimlink.ui import app as ui
        except ImportError:
            print("the window needs PySide6: pip install 'rimlink[ui]'", file=sys.stderr)
            return 1
    broker = Broker(args.port)
    try:
        broker.start()
    except BrokerError as error:
        print(error, file=sys.stderr)
        if ui:
            restart_if(ui.run(args.port, PAGES, start_error=str(error)) == ui.RESTART)
        return 1
    runner = Runner(args.port, simulate=args.sim, record=args.record, sim_base=sim_base)
    status = 0
    try:
        runner.start()
        if ui:
            status = ui.run(args.port, PAGES, simulated=args.sim)
        while not ui:
            time.sleep(1)
    except KeyboardInterrupt:
        pass  # the normal way to stop without a window
    finally:
        recording = runner.stop()
        broker.stop()
        if recording:
            print(recording)
    restart_if(ui and status == ui.RESTART)
    return status


def telemetry(args):
    import time

    from rimlink import games
    from rimlink.core.telemetry import Feed

    def show(now):
        if not now:
            return "waiting for a game"
        values = {"driving": now.is_driving, "rpm": now.rpm, "max": now.max_rpm, "gear": now.gear,
                  "km/h": now.speed, "pits": now.in_pits, "limiter": now.limiter}
        words = {True: "yes", False: "no", None: "-"}
        return now.game + "  " + "  ".join(
            "%s %s" % (name, words[value] if value is None or isinstance(value, bool) else value)
            for name, value in values.items())

    feed = Feed(games.sources(), lambda _now: None)
    end = time.monotonic() + args.seconds if args.seconds else float("inf")
    last = None
    feed.start()
    try:
        while time.monotonic() < end:
            text = show(feed.current)
            if text != last:
                print(text, flush=True)
                last = text
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        feed.stop()
    return 0


def fake_game(args):
    from rimlink.games import fake

    try:
        fake.GAMES[args.game](args.seconds)
    except FileExistsError as error:
        print("%s exists already. Is the real game running?" % error.filename, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        pass
    return 0


def restart_if(is_wanted):
    """Replaces this process, so everything it used is free again."""
    if is_wanted:
        os.execv(sys.executable, [sys.executable, "-m", "rimlink", *sys.argv[1:]])


def run_setup(option):
    from rimlink.core.paths import program_dir

    script = program_dir() / "setup.sh"
    if not script.exists():
        print("RimLink was not installed with setup.sh", file=sys.stderr)
        return 1
    os.execvp("bash", ["bash", str(script), option])


def virtual():
    from rimlink.backends.fanatec import sim
    from rimlink.backends.fanatec.sim import uhid

    owner = os.environ.get("SUDO_UID")
    try:
        uhid.run(sim.SimBase(), lambda data: print("written to the device: " + data.hex(" "), flush=True),
                 owner=int(owner) if owner else None,
                 on_handed_over=lambda node: print("%s is readable for your user" % node, flush=True))
    except PermissionError:
        print("/dev/uhid needs root", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        pass
    return 0


def main(argv=None):
    args = parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # old Windows consoles cannot print every character
    if args.command == "capture":
        from rimlink.backends.fanatec.capture import runner

        if args.list:
            for s in runner.load_sessions()["sessions"]:
                print("\n%s: %s" % (s["id"], s["title"]))
                for step in s["steps"]:
                    print("  %-6s [%s] %s" % (step["id"], step["tier"], step["action"]))
            return 0
        return runner.capture(args)
    if args.command == "monitor":
        return monitor(args)
    if args.command == "record":
        return record(args)
    if args.command == "virtual":
        return virtual()
    if args.command == "telemetry":
        return telemetry(args)
    if args.command == "fakegame":
        return fake_game(args)
    if args.command == "run":
        return run_app(args)
    if args.command in ("update", "uninstall"):
        return run_setup("--" + args.command)
    if args.command == "ui":
        from rimlink.backends.fanatec.ui import PAGES
        from rimlink.ui import app as ui

        return ui.run(args.port, PAGES)
    if args.action == "show":
        from rimlink.core.bundle import Bundle

        sys.stdout.write(Bundle.load(args.file).summary())
        return 0
    if args.action == "timeline":
        from rimlink.backends.fanatec.service import timeline
        from rimlink.core.bundle import Bundle

        for line in timeline.lines(Bundle.load(args.file), args.all):
            print(line)
        return 0
    return check(args)


if __name__ == "__main__":
    raise SystemExit(main())
