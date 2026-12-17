"""Shared HTTP client for the flight import commands."""

import base64
import getpass
import json
import os
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def add_connection_arguments(parser):
    parser.add_argument("--url", default="http://127.0.0.1:8081")
    parser.add_argument("--user", default=os.environ.get("FLIGHT_API_USER", "operator"))


def upload(url, user, payload, chunk_size=500):
    token = os.environ.get("AIRLINE_ACCESS_TOKEN")
    if token:
        authorization = f"Bearer {token}"
    else:
        password = os.environ.get("SPRING_SECURITY_USER_PASSWORD") or getpass.getpass("Flight service password: ")
        credentials = base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
        authorization = f"Basic {credentials}"
    counts = {"created": 0, "reused": 0}
    flights = payload["flights"]
    for offset in range(0, len(flights), chunk_size):
        chunk = {**payload, "flights": flights[offset:offset + chunk_size]}
        request = Request(
            url.rstrip("/") + "/api/v1/flight-instances/imports",
            method="POST",
            data=json.dumps(chunk).encode(),
            headers={
                "Authorization": authorization,
                "Content-Type": "application/json",
                "X-Requested-With": "XMLHttpRequest",
            },
        )
        try:
            with urlopen(request, timeout=30) as response:
                result = json.load(response)
        except HTTPError as error:
            raise SystemExit(f"After {offset} rows: HTTP {error.code} {error.read().decode()}") from None
        except OSError as error:
            raise SystemExit(f"Stopped at row {offset + 1}: {error}") from None
        for key in counts:
            counts[key] += result[key]
    return counts
