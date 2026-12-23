"""USBPcap (link type 249) HID report extraction; dpkt reads the pcap/pcapng containers."""
import os
import struct

import dpkt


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


def usb_reports(path, only_vid=None):
    """only_vid drops every report of other vendors and of unidentified devices while reading.

    -> (list of report dicts, {(bus, dev): (vid, pid)}, other-linktype count)."""
    reports, ids, pending, skipped = [], {}, {}, 0
    for ts, link, pkt in read_packets(path):
        if link != 249 or len(pkt) < 27:
            skipped += 1
            continue
        hlen, irp, _status, _func, info, bus, dev, ep, xfer, dlen = struct.unpack_from("<HQIHBHHBBI", pkt)
        if len(pkt) < hlen + dlen:  # cut off: half a report is worse than none
            continue
        data = pkt[hlen:hlen + dlen]
        done = info & 1
        key = (bus, dev)

        def add(direction, how, payload, k=key, e=ep):
            if payload and (only_vid is None or ids.get(k, (None,))[0] == only_vid):
                reports.append({"t": ts, "dir": direction, "how": how, "dev": k, "ep": e,
                                "data": bytes(payload), "file": os.path.basename(str(path))})

        if xfer == 2 and done and len(data) >= 18 and data[0] == 18 and data[1] == 1:
            ids[key] = struct.unpack_from("<HH", data, 8)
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
                        pending[irp] = ("out", how, rid)
                elif rtype == 0xA1 and req == 1:
                    pending[irp] = ("in", "get_report/%d" % rclass, rid)
            elif irp in pending and data:
                direction, how, rid = pending[irp]
                if (direction == "in") == bool(done):
                    del pending[irp]
                    add(direction, how, data if rid else b"\x00" + data)
    return reports, ids, skipped
