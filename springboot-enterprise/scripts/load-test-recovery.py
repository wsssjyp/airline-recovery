"""Benchmark recovery queries and real model jobs on a local instance or deployment."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
import hashlib
from http.client import HTTPConnection, HTTPException, IncompleteRead
import json
import math
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time

try:
    import psutil
except ImportError:
    psutil = None


ROOT = Path(__file__).resolve().parents[2]
PROJECT = ROOT / 'springboot-enterprise'
CASE_PATH = '/api/recovery/cases/'
DATE = '2025-05-24'
TERMINAL = {'completed', 'failed'}
POLL_SECONDS = 0.5


def summarize(values):
    ordered = sorted(values)
    if not ordered:
        return {'count': 0}
    result = {'count': len(ordered)}
    for percentile in (50, 95, 99):
        result[f'p{percentile}'] = round(ordered[math.ceil(len(ordered) * percentile / 100) - 1], 2)
    result['max'] = round(ordered[-1], 2)
    return result


def write_result(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


class RejectedRequest(RuntimeError):
    def __init__(self, method, path, status, payload, retry_after):
        super().__init__(f'{method} {path}: HTTP {status}: {payload}')
        self.status = status
        self.code = payload.get('code') if isinstance(payload, dict) else None
        self.retry_after = retry_after


def call(port, path, body=None, timeout=8):
    connection = HTTPConnection('127.0.0.1', port, timeout=timeout)
    try:
        method = 'POST' if body is not None else 'GET'
        headers = {'Content-Type': 'application/json'} if body is not None else {}
        connection.request(method, path, json.dumps(body).encode() if body is not None else None, headers)
        response = connection.getresponse()
        try:
            content = response.read()
        except IncompleteRead as failure:
            raise RuntimeError(f'{method} {path}: HTTP {response.status}, incomplete response '
                               f'({len(failure.partial)} bytes read)') from failure
        if response.status not in (200, 201):
            try:
                payload = json.loads(content)
            except ValueError:
                payload = content.decode('utf-8', errors='replace')
            raise RejectedRequest(method, path, response.status, payload, response.getheader('Retry-After'))
        return json.loads(content)
    finally:
        connection.close()


def wait_until_healthy(port, process):
    deadline = time.monotonic() + 65
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f'Isolated Spring Boot exited with {process.returncode}')
        try:
            if call(port, '/actuator/health', timeout=1)['status'] == 'UP':
                return
        except (OSError, HTTPException, RuntimeError):
            pass
        time.sleep(0.4)
    raise TimeoutError('The isolated server did not become healthy')


@contextmanager
def isolated_server(jar, data, workers, baseline_workers):
    with socket.socket() as candidate:
        candidate.bind(('127.0.0.1', 0))
        port = candidate.getsockname()[1]
    env = dict(os.environ, AIRLINE_PROJECT_ROOT=ROOT.as_posix(), AIRLINE_DATA_ROOT=data.as_posix(),
               AIRLINE_PYTHON=sys.executable, AIRLINE_WORKERS=str(workers), AIRLINE_BASELINE_WORKERS=str(baseline_workers))
    with (data / 'spring.log').open('wb') as logs:
        command = ['java', '-jar', str(jar), '--spring.profiles.active=airline-local', f'--server.port={port}']
        process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=logs, stderr=subprocess.STDOUT)
        try:
            wait_until_healthy(port, process)
            yield port, process.pid
        finally:
            if process.poll() is None:
                children = []
                if psutil:
                    try:
                        children = psutil.Process(process.pid).children(recursive=True)
                    except psutil.NoSuchProcess:
                        pass
                for child in reversed(children):
                    try:
                        child.terminate()
                    except psutil.NoSuchProcess:
                        pass
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)


@contextmanager
def observe_resources(pid):
    stats = {}
    if psutil is None or not pid:
        yield stats
        return
    done = Event()

    def sample():
        parents = [psutil.Process(value) for value in ([pid] if isinstance(pid, int) else pid)]
        samples = []
        previous = {}
        previous_at = time.monotonic()
        psutil.cpu_percent()
        while not done.is_set():
            now = time.monotonic()
            cpu_times = {}
            memory = 0
            processes = {}
            for parent in parents:
                try:
                    processes.update((process.pid, process) for process in [parent, *parent.children(recursive=True)])
                except psutil.NoSuchProcess:
                    continue
            for process in processes.values():
                try:
                    c = process.cpu_times()
                    memory += process.memory_info().rss
                    cpu_times[process.pid] = c.user + c.system
                except psutil.NoSuchProcess:
                    continue
            core_use = None
            if previous and now > previous_at:
                core_use = sum(value - previous.get(key, value) for key, value in cpu_times.items()) / (now - previous_at)
            samples.append((memory / 2**20, core_use, psutil.cpu_percent()))
            previous, previous_at = cpu_times, now
            done.wait(0.7)
        if samples:
            stats['samples'] = len(samples)
            stats['processTreePeakRssMiB'] = round(max(sample[0] for sample in samples), 1)
            stats['processTreeCpuCores'] = summarize([sample[1] for sample in samples if sample[1] is not None])
            stats['hostCpuPercent'] = summarize([sample[2] for sample in samples[1:]])

    sampler = Thread(target=sample, daemon=True)
    sampler.start()
    try:
        yield stats
    finally:
        done.set()
        sampler.join(timeout=5)


def poll_case(port, entry):
    try:
        case = call(port, CASE_PATH + entry['caseId'])
    except (OSError, HTTPException, RuntimeError, ValueError):
        entry['pollErrors'] += 1
        return False
    details = entry['candidates']
    for candidate in case['candidates']:
        if candidate['status'] in TERMINAL and candidate['method'] not in details:
            details[candidate['method']] = {
                **candidate, 'readyMs': round((time.monotonic() - entry['submittedAt']) * 1000, 1),
            }
    return len(details) == len(case['candidates'])


def ready_cases(port, submissions, timeout):
    pending = {submission['caseId']: submission for submission in submissions}
    deadline = time.monotonic() + timeout
    while pending and time.monotonic() < deadline:
        for case_id, entry in list(pending.items()):
            if poll_case(port, entry):
                pending.pop(case_id)
        if pending:
            time.sleep(POLL_SECONDS)
    for entry in submissions:
        entry['timedOut'] = entry['caseId'] in pending
        entry.pop('submittedAt')
    return submissions


def submit_case(port, path, body):
    start = time.monotonic()
    replay = call(port, path, body, timeout=140)
    return {'caseId': replay['id'], 'sourceCaseId': replay.get('sourceCaseId'), 'submittedAt': start,
            'submissionMs': round((time.monotonic() - start) * 1000, 1), 'candidates': {}, 'pollErrors': 0}


def get_evidence(port, entry, expected=None):
    for method, candidate in entry['candidates'].items():
        status = call(port, '/api/analytics/jobs/' + candidate['jobId'])
        candidate['steps'] = status['steps']
        if candidate['status'] == 'completed':
            evaluation = call(port, candidate['evidenceUrl'])
            candidate['generationMillis'] = evaluation['generationMillis']
            candidate['valid'] = evaluation['valid']
            candidate['metrics'] = evaluation['metrics']
            if expected is not None:
                candidate['agreesWithSeed'] = all(evaluation[field] == expected[method][field]
                                                  for field in ('valid', 'metrics', 'flights', 'issues', 'backlog'))


def load_targets(case):
    case_id = case['replay']['id']
    dqn = next(p for p in case['candidates'] if p['method'] == 'dqn')
    return [
        ('case', 'GET', CASE_PATH + case_id, None),
        *((p['method']+'_evidence', 'GET', p['evidenceUrl'], None) for p in case['candidates']),
        ('job', 'GET', '/api/analytics/jobs/' + dqn['jobId'], None),
        ('explanation', 'POST', CASE_PATH + case_id + '/explanation', b'{"flightReferences":["114926532"]}'),
    ]


def read_load(port, pid, targets, concurrency, seconds):
    release = Event()
    ends = 0

    def drive(index):
        connection = HTTPConnection('127.0.0.1', port, timeout=5)
        latencies = defaultdict(list)
        errors = Counter()
        index %= len(targets)
        release.wait()
        try:
            while time.monotonic() < ends:
                endpoint, method, path, body = targets[index]
                index = (index + 1) % len(targets)
                started = time.perf_counter()
                try:
                    headers = {'Content-Type': 'application/json'} if body else {}
                    connection.request(method, path, body, headers)
                    response = connection.getresponse()
                    payload = response.read()
                    elapsed = (time.perf_counter() - started) * 1000
                    if response.status == 200 and payload.startswith(b'{'):
                        latencies[endpoint].append(elapsed)
                    else:
                        errors[f'{endpoint}: HTTP {response.status} or unexpected body'] += 1
                except (OSError, HTTPException) as error:
                    errors[f'{endpoint}: {type(error).__name__}'] += 1
                    connection.close()
        finally:
            connection.close()
        return latencies, errors

    totals = defaultdict(list)
    errors = Counter()
    with observe_resources(pid) as resources, ThreadPoolExecutor(max_workers=concurrency) as pool:
        workers = [pool.submit(drive, i) for i in range(concurrency)]
        start = time.monotonic()
        ends = start + seconds
        release.set()
        for task in workers:
            latencies, failures = task.result()
            errors.update(failures)
            for key, values in latencies.items():
                totals[key].extend(values)
        elapsed = time.monotonic() - start
    all_latencies = [value for row in totals.values() for value in row]
    return {'concurrency': concurrency, 'wallSeconds': round(elapsed, 3), 'successful': len(all_latencies),
            'errors': dict(errors), 'rps': round(len(all_latencies) / elapsed, 2), 'latencyMs': summarize(all_latencies),
            'perEndpointLatencyMs': {key: summarize(values) for key, values in sorted(totals.items())}, 'resources': resources}


def job_burst(port, pid, seed, expected, targets, count, mixed_readers, duration, timeout):
    with observe_resources(pid) as resources, ThreadPoolExecutor(max_workers=count + 1) as pool:
        started = time.monotonic()
        futures = [pool.submit(submit_case, port, CASE_PATH + seed + '/replay', {}) for _ in range(count)]
        entries = []
        errors = []
        for future in futures:
            try:
                entries.append(future.result())
            except (OSError, HTTPException, RuntimeError, ValueError) as failure:
                errors.append(str(failure))
        reading = pool.submit(read_load, port, pid, targets, mixed_readers, duration) if mixed_readers else None
        ready_cases(port, entries, timeout)
        elapsed = time.monotonic() - started
        for entry in entries:
            get_evidence(port, entry, expected)
        mixed = reading.result() if reading else None
    return {'submitted': count, 'wallSeconds': round(elapsed, 3), 'submissionErrors': errors,
            'submissionLatencyMs': summarize([entry['submissionMs'] for entry in entries]),
            'cases': entries, 'resources': resources, 'mixedReads': mixed}


def sustained_submissions(port, pid, seed, expected, targets, readers, seconds, rate, timeout):
    queue_path = '/api/analytics/queue'
    replay_path = CASE_PATH + seed + '/replay'
    sample = call(port, queue_path)
    if sample['pendingSteps']:
        raise RuntimeError('The sustained submission benchmark needs an empty queue')
    initial_capacity = sample['maxPendingSteps']
    entries, rejections, submit_errors, queue_errors, queue_samples = [], [], [], [], []
    started = time.monotonic()

    def sample_queue():
        try:
            load = call(port, queue_path)
            queue_samples.append({'elapsedSeconds': round(time.monotonic() - started, 3), **load})
        except (OSError, HTTPException, RuntimeError, ValueError) as failure:
            queue_errors.append(str(failure))

    def arrival(planned):
        time.sleep(max(0, planned - time.monotonic()))
        sent = time.monotonic()
        dispatch_ms = round((sent - planned) * 1000, 1)
        try:
            return {'outcome': 'accepted', **submit_case(port, replay_path, {}), 'dispatchDelayMs': dispatch_ms}
        except RejectedRequest as failure:
            return {'outcome': 'rejected', 'httpStatus': failure.status, 'code': failure.code,
                    'retryAfter': failure.retry_after, 'latencyMs': round((time.monotonic() - sent) * 1000, 1),
                    'dispatchDelayMs': dispatch_ms}
        except (OSError, HTTPException, RuntimeError, ValueError) as failure:
            return {'outcome': 'error', 'error': repr(failure), 'dispatchDelayMs': dispatch_ms}

    delays = []
    attempted = math.ceil(seconds * rate)
    pending = {}
    with observe_resources(pid) as resources, ThreadPoolExecutor(max_workers=max(4, math.ceil(rate * 2)) + 1) as pool:
        reading = pool.submit(read_load, port, pid, targets, readers, seconds) if readers else None
        submitting = {pool.submit(arrival, started + index / rate) for index in range(attempted)}
        deadline = started + seconds + timeout
        while time.monotonic() < deadline:
            for work in tuple(submitting):
                if not work.done():
                    continue
                submitting.remove(work)
                outcome = work.result()
                delays.append(outcome.pop('dispatchDelayMs'))
                status = outcome.pop('outcome')
                if status == 'accepted':
                    entries.append(outcome)
                    pending[outcome['caseId']] = outcome
                elif status == 'rejected':
                    rejections.append(outcome)
                else:
                    submit_errors.append(outcome['error'])
            for case_id, entry in tuple(pending.items()):
                if poll_case(port, entry):
                    pending.pop(case_id)
            sample_queue()
            if not submitting and not pending and time.monotonic() >= started + seconds:
                break
            time.sleep(POLL_SECONDS)
        if submitting:
            raise TimeoutError('Some scheduled submissions did not return before the benchmark deadline')
        drained_after = round(time.monotonic() - started - seconds, 3) if not pending else None
        for entry in entries:
            entry['timedOut'] = entry['caseId'] in pending
            entry.pop('submittedAt')
            get_evidence(port, entry, expected)
        mixed = reading.result() if reading else None
    return {'durationSeconds': seconds, 'submissionsPerSecond': rate, 'attempted': attempted,
            'dispatchDelayMs': summarize(delays), 'accepted': len(entries),
            'acceptedLatencyMs': summarize([entry['submissionMs'] for entry in entries]),
            'rejected': rejections, 'submitErrors': submit_errors, 'queueErrors': queue_errors,
            'queueCapacity': initial_capacity, 'queueSamples': queue_samples,
            'peakPendingSteps': max((sample['pendingSteps'] for sample in queue_samples), default=None),
            'finalPendingSteps': queue_samples[-1]['pendingSteps'] if queue_samples else None,
            'drainedSecondsAfterSubmissionWindow': drained_after,
            'cases': entries, 'resources': resources, 'mixedReads': mixed}


def copy_fixture(report, destination):
    fixture = json.loads(report.read_text(encoding='utf-8'))
    if fixture.get('error') or not fixture.get('seedCases'):
        raise ValueError('The fixture report must have a completed benchmark seed')
    with socket.socket() as connection:
        connection.settimeout(1)
        if connection.connect_ex(('127.0.0.1', fixture['port'])) == 0:
            raise ValueError('Shut down the fixture benchmark instance before copying its database')
    shutil.copytree(Path(fixture['runtimeData']), destination, dirs_exist_ok=True)
    return fixture['seedCases']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jar', type=Path, default=PROJECT / 'target/platform-1.0.0.jar')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--baseline-workers', type=int, default=1)
    parser.add_argument('--reuse-fixture', type=Path, help='Copy data from a previous stopped benchmark (results.json)')
    parser.add_argument('--target-port', type=int, help='Use an already running localhost deployment')
    parser.add_argument('--seed-case', help='Reuse a completed case on the target deployment')
    parser.add_argument('--resource-pids', nargs='+', type=int, help='Local processes to sample on a target deployment')
    parser.add_argument('--readers', nargs='+', type=int, default=[1, 8, 32])
    parser.add_argument('--read-seconds', type=float, default=10)
    parser.add_argument('--bursts', nargs='*', type=int, default=[1, 2, 4],
                        help='Replay burst sizes; pass without values to skip bursts')
    parser.add_argument('--mixed-readers', type=int, default=16)
    parser.add_argument('--job-timeout', type=float, default=240)
    parser.add_argument('--sustained-seconds', type=float, default=0, help='Run a continuous replay submission window')
    parser.add_argument('--submissions-per-second', type=float, default=1)
    args = parser.parse_args()
    if min(args.readers + args.bursts + [args.workers]) < 1 or min(args.mixed_readers, args.baseline_workers) < 0:
        parser.error('readers, bursts and workers must be positive; mixed readers and baseline workers can be zero')
    if min(args.read_seconds, args.job_timeout, args.submissions_per_second) <= 0 or args.sustained_seconds < 0:
        parser.error('read duration, job timeout and submission rate must be positive; sustained duration may be zero')
    if args.target_port is not None:
        if not 0 < args.target_port <= 65535 or args.reuse_fixture:
            parser.error('target port must be valid and cannot be combined with a local H2 fixture')
        data, jar_hash = None, None
        server = nullcontext((args.target_port, args.resource_pids))
    else:
        if args.seed_case or args.resource_pids:
            parser.error('seed case and resource PIDs require a target port')
        args.jar = args.jar.resolve(strict=True)
        data = Path(tempfile.mkdtemp(prefix='airline-recovery-load-'))
        with args.jar.open('rb') as jar_file:
            jar_hash = hashlib.file_digest(jar_file, 'sha256').hexdigest()
        server = isolated_server(args.jar, data, args.workers, args.baseline_workers)
    result = {'runAt': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'runtimeData': str(data) if data else None,
              'platform': platform.platform(), 'logicalCpus': os.cpu_count(),
              'physicalCpus': psutil.cpu_count(logical=False) if psutil else None,
              'memoryGiB': round(psutil.virtual_memory().total / 2**30, 2) if psutil else None,
              'jarSha256': jar_hash,
              'workers': args.workers, 'baselineWorkers': args.baseline_workers, 'pollSeconds': POLL_SECONDS,
              'target': 'local-h2' if data else 'external-localhost',
              'fixtureReport': str(args.reuse_fixture) if args.reuse_fixture else None, 'reads': [], 'bursts': []}
    write_result(args.output, result)
    print(f'Benchmark runtime: {data or f"127.0.0.1:{args.target_port}"}', flush=True)
    try:
        seed_cases = copy_fixture(args.reuse_fixture, data) if args.reuse_fixture else None
        with server as (port, pid):
            result['port'] = port
            if args.seed_case:
                seed_cases = [{'caseId': args.seed_case}]
            if seed_cases is None:
                initial = submit_case(port, CASE_PATH.rstrip('/'), {'start': DATE + 'T08:00:00', 'end': DATE + 'T11:00:00'})
                scenario = PROJECT / 'reports/2025-05-24-zggg/arbitration-replay-evidence.json'
                department_inputs = json.loads(scenario.read_text(encoding='utf-8'))['after']['inputs']
                benchmark = submit_case(port, CASE_PATH + initial['caseId'] + '/department-replay', department_inputs)
                seed_cases = ready_cases(port, [initial, benchmark], args.job_timeout)
                get_evidence(port, benchmark)
            result['seedCases'] = seed_cases
            benchmark = seed_cases[-1]
            seed = call(port, CASE_PATH + benchmark['caseId'])
            if (len(seed['candidates']) < 2
                    or any(candidate['status'] != 'completed' for candidate in seed['candidates'])):
                raise RuntimeError('The benchmark fixture did not produce all plans')
            expected = {plan['method']: call(port, plan['evidenceUrl']) for plan in seed['candidates']}
            targets = load_targets(seed)
            print(f'Seed is ready ({seed["affected"]} flights)', flush=True)
            write_result(args.output, result)

            read_load(port, pid, targets, min(args.readers), 3)
            for concurrency in args.readers:
                sample = read_load(port, pid, targets, concurrency, args.read_seconds)
                result['reads'].append(sample)
                write_result(args.output, result)
                print(f'Reads | {concurrency:2} clients | {sample["rps"]:7.2f} req/s | {sum(sample["errors"].values())} errors', flush=True)

            for count in args.bursts:
                readers = args.mixed_readers if count == max(args.bursts) else 0
                sample = job_burst(port, pid, benchmark['caseId'], expected, targets, count, readers,
                                   args.read_seconds, args.job_timeout)
                result['bursts'].append(sample)
                write_result(args.output, result)
                print(f'Jobs  | {count} cases | {sample["wallSeconds"]:.2f}s | {len(sample["submissionErrors"])} submission errors', flush=True)
            if args.sustained_seconds:
                sample = sustained_submissions(port, pid, benchmark['caseId'], expected, targets, args.mixed_readers,
                                               args.sustained_seconds, args.submissions_per_second, args.job_timeout)
                result['sustained'] = sample
                write_result(args.output, result)
                print(f'Sustained | {sample["accepted"]}/{sample["attempted"]} accepted | '
                      f'{len(sample["rejected"])} rejected | peak {sample["peakPendingSteps"]} stages', flush=True)
    except Exception as failure:
        result['error'] = repr(failure)
        write_result(args.output, result)
        raise
    return 0


if __name__ == '__main__':
    sys.exit(main())
