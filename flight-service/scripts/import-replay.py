"""Import scheduled departures from an existing recovery evidence report."""

import argparse
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from flight_import import add_connection_arguments, upload


def build_import(report, source_system=None):
    replay = report["case"]["replay"]
    timezone = ZoneInfo(replay["timezone"])
    flights = []
    for row in report["input"]["flights"]:
        planned = datetime.fromisoformat(row["planned"])
        if planned.tzinfo is None:
            planned = planned.replace(tzinfo=timezone)
        else:
            planned = planned.astimezone(timezone)
        flight = {
            "sourceRecordId": row["id"],
            "flightNumber": row["number"],
            "departureAirport": replay["airport"],
            "arrivalAirport": row["destination"],
            "scheduledDeparture": planned.isoformat(),
        }
        if source_system and not row["id"].startswith("row:"):
            flight["externalFlightId"] = row["id"]
        flights.append(flight)
    return {"sourceBatch": replay["flightSha256"], "sourceSystem": source_system, "flights": flights}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--source-system")
    add_connection_arguments(parser)
    options = parser.parse_args()
    payload = build_import(json.loads(options.report.read_text(encoding="utf-8-sig")), options.source_system)
    print(json.dumps(upload(options.url, options.user, payload)))


if __name__ == "__main__":
    main()
