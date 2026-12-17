"""Interrupt and resume a real analysis job in a fresh local demo workspace."""

import argparse
import base64
import concurrent.futures
import json
import math
import os
from pathlib import Path
import signal
import socket
import subprocess
import tempfile
import time
from urllib.error import URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[2]
DATE = "2025-05-24"
SCENARIO = {"one": DATE + " 08:00:00", "two": DATE + " 11:00:00"}


def request(base, path, payload=None):
    user = os.getenv("APP_SECURITY_USERNAME", "admin")
    password = os.getenv("APP_SECURITY_PASSWORD", "admin")
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    headers = {"Authorization": f"Basic {token}"}
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode()
    with urlopen(Request(base + path, data=body, headers=headers), timeout=15) as response:
        return response.read()


def read_json(base, path, payload=None):
    return json.loads(request(base, path, payload))


def wait_for(predicate, timeout, description):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        result = predicate()
        if result:
            return result
        time.sleep(0.2)
    raise TimeoutError(description)


def start_server(jar, profile, port, workspace, label):
    env = dict(os.environ, AIRLINE_PROJECT_ROOT=str(ROOT), AIRLINE_DATA_ROOT=str(workspace / "data"),
               AIRLINE_WORKERS="1", AIRLINE_JOB_LEASE="PT5S", AIRLINE_JOB_MAX_ATTEMPTS="3")
    with (workspace / f"{label}.log").open("wb") as log:
        return subprocess.Popen(
            ["java", "-jar", str(jar), f"--spring.profiles.active={profile}",
             "--server.address=127.0.0.1", f"--server.port={port}"],
            cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=os.name != "nt")


def stop_tree(server):
    if server.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(server.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, check=True)
    else:
        os.killpg(server.pid, signal.SIGKILL)
    server.wait(timeout=15)


def wait_for_health(server, base):
    def healthy():
        if server.poll() is not None:
            raise RuntimeError("Spring Boot exited. See the server log in the demo workspace.")
        try:
            return read_json(base, "/actuator/health")["status"] == "UP"
        except URLError:
            return False
    wait_for(healthy, 60, "Spring Boot did not become ready")


def exercise(args, workspace, port):
    base = f"http://127.0.0.1:{port}"
    server = start_server(args.jar, args.profile, port, workspace, "before-restart")
    try:
        wait_for_health(server, base)
        job_id = read_json(base, "/api/apply-stops", SCENARIO)["jobId"]
        job_url = f"/api/analytics/jobs/{job_id}"
        job_dir = workspace / "data" / "jobs" / job_id
        def model_started():
            if args.expect_legacy_interruption:
                return (job_dir / "recover.log").exists()
            return any(job_dir.glob("steps/0/*/recover.log"))

        wait_for(model_started, 30, "Model process did not start")
        live = read_json(base, job_url)
        assert live["status"] == "running", live
        print(f"Stopping Java and its model process while job {job_id} is running")
        stop_tree(server)
        interrupted_at = time.monotonic()

        server = start_server(args.jar, args.profile, port, workspace, "after-restart")
        wait_for_health(server, base)
        if args.expect_legacy_interruption:
            state = read_json(base, job_url)
            assert state["status"] == "interrupted", state
            print("Previous version: job remains interrupted and requires resubmission.")
            return

        def completed():
            state = read_json(base, job_url)
            if state["status"] in ("failed", "interrupted"):
                raise RuntimeError(f"Job did not resume: {state}")
            return state if state["status"] == "completed" else None

        job = wait_for(completed, 180, "Job did not finish after restart")
        assert [step["attempts"] for step in job["steps"]] == [2, 1], job
        print(f"Same job resumed and completed in {time.monotonic() - interrupted_at:.2f} s after stopping.")

        result = read_json(base, "/api/analytics/results/" + DATE)
        assert result["jobId"] == job_id
        schedule = read_json(base, result["scheduleUrl"])
        assert schedule == read_json(base, "/DQN/schedule.json") and len(schedule) > 0
        assert read_json(base, result["backlogUrl"])["AI_dep_delay"]
        assert request(base, result["imageUrl"]).startswith(b"\x89PNG")
        print(f"One published version returned {len(schedule)} schedule rows, backlog and PNG.")

        def duplicate_request(_):
            start = time.perf_counter()
            repeat = read_json(base, "/api/apply-stops", SCENARIO)
            assert repeat["jobId"] == job_id and repeat["reused"], repeat
            return (time.perf_counter() - start) * 1000

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as clients:
            elapsed = sorted(clients.map(duplicate_request, range(20)))
        p95 = elapsed[math.ceil(0.95 * len(elapsed)) - 1]
        print(f"20 repeat submissions returned the same job ID. HTTP elapsed p95 {p95:.2f} ms.")
        metrics = request(base, "/actuator/prometheus").decode()
        for metric in ("airline_analytics_queue_wait_seconds_count", "airline_analytics_stage_duration_seconds_count",
                       "airline_analytics_stage_retries_total", "http_server_requests_seconds_count"):
            assert metric in metrics, metric
        (workspace / "metrics.prom").write_text(metrics, encoding="utf-8")
    finally:
        stop_tree(server)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    default_jar = ROOT / "springboot-enterprise" / "target" / "platform-1.0.0.jar"
    parser.add_argument("--jar", type=Path, default=default_jar)
    parser.add_argument("--profile", choices=("airline-local", "dev"), default="airline-local",
                        help="For dev, configure DB_URL to an empty PostgreSQL test database first.")
    parser.add_argument("--expect-legacy-interruption", action="store_true")
    args = parser.parse_args()
    args.jar = args.jar.resolve(strict=True)
    workspace = Path(tempfile.mkdtemp(prefix="airline-restart-demo-"))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    print(f"Demo workspace: {workspace}")
    exercise(args, workspace, port)


if __name__ == "__main__":
    main()
