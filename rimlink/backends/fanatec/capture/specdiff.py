"""Compare captured traffic with the spec's ```vector blocks (developer side, `rimlink bundle check`).

Matching rules (hidraw convention, byte 0 = report ID, see spec/CONVENTIONS.md section 4):
  "a / b / c"            several frames; each must appear (order is noted)
  "(zero-padded to 64)"  trailing frame bytes must be 00 (also assumed without the note)
  ".."                   any run of bytes; the following literals must appear later in order;
                         a trailing ".." or "(bytes ... any/opaque/counters)" leaves the tail free
  "v0".."vN"             any single byte
  "(... r[24] = 10, ...)" extra constraint on byte 24
  first byte f8/f5       vector has no report ID (kernel filter): compared after the frame's ID
  first byte 00          an unnumbered report; also compared without the leading 00
  "r[15] = 24" only, or no bytes: not machine-checkable (skipped)
  MQTT JSON              JSON strings holding JSON (the "Message" field) are decoded; "<...>"
                         matches anything; extra captured keys are allowed
"""
import json
import re
from pathlib import Path

import yaml

from rimlink.backends.fanatec.protocol.denylist import dangerous

HID_KINDS = ("hid-out", "hid-in", "feature")
MQTT_KINDS = ("mqtt-in", "mqtt-out")
MARK_TOPIC = "RIMLINK_MARK"
ANY, GAP = -1, -2


# ---------------------------------------------------------------- vectors
def front_list(text, key):
    m = re.match(r"^---\n(.*?)\n---", text, re.S)
    if not m:
        return []
    m = re.search(r"^%s:\s*\[(.*?)\]" % key, m.group(1), re.M | re.S)
    return [x.strip() for x in m.group(1).split(",") if x.strip()] if m else []


def load_vectors(spec):
    out, covers = [], {}
    for path in sorted(Path(spec).rglob("*.md")):
        if path.name.startswith("_") or path.name == "CONVENTIONS.md":
            continue
        text = path.read_text(encoding="utf-8")
        rel = str(path.relative_to(spec))
        covers[rel] = front_list(text, "covers")
        for m in re.finditer(r"^[ \t]*(`{3,})vector[^\n]*\n(.*?)^[ \t]*\1", text, re.M | re.S):
            try:  # BaseLoader: every value stays the string it is, "01" does not become a number
                d = yaml.load(m.group(2), Loader=yaml.BaseLoader)
            except yaml.YAMLError as e:
                raise ValueError("%s: vector block is not valid YAML: %s" % (rel, e)) from e
            d.setdefault("kind", "?")
            d.setdefault("id", "?")
            d["file"] = rel
            out.append(d)
    return out, covers


def parse_pattern(spec_bytes):
    """One `bytes:` string -> list of frame patterns, or None if not machine-checkable."""
    frames = []
    for part in re.split(r"\s[/|]\s", spec_bytes.strip()):   # " | " or " / ": several reports, in send order
        cons, open_tail = {}, False
        for note in re.findall(r"\(([^)]*)\)", part):
            for i, v in re.findall(r"r\[(\d+)\]\s*=\s*([0-9a-f]{2})", note):
                cons[int(i)] = int(v, 16)
            if re.search(r"\b(any|opaque|counters)\b", note):
                open_tail = True
        toks = []
        for t in re.sub(r"\([^)]*\)", " ", part).split():
            if re.fullmatch(r"[0-9a-f]{2}", t):
                toks.append(int(t, 16))
            elif re.fullmatch(r"v\d+|xx", t):
                toks.append(ANY)
            elif t == "..":
                toks.append(GAP)
            else:
                return None
        while toks and toks[-1] == GAP:
            toks.pop()
            open_tail = True
        if not toks or toks[0] < 0:
            return None
        frames.append({"toks": toks, "open": open_tail, "cons": cons})
    return frames


def hexs(b):
    return " ".join("%02x" % x for x in b)


