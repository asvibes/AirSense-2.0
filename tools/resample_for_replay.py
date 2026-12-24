"""Average a high-frequency sensor CSV into one row per minute for Demo Lab.

Demo Lab imports at most 1000 rows at a time, so second-level data covers only
minutes. This reads the file with AirSense's own parser (same unit and validity
rules), writes per-minute means, and never fills gaps or invents readings.

    python -m tools.resample_for_replay INPUT.csv OUTPUT_DIR [--end-now]
"""

import argparse
import csv
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from app.sources.dalton_replay import parse_environmental_csv
from app.timestamps import format_utc

ROWS_PER_FILE = 1000


def resample(source, output_dir, end_now=False) -> list[dict]:
    parsed = parse_environmental_csv(source)
    rooms = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    units = {}
    for item in parsed["readings"]:
        when = datetime.fromisoformat(item["measured_at"].replace("Z", "+00:00"))
        minute = int(when.timestamp() // 60) * 60
        units[item["metric"]] = item["unit"]
        rooms[item["room"]][minute][item["metric"]].append(item["value"])
    if not rooms:
        raise ValueError("No supported readings were found in the file.")

    # One offset for every room and file, so spacing between readings is unchanged.
    offset = 0
    if end_now:
        latest = max(max(minutes) for minutes in rooms.values())
        offset = int(datetime.now(timezone.utc).timestamp() // 60 - 1) * 60 - latest

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for room, minutes in rooms.items():
        stamps = sorted(minutes)
        codes = sorted({code for row in minutes.values() for code in row})
        for part, start in enumerate(range(0, len(stamps), ROWS_PER_FILE), 1):
            chunk = stamps[start:start + ROWS_PER_FILE]
            slug = re.sub(r"[^A-Za-z0-9]+", "-", room).strip("-") or "room"
            path = output_dir / f"{slug}-part{part}.csv"
            with path.open("w", newline="", encoding="utf-8") as file:
                writer = csv.writer(file)
                writer.writerow(["timestamp", *(f"{code} ({units[code]})" for code in codes)])
                for stamp in chunk:
                    row = minutes[stamp]
                    writer.writerow([
                        format_utc(datetime.fromtimestamp(stamp + offset, timezone.utc)),
                        *(sum(row[c]) / len(row[c]) if c in row else "" for c in codes),
                    ])
            written.append({"path": path, "room": room, "rows": len(chunk)})
    return written


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source")
    parser.add_argument("output_dir")
    parser.add_argument("--end-now", action="store_true",
                        help="move all timestamps so the newest is about now (demo only)")
    args = parser.parse_args()
    for item in resample(args.source, args.output_dir, args.end_now):
        print(f"{item['path']}: {item['rows']} minutes for {item['room']}")


if __name__ == "__main__":
    main()
