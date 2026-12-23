#!/usr/bin/env python3
"""Build the tool's step list (sessions.json) from the tables in docs/capture.md.

Usage (repo root): python3 tools/gen_sessions.py"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "docs/capture.md"
OUT = ROOT / "src/rimlink/backends/fanatec/capture/sessions.json"
TIERS = {"ordinary": "P", "stored": "C", "motor": "M", "optional": "S"}


def parse(text):
    sessions, cur = [], None
    body = text.split("\n## All steps\n", 1)[1].split("\n## ", 1)[0]
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    for line in body.splitlines():
        head = re.match(r"^### (\w+)\. (.+)$", line)
        if head:
            cur = {"id": head[1], "title": head[2], "before": "", "steps": []}
            sessions.append(cur)
        elif cur is None or not line or line.startswith(("| step ", "|---")):
            continue
        elif line.startswith("|"):
            sid, kind, action, question = (c.strip() for c in line.strip("|").split("|"))
            cur["steps"].append({"id": sid, "tier": TIERS[kind], "action": action,  # <br> = one more question
                                 "ask": [q.strip() for q in question.split("<br>") if q.strip()]})
        else:
            cur["before"] = (cur["before"] + " " + line).strip()
    return sessions


def render(sessions):
    return json.dumps({"app_version": "1.7.2.3", "sessions": sessions}, indent=1) + "\n"


def main():
    sessions = parse(SOURCE.read_text(encoding="utf-8"))
    OUT.write_text(render(sessions), encoding="utf-8")
    print("%d sections, %d steps -> %s" % (len(sessions), sum(len(s["steps"]) for s in sessions), OUT))


if __name__ == "__main__":
    main()