def short_hex(b):
    n = len(b)
    while n > 8 and b[n - 1] == 0:
        n -= 1
    return hexs(b[:n]) + (" ..(00 x %d)" % (len(b) - n) if n < len(b) else "")


def match_frame(pat, data):
    """-> list of differences [(offset, expected or None, got or None)]; empty = match."""
    toks, diffs = pat["toks"], []
    segs = [[]]
    for t in toks:
        if t == GAP:
            segs.append([])
        else:
            segs[-1].append(t)
    pos = 0
    for n, seg in enumerate(segs):
        if n:
            lit = bytes(t if t >= 0 else 0 for t in seg)
            found = data.find(lit, pos)
            if found < 0:
                return diffs + [(pos, seg[0], None)]
            pos = found + len(seg)
            continue
        for i, t in enumerate(seg):
            got = data[i] if i < len(data) else None
            if t != ANY and got != t and not (got is None and t == 0):
                diffs.append((i, t, got))
        pos = len(seg)
    if not pat["open"]:
        diffs += [(i, 0, data[i]) for i in range(pos, len(data)) if data[i] and i not in pat["cons"]]
    for i, v in pat["cons"].items():
        got = data[i] if i < len(data) else None
        if got != v:
            diffs.append((i, v, got))
    return diffs


def alignments(pat, data):
    """Frame views to try, honouring the report-ID rules."""
    first = pat["toks"][0]
    if first in (0xF8, 0xF5) and data[:1] in (b"\x00", b"\x01"):
        yield data[1:], "report ID stripped"
    yield data, ""
    if first == 0x00 and data[:1] != b"\x00":
        yield b"\x00" + data, "report ID 00 prepended"


def command_key_len(toks):
    lit = [t for t in toks[:6]]
    if len(lit) > 1 and lit[0] == 0xFF:
        return 3
    if lit[1:3] == [0xF8, 0x09]:
        return 5 if lit[3:4] == [0x01] else 4
    if lit[:2] == [0xF8, 0x09]:
        return 4 if lit[2:3] == [0x01] else 3
    if len(lit) > 1 and lit[1] == 0xF8:
        return 3
    return 2


def match_one(pat, frames):
    """frames: {bytes: info}. -> (status, info, diffs, note)."""
    best = None
    klen = min(command_key_len(pat["toks"]), len(pat["toks"]))
    for data, info in frames.items():
        for view, note in alignments(pat, data):
            diffs = match_frame(pat, view)
            if not diffs:
                return "matched", (data, info), [], note
            if any(d[0] < klen for d in diffs):
                continue
            if best is None or len(diffs) < len(best[2]):
                best = ("mismatch", (data, info), diffs, note)
    return best or ("not seen", None, [], "")


# ---------------------------------------------------------------- mqtt
def decode_nested(v):
    if isinstance(v, str) and v[:1] in "{[" and v:
        try:
            return decode_nested(json.loads(v))
        except ValueError:
            return v
    if isinstance(v, dict):
        return {k: decode_nested(x) for k, x in v.items()}
    if isinstance(v, list):
        return [decode_nested(x) for x in v]
    return v


def parse_payload(text):
    try:
        return decode_nested(json.loads(text))
    except ValueError:
        return text


def mqtt_expectation(v):
    """-> (topic, payload) or None."""
    if v.get("topic") and "json" in v:
        return v["topic"], parse_payload(v["json"])
    src = v.get("input" if v["kind"] == "mqtt-in" else "expect", "")
    if isinstance(src, dict):
        topic, payload = src.get("topic"), src.get("payload")
    else:  # the same two fields written on one line
        t = re.search(r"\btopic:\s*([\w$./-]+)", src)
        p = re.search(r"\bpayload:\s*'((?:[^']|'')*)'", src)
        topic, payload = t and t.group(1), p and p.group(1).replace("''", "'")
    if topic and isinstance(payload, str):
        return topic, parse_payload(payload)
    return None


