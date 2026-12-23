"""Writes the rim table that ships with RimLink. Needs the local research folder."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TABLE = ROOT / ".local/rea/spec/protocol/tables/devices.md"
CAPS = ROOT / ".local/rea/sdk/rim-capabilities.json"
OUT = ROOT / "src/rimlink/backends/fanatec/protocol/rims.json"
# raw id, filter rim type, SDK number and code, product name
ROW = re.compile(r"^\| 0x([0-9a-f]{2}) \| \d+ \w+ \| (\d+) (\w+) \| ([^|]+?) \|")


def main():
    caps = {r["rim_type"]: r["caps"] for r in json.loads(CAPS.read_text())["rims"]}
    rims = {}
    for line in TABLE.read_text().splitlines():
        row = ROW.match(line)
        if not row:
            continue
        raw, sdk, code, name = int(row[1], 16), int(row[2]), row[3], row[4]
        if sdk > 1:  # 0 and 1 are placeholders without capabilities
            rims[str(raw)] = {"id": sdk, "code": code, "name": name.replace(" (no SDK name)", ""),
                              "caps": caps.get(sdk, {})}
    OUT.write_text(json.dumps(rims, indent=1) + "\n")
    print(len(rims), "rims")


if __name__ == "__main__":
    main()
