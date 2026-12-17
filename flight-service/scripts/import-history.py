"""Backfill flight instances from the existing historical flight CSV format."""

import argparse
import csv
import hashlib
import io
import json
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from flight_import import add_connection_arguments, upload


COLUMNS = ("唯一序列号", "航班号", "计划起飞站四字码", "计划到达站四字码", "计划离港时间")
AIRPORT = re.compile(r"[A-Z][A-Z0-9]{3}")


def build_import(path, source_system, timezone):
    raw = path.read_bytes()
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    missing = set(COLUMNS).difference(reader.fieldnames or ())
    if missing:
        raise ValueError("Missing CSV columns: " + ", ".join(sorted(missing)))

    flights = []
    records = set()
    for row in reader:
        source_id, number, origin, destination, planned = ((row[key] or "").strip() for key in COLUMNS)
        source_id = re.sub(r"^(\d+)\.0+$", r"\1", source_id)
        if not source_id or len(source_id) > 128 or source_id.startswith("row:") or source_id in records:
            raise ValueError(f"CSV line {reader.line_num}: missing, invalid, or duplicate source record ID")
        if not number or len(number) > 128 or not AIRPORT.fullmatch(origin) or not AIRPORT.fullmatch(destination):
            raise ValueError(f"CSV line {reader.line_num}: invalid flight number or airport code")
        try:
            departure = datetime.fromisoformat(planned)
        except ValueError as error:
            raise ValueError(f"CSV line {reader.line_num}: invalid planned departure") from error
        if departure.tzinfo is None:
            departure = departure.replace(tzinfo=timezone)
        else:
            departure = departure.astimezone(timezone)
        records.add(source_id)
        flights.append({
            "sourceRecordId": source_id,
            "externalFlightId": source_id,
            "flightNumber": number,
            "departureAirport": origin,
            "arrivalAirport": destination,
            "scheduledDeparture": departure.isoformat(),
        })
    if not flights:
        raise ValueError("The CSV has no flight records")
    return {"sourceBatch": hashlib.sha256(raw).hexdigest(), "sourceSystem": source_system, "flights": flights}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--source-system", required=True)
    parser.add_argument("--timezone", default="Asia/Shanghai")
    add_connection_arguments(parser)
    options = parser.parse_args()
    try:
        payload = build_import(options.csv, options.source_system, ZoneInfo(options.timezone))
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(upload(options.url, options.user, payload)))


if __name__ == "__main__":
    main()