def jdiff(exp, got, path="$"):
    if isinstance(exp, str) and re.fullmatch(r"<[^<>]*>", exp):
        return []
    if isinstance(exp, dict) and isinstance(got, dict):
        out = []
        for k, x in exp.items():
            if k not in got:
                out.append((path + "." + k, "missing", x, None))
            else:
                out += jdiff(x, got[k], path + "." + k)
        return out
    if isinstance(exp, list) and isinstance(got, list):
        if len(exp) != len(got):
            return [(path, "length", len(exp), len(got))]
        return [d for i, (a, b) in enumerate(zip(exp, got, strict=True)) for d in jdiff(a, b, "%s[%d]" % (path, i))]
    num = (int, float)
    if isinstance(exp, num) and isinstance(got, num) and not isinstance(exp, bool) and not isinstance(got, bool):
        return [] if exp == got else [(path, "value", exp, got)]
    if type(exp) is not type(got):
        return [(path, "type", exp, got)]
    return [] if exp == got else [(path, "value", exp, got)]


def match_mqtt(topic, payload, msgs):
    best = None
    action = payload.get("Action") if isinstance(payload, dict) else None
    for m in msgs:
        if m["topic"] != topic:
            continue
        got = m["payload"]
        if action is not None and not (isinstance(got, dict) and got.get("Action") == action):
            continue
        d = jdiff(payload, got)
        if not d:
            return "matched", m, []
        if best is None or len(d) < len(best[2]):
            best = ("mismatch", m, d)
    return best or ("not seen", None, [])


# ---------------------------------------------------------------- report
def step_at(marks, t):
    cur = ""
    for mt, label in marks:
        if t is None or mt > t:
            break
        cur = label
    return cur


