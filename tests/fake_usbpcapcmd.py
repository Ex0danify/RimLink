"""Stands in for USBPcapCMD.exe in tests. argv: <folder> <device>, e.g. ... \\\\.\\USBPcap2.

<folder>/<hub>.err is written to standard error first; the process then ends, unless <hub>.hang
exists. <folder>/<hub>.pcap is written to standard output. Then it waits to be terminated, like the
real one."""
import sys
import time
from pathlib import Path

folder, hub = Path(sys.argv[1]), sys.argv[2].rsplit("\\", 1)[-1]
err = folder / (hub + ".err")
if err.exists():
    sys.stderr.write(err.read_text())
    sys.stderr.flush()
    if not (folder / (hub + ".hang")).exists():
        sys.exit(0)
pcap = folder / (hub + ".pcap")
if pcap.exists():
    sys.stdout.buffer.write(pcap.read_bytes())
    sys.stdout.buffer.flush()
time.sleep(60)
