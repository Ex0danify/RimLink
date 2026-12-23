"""Command line entry point."""
import argparse
import json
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
    bun = sub.add_parser("bundle", help="inspect or check a capture bundle")
    bsub = bun.add_subparsers(dest="action", required=True)
    bsub.add_parser("show", help="what is in it").add_argument("file")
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
    if args.action == "show":
        from rimlink.core.bundle import Bundle

        sys.stdout.write(Bundle.load(args.file).summary())
        return 0
    return check(args)


if __name__ == "__main__":
    raise SystemExit(main())