def run(vectors, covers, reports, msgs, only=None, ids=None, inputs=(), warnings=()):
    """reports: dicts as core.pcap.usb_reports yields them; msgs: {"t", "topic", "payload"}."""
    ids, warnings = ids or {}, list(warnings)
    marks = sorted((m["t"], m["payload"].get("step", "") if isinstance(m["payload"], dict) else str(m["payload"]))
                   for m in msgs if m["topic"] == MARK_TOPIC and m["t"] is not None)

    frames = {"out": {}, "in": {}}
    for r in sorted(reports, key=lambda r: r["t"]):
        e = frames[r["dir"]].setdefault(r["data"], {"count": 0, "t": r["t"], "how": r["how"],
                                                    "file": r["file"], "steps": []})
        e["count"] += 1
        s = step_at(marks, r["t"])
        if s and s not in e["steps"]:
            e["steps"].append(s)

    results, used, used_topics, counts = [], set(), set(), {}
    for v in vectors:
        if only and v["id"] not in only:
            continue
        kind = v["kind"]
        res = {"id": v["id"], "kind": kind, "file": v["file"], "status": "skipped", "detail": "", "steps": []}
        counts.setdefault(kind, {"total": 0, "checkable": 0})["total"] += 1
        if kind in HID_KINDS:
            pats = parse_pattern(v.get("bytes", "")) if v.get("bytes") else None
            if pats:
                counts[kind]["checkable"] += 1
                pool = frames["in" if kind == "hid-in" else "out"]
                if kind == "feature":
                    pool = {**frames["out"], **frames["in"]}
                got = [match_one(p, pool) for p in pats]
                st = [g[0] for g in got]
                res["status"] = ("matched" if all(s == "matched" for s in st) else
                                 "not seen" if all(s == "not seen" for s in st) else "mismatch")
                det, times = [], []
                for n, (s, hit, diffs, note) in enumerate(got):
                    tag = "frame %d: " % (n + 1) if len(got) > 1 else ""
                    if s == "not seen":
                        det.append(tag + "not seen")
                        continue
                    data, info = hit
                    res["steps"] += [x for x in info["steps"] if x not in res["steps"]]
                    times.append(info["t"])
                    if s == "matched":
                        det.append(tag + "%s x%d in %s%s" % (info["how"], info["count"], info["file"],
                                                             " (%s)" % note if note else ""))
                    else:
                        d = ", ".join("[%d] exp %s got %s" % (i, "%02x" % a if a is not None and a >= 0 else "?",
                                                              "%02x" % b if b is not None else "--")
                                      for i, a, b in diffs[:8])
                        det.append(tag + "closest `%s`; %d diff: %s" % (short_hex(data), len(diffs), d))
                if res["status"] == "matched" and times != sorted(times):
                    det.append("note: first occurrences are not in the listed order")
                res["detail"] = "; ".join(det)
                # every frame explained by any pattern counts as known
                res["closest"] = [hit[0] for s_, hit, _, _ in got if s_ == "mismatch"]
                for p in pats:
                    for data in pool:
                        if any(not match_frame(p, view) for view, _ in alignments(p, data)):
                            used.add(data)
            else:
                res["detail"] = "no machine-checkable bytes"
        elif kind in MQTT_KINDS:
            exp = mqtt_expectation(v)
            if exp:
                counts[kind]["checkable"] += 1
                status, m, diffs = match_mqtt(exp[0], exp[1], msgs)
                res["status"] = status
                used_topics.add((exp[0], exp[1].get("Action") if isinstance(exp[1], dict) else None))
                if m:
                    s = step_at(marks, m["t"])
                    res["steps"] = [s] if s else []
                    res["detail"] = "%s in %s" % (exp[0], m["file"])
                    if diffs:
                        shape = all(d[1] in ("value", "length") for d in diffs)
                        res["detail"] += "; %s; " % ("shape ok, values differ" if shape else "structure differs")
                        res["detail"] += ", ".join("%s %s exp %s got %s" % (p, w, json.dumps(a)[:40], json.dumps(b)[:40])
                                                   for p, w, a, b in diffs[:6])
                else:
                    res["detail"] = exp[0]
            else:
                res["detail"] = "no topic/JSON in vector"
        else:
            res["detail"] = "kind not comparable with captures"
        results.append(res)

    for r in results:
        closest = r.pop("closest", [])
        r["explained"] = bool(closest) and all(d in used for d in closest)
    results.sort(key=lambda r: r["explained"])

    unmatched = {}
    for direction, pool in frames.items():
        for data, info in pool.items():
            if data in used:
                continue
            n = 1 if direction == "in" and data[0] == 1 else 3 if data[0] == 0xFF else 4
            g = unmatched.setdefault((direction, hexs(data[:n])), {"frames": 0, "distinct": 0,
                                                                     "example": short_hex(data), "steps": []})
            g["frames"] += info["count"]
            g["distinct"] += 1
            g["steps"] += [s for s in info["steps"] if s not in g["steps"]]
    other = {}
    for m in msgs:
        act = m["payload"].get("Action") if isinstance(m["payload"], dict) else None
        if m["topic"] == MARK_TOPIC or (m["topic"], act) in used_topics or (m["topic"], None) in used_topics:
            continue
        key = m["topic"] + (" " + str(act) if act else "")
        other[key] = other.get(key, 0) + 1

    deny = sorted({short_hex(r["data"]) for r in reports if r["dir"] == "out" and dangerous(r["data"])})
    return {"inputs": list(inputs), "devices": ids, "warnings": warnings,
            "usb_reports": len(reports), "mqtt_messages": len(msgs), "counts": counts, "results": results,
            "unmatched_usb": [{"dir": d, "prefix": p, **g} for (d, p), g in sorted(unmatched.items())],
            "unmatched_mqtt": other, "deny_list_hits": deny,
            "mark": suggest_rows(results, vectors, covers)}


