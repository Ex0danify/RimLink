"""Strip user/host names, serial numbers, mail, MAC and LAN addresses before anything is shared."""
import getpass
import json
import os
import re
import socket

SECRET_KEY = re.compile(r"serial|token|passw|e-?mail|account|licen[cs]e|steam_?id|user_?name|mac_?addr", re.I)
NET_KEY = re.compile(r"(^|_)ip(_?address)?$|ipaddress|host_?name", re.I)
PATTERNS = [
    (re.compile(r"([a-z]:[\\/]+Users[\\/]+)(?!Public\b)[^\\/\"'<>|\r\n]+", re.I), r"\1<user>"),
    (re.compile(r"(/home/|/run/media/)[^/\\\"'<>|\s]+"), r"\1<user>"),
    (re.compile(r"(vid_0eb7&pid_[0-9a-f]{4}[^#\\/\s\"]*[#\\]+)[^#\\/\s{}\"]+", re.I), r"\1<instance>"),
    (re.compile(r"(serial\w*(?: number)?[\"']?\s*[:=]\s*[\"']?)(?!<)[\w-]{4,}", re.I), r"\1<serial>"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "<email>"),
    (re.compile(r"\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", re.I), "<mac>"),
    # 10.x is left alone on purpose: it is indistinguishable from a firmware version
    (re.compile(r"\b(?:192\.168|172\.(?:1[6-9]|2\d|3[01])|169\.254)\.\d{1,3}\.\d{1,3}\b"), "<lan-ip>"),
]


def local_names():
    names = [os.environ.get("USERNAME"), os.environ.get("COMPUTERNAME"), socket.gethostname()]
    try:
        names.append(getpass.getuser())
    except (OSError, KeyError, ImportError):
        pass
    return names


class Redactor:
    def __init__(self, names=None):
        names = local_names() if names is None else names
        words = sorted({n for n in names if n and len(n) >= 3}, key=len, reverse=True)
        alternatives = "|".join(map(re.escape, words))
        self.names = (re.compile(r"(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])" % alternatives, re.I)
                      if words else None)

    def text(self, s):
        for pattern, repl in PATTERNS:
            s = pattern.sub(repl, s)
        return self.names.sub("<name>", s) if self.names else s

    def value(self, v, key=""):
        """Redact a decoded JSON value; strings holding JSON are decoded, redacted and re-encoded."""
        if key and v not in (None, "") and not isinstance(v, (bool, dict, list)):
            if SECRET_KEY.search(key) or NET_KEY.search(key):
                return "<redacted>"
        if isinstance(v, dict):
            # keys are the app's schema, not user data: rewriting them would damage the evidence
            return {k: self.value(x, k) for k, x in v.items()}
        if isinstance(v, list):
            return [self.value(x, key) for x in v]
        if isinstance(v, str):
            if v.lstrip()[:1] in ("{", "["):
                try:
                    return json.dumps(self.value(json.loads(v), key))
                except ValueError:
                    pass
            return self.text(v)
        return v

    def payload(self, raw):
        """MQTT payload bytes -> redacted text."""
        return self.value(raw.decode("utf-8", "replace"))
