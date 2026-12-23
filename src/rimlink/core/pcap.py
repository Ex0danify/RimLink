"""USBPcap (link type 249) HID report extraction. Files: dpkt reads the pcap/pcapng containers.
Live captures: PcapStream reads the classic pcap that USBPcapCMD writes into a pipe."""
import collections
import os
import struct

import dpkt

USBPCAP = 249
MAX_RECORD = 1 << 24  # a longer record means the stream is damaged, not a real packet
# magic -> (byte order, seconds per timestamp fraction)
PCAP_MAGIC = {b"\xd4\xc3\xb2\xa1": ("<", 1e-6), b"\xa1\xb2\xc3\xd4": (">", 1e-6),
              b"\x4d\x3c\xb2\xa1": ("<", 1e-9), b"\xa1\xb2\x3c\x4d": (">", 1e-9)}


def read_packets(path):
    """Yield (timestamp, linktype, payload). USBPcapCMD is stopped while it writes, so a file
    that ends in the middle of a record is normal: it ends after the last whole one."""
    if not os.path.getsize(path):
        return
    with open(path, "rb") as f:
        try:
            reader = dpkt.pcap.UniversalReader(f)
            link = reader.datalink()
            for ts, packet in reader:
                yield float(ts), link, packet
        except dpkt.NeedData:
            return


def read_exactly(stream, n):
    """-> n bytes, or None when the stream ends first."""
    buf = b""
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf


class PcapStream:
    """Iterate (timestamp, linktype, payload) over a classic pcap byte stream until it ends.
    `opened` turns true once the file header has arrived, which USBPcapCMD only sends after it
    could open the root hub. A record cut off by the end of the stream is dropped."""

    def __init__(self, stream):
        self.stream, self.opened, self.link = stream, False, None

    def __iter__(self):
        head = read_exactly(self.stream, 24)
        if head is None:
            return
        if head[:4] not in PCAP_MAGIC:
            raise ValueError("not a pcap stream")
        order, unit = PCAP_MAGIC[head[:4]]
        self.link = struct.unpack_from(order + "I", head, 20)[0]
        self.opened = True
        while (record := read_exactly(self.stream, 16)) is not None:
            sec, frac, length, _ = struct.unpack(order + "IIII", record)
            if length > MAX_RECORD:
                raise ValueError("damaged pcap stream (record of %d bytes)" % length)
            data = read_exactly(self.stream, length)
            if data is None:
                return
            yield sec + frac * unit, self.link, data


class UsbDecoder:
    """USBPcap records -> HID report dicts. Device addresses are per root hub: one decoder per hub.

    only_vid drops every report of other vendors and of devices whose device descriptor was not
    seen (USBPcapCMD --inject-descriptors supplies those of devices connected at the start)."""

    def __init__(self, only_vid=None, source=""):
        self.only_vid, self.source = only_vid, source
        self.ids, self.pending = {}, {}  # {(bus, dev): (vid, pid)}, {irp: (dir, how, report id)}
        self.packets = self.skipped = 0
        self.unidentified = collections.Counter()  # (bus, dev) -> reports dropped for lack of a descriptor

    def feed(self, ts, link, pkt):
        """One record -> the reports in it (a list, usually empty or one)."""
        self.packets += 1
        if link != USBPCAP or len(pkt) < 27:
            self.skipped += 1
            return []
        hlen, irp, _status, _func, info, bus, dev, ep, xfer, dlen = struct.unpack_from("<HQIHBHHBBI", pkt)
        if len(pkt) < hlen + dlen:  # cut off: half a report is worse than none
            return []
        data = pkt[hlen:hlen + dlen]
        done = info & 1
        key, out = (bus, dev), []

        def add(direction, how, payload):
            if not payload:
                return
            if key not in self.ids:
                self.unidentified[key] += 1
            if self.only_vid is None or self.ids.get(key, (None,))[0] == self.only_vid:
                out.append({"t": ts, "dir": direction, "how": how, "dev": key, "ep": ep,
                            "data": bytes(payload), "file": self.source})

        if xfer == 2 and done and len(data) >= 18 and data[0] == 18 and data[1] == 1:
            self.ids[key] = struct.unpack_from("<HH", data, 8)
        if xfer == 1:
            if ep & 0x80 and done:
                add("in", "interrupt", data)
            elif not ep & 0x80 and not done:
                add("out", "interrupt", data)
        elif xfer == 2:
            stage = pkt[27] if hlen >= 28 else 1
            if stage == 0 and not done and len(data) >= 8:
                rtype, req, wvalue = struct.unpack_from("<BBH", data)
                rid, rclass = wvalue & 0xFF, wvalue >> 8
                if rtype == 0x21 and req == 9:
                    how = "set_report/%s" % {2: "output", 3: "feature"}.get(rclass, rclass)
                    if len(data) > 8:
                        add("out", how, data[8:] if rid else b"\x00" + data[8:])
                    else:
                        self.pending[irp] = ("out", how, rid)
                elif rtype == 0xA1 and req == 1:
                    self.pending[irp] = ("in", "get_report/%d" % rclass, rid)
            elif irp in self.pending and data:
                direction, how, rid = self.pending[irp]
                if (direction == "in") == bool(done):
                    del self.pending[irp]
                    add(direction, how, data if rid else b"\x00" + data)
        return out


def usb_reports(path, only_vid=None):
    """only_vid drops every report of other vendors and of unidentified devices while reading.

    -> (list of report dicts, {(bus, dev): (vid, pid)}, other-linktype count)."""
    decoder = UsbDecoder(only_vid, os.path.basename(str(path)))
    reports = []
    for ts, link, pkt in read_packets(path):
        reports += decoder.feed(ts, link, pkt)
    return reports, decoder.ids, decoder.skipped