def suggest_rows(results, vectors, covers):
    """Rows whose vectors all matched: candidates only, every field must still be checked."""
    by_id = {(v["file"], v["id"]): v for v in vectors}
    good, bad = {}, set()
    for r in results:
        v = by_id[(r["file"], r["id"])]
        rows = []
        if r["kind"] in HID_KINDS and v.get("bytes"):
            direction = "in" if r["kind"] == "hid-in" else "out"
            for pat in parse_pattern(v["bytes"]) or []:
                for row_list in covers.values():
                    for row in row_list:
                        m = re.fullmatch(r"U8:(out|in|feature):([0-9a-f]{2}(?:-[0-9a-f]{2})*)", row)
                        if m and m.group(1) in (direction, "feature"):
                            pre = [int(x, 16) for x in m.group(2).split("-")]
                            if pat["toks"][:len(pre)] == pre:
                                rows.append(row)
        elif r["kind"] in MQTT_KINDS:
            exp = mqtt_expectation(v)
            if exp:
                rows.append("U4:topic:" + exp[0])
                if isinstance(exp[1], dict) and exp[1].get("Action"):
                    svc = "GameControlService" if "_GCS_" in exp[0] else "FanatecService"
                    rows.append("U4:action:%s:%s" % (svc, exp[1]["Action"]))
        for row in rows:
            if r["status"] == "matched":
                good.setdefault(row, set()).add(r["id"])
            elif r["status"] == "mismatch" and not r["explained"]:
                bad.add(row)
    return {row: sorted(v) for row, v in sorted(good.items()) if row not in bad}


def markdown(rep, mark=False):
    o = ["# Capture diff", "", "Inputs: %s" % ", ".join(rep["inputs"]),
         "USB reports: %d, MQTT messages: %d, devices: %s" % (rep["usb_reports"], rep["mqtt_messages"],
                                                             rep["devices"] or "no descriptors")]
    o += ["Warning: " + w for w in rep["warnings"]]
    if rep["deny_list_hits"]:
        o += ["", "## DENY-LISTED REPORTS IN CAPTURE (stop and tell the user)"]
        o += ["- `%s`" % d for d in rep["deny_list_hits"]]
    tally = {}
    for r in rep["results"]:
        tally[r["status"]] = tally.get(r["status"], 0) + 1
    o += ["", "Summary: " + ", ".join("%s %d" % kv for kv in sorted(tally.items())), "",
          "| kind | vectors | machine-checkable |", "|---|---|---|"]
    o += ["| %s | %d | %d |" % (k, c["total"], c["checkable"]) for k, c in sorted(rep["counts"].items())]
    for status in ("mismatch", "matched", "not seen"):
        rows = [r for r in rep["results"] if r["status"] == status]
        o += ["", "## %s (%d)" % (status, len(rows)), ""]
        if status == "not seen":
            byfile = {}
            for r in rows:
                byfile.setdefault(r["file"], []).append(r["id"])
            o += ["- %s: %s" % (f, ", ".join(i)) for f, i in sorted(byfile.items())]
            continue
        for r in rows:
            step = " [step %s]" % ",".join(r["steps"]) if r["steps"] else ""
            why = " [closest frame matches another vector: probably another value]" if r["explained"] else ""
            o.append("- `%s` (%s, %s)%s%s: %s" % (r["id"], r["kind"], r["file"], step, why, r["detail"]))
    o += ["", "## USB frames no vector explains (%d groups)" % len(rep["unmatched_usb"]), "",
          "| dir | prefix | frames | distinct | steps | example |", "|---|---|---|---|---|---|"]
    o += ["| %s | %s | %d | %d | %s | `%s` |" % (g["dir"], g["prefix"], g["frames"], g["distinct"],
                                                  ",".join(g["steps"][:6]), g["example"])
          for g in rep["unmatched_usb"]]
    o += ["", "## MQTT messages no vector covers", ""]
    o += ["- %s x%d" % kv for kv in sorted(rep["unmatched_mqtt"].items())]
    if mark:
        o += ["", "## Suggested rows to raise to cross-checked (not applied)", "",
              "Check every field of the row first (CONVENTIONS rule 3).", ""]
        o += ["- %s (by %s)" % (row, ", ".join(v)) for row, v in rep["mark"].items()]
    return "\n".join(o) + "\n"


# ---------------------------------------------------------------- self-test
