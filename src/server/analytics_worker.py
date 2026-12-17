"""Batch analytics commands and a serial, reusable recovery worker."""

import argparse
import json
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import traceback
from zipfile import ZipFile
from contextlib import redirect_stdout, redirect_stderr
from time import perf_counter

from recovery_identity import recovery_cohort, with_recovery_ids


SERVER = Path(__file__).resolve().parent
STGMAGNET = SERVER / "STGMAGNet"
MAPPING = SERVER / "data" / "mapping" / "corrected_airport_mapping.json"
FLIGHT_COLUMNS = (
    "计划起飞站四字码", "计划到达站四字码",
    "计划离港时间", "计划到港时间", "实际离港时间", "实际到港时间",
)
WEATHER_COLUMNS = ("CSRA_INSERT_DT", "OBCC", "O_DATE", "O_TIME", "RPT_CONTENT")


class InvalidUpload(ValueError):
    pass


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")


def read_uploads(folder, columns, timestamp):
    import pandas as pd

    frames = []
    dates = set()
    dtype = {'唯一序列号': 'string', '航班号': 'string'} if columns == FLIGHT_COLUMNS else None
    for path in sorted(folder.iterdir()):
        try:
            if path.suffix.lower() == ".csv":
                try:
                    frame = pd.read_csv(path, low_memory=False, encoding="utf-8-sig", dtype=dtype)
                except UnicodeDecodeError:
                    frame = pd.read_csv(path, low_memory=False, encoding="gb18030", dtype=dtype)
            else:
                frame = pd.read_excel(path, dtype=dtype)
        except (ValueError, UnicodeError, OSError) as exc:
            raise InvalidUpload(f"无法读取文件 {path.name}") from exc
        missing = set(columns).difference(frame.columns)
        if missing:
            raise InvalidUpload(f"{path.name} 缺少字段：{', '.join(sorted(missing))}")
        times = pd.to_datetime(frame[timestamp], format="mixed", errors="coerce")
        if not times.notna().any():
            raise InvalidUpload(f"{path.name} 没有有效的时间记录")
        frames.append(frame.loc[times.notna()].copy())
        dates.update(times.dropna().dt.date)
    return (pd.concat(frames, ignore_index=True) if frames else None), dates


def prepare(batch):
    import pandas as pd

    output = batch / "output"
    flight, flight_dates = read_uploads(batch / "flight", FLIGHT_COLUMNS, "计划离港时间")
    weather, weather_dates = read_uploads(batch / "weather", WEATHER_COLUMNS, "CSRA_INSERT_DT")
    shared = sorted(flight_dates & weather_dates)

    def span(dates):
        # Weather reports use UTC while the visualization uses China time.
        # Keep both model tensors on the same 08:00 to next-day 07:30 grid.
        first = pd.Timestamp(min(dates))
        last = pd.Timestamp(max(dates)) + pd.Timedelta(days=1, hours=7, minutes=30)
        return first, last

    if flight is not None:
        from flight import filter_flight

        for column in FLIGHT_COLUMNS[2:]:
            flight[column] = pd.to_datetime(flight[column], format="mixed", errors="coerce")
        flight = with_recovery_ids(flight.drop(columns=['recovery_id'], errors='ignore').drop_duplicates())
        first, last = span(shared or flight_dates)
        if 'ZGGG' not in set(flight['计划起飞站四字码']):
            print("该批次不含广州机场（ZGGG）离港记录")
        filter_flight(flight, MAPPING, start_date=first + pd.Timedelta(hours=8), end_date=last, output_dir=output)
        flight.to_csv(output / "flight_full.csv", index=False, encoding="utf-8-sig")
    if weather is not None:
        from weather import watherdata_filter

        first, last = span(shared or weather_dates)
        if not weather["OBCC"].isin(json.loads(MAPPING.read_text(encoding="utf-8"))).any():
            raise InvalidUpload("天气文件中没有支持的机场")
        watherdata_filter(batch / "weather", first, last, mappingdir=MAPPING,
                         outputdir=output, weather_data=weather)
        write_json(output / "time_span.json", {"start_date_str": str(first), "end_date_str": str(last)})
    write_json(output / "date_list.json", {"date_list": [date.isoformat() for date in shared]})


def run_script(script, prepared, result, *arguments, python=sys.executable):
    environment = dict(os.environ, AIRLINE_PREPARED_DIR=str(prepared), AIRLINE_RESULT_DIR=str(result))
    subprocess.run([python, str(script), *arguments], cwd=script.parent, env=environment, check=True)


class ForecastProcess:
    """A private, serial child per general worker. Java enforces the request deadline."""
    def __init__(self):
        self.process = None

    def request(self, operation, *paths):
        if self.process is None or self.process.poll() is not None:
            self.close()
            python = os.environ.get('AIRLINE_FORECAST_PYTHON') or sys.executable
            self.process = subprocess.Popen(
                [python, '-u', str(STGMAGNET/'dispatch_predict.py'), '--serve'],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf8',
                env=dict(os.environ, PYTHONUTF8='1'))
        child = self.process
        print(json.dumps([operation, *map(str,paths)]), file=child.stdin, flush=True)
        if operation == 'warmup':
            # Load PyTorch in the parent while the child restores the TF graph.
            # Checkpoints still come from each case's versioned snapshot.
            from DQNGNNFlightRecovery import fair_control
        line = child.stdout.readline()
        if not line:
            raise RuntimeError('STGMAGNet exited before completing ' + operation)
        status = json.loads(line)
        if status['command'] != operation or status['pid'] != child.pid:
            raise RuntimeError('Unexpected STGMAGNet response')
        return status

    def close(self):
        if self.process is None:
            return
        child, self.process = self.process, None
        try:
            child.stdin.close()
        except BrokenPipeError:
            pass
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        child.stdout.close()


def forecast(prepared, result, predictor=None):
    import numpy as np
    import pandas as pd

    times = pd.DatetimeIndex(np.load(prepared / "time_steps.npy"))
    flight = np.load(prepared / "flight_matrix.npy", mmap_mode="r")
    weather = np.load(prepared / "weather_data.npy", mmap_mode="r")
    if len(times) < 96:
        raise ValueError("流量预测需要至少 48 小时的航班和天气数据")
    if weather.shape[:2] != flight.shape[:2] or weather.shape[0] != len(times):
        raise ValueError("航班和天气时间步或机场覆盖不匹配，流量预测需要覆盖模型的 112 个机场")
    if not np.isfinite(weather).all():
        raise ValueError("天气特征存在无效值")
    if predictor is None:
        # Standalone CLI keeps the original one-shot execution path.
        model_data = STGMAGNET / "data"
        run_script(STGMAGNET / "test.py", prepared, result,
                   "--SE_file", str(model_data / "SE2_converted.txt"),
                   "--dist_file", str(model_data / "dist2_normalized.npy"),
                   "--model_file", str(model_data / "result8" / "attention-score"),
                   "--log_file", str(result / "tensorflow.log"),
                   python=os.environ.get("AIRLINE_FORECAST_PYTHON") or sys.executable)
    else:
        write_json(result/'forecast-timing.json', predictor.request('dashboard', prepared, result))

    output = result / "STGMAGNet"
    prediction = np.load(output / "Pred.npy", mmap_mode="r")
    mapping = json.loads(MAPPING.read_text(encoding="utf-8"))
    airport = mapping["ZGGG"] - 1
    steps = times[48:]
    horizon = prediction.shape[1]
    totals = np.zeros(len(steps))
    counts = np.zeros(len(steps))
    for offset in range(horizon):
        window = slice(offset, offset + len(prediction))
        totals[window] += prediction[:, offset, airport, 1]
        counts[window] += 1
    hourly = pd.DataFrame({"actual": flight[48:, airport, 3], "predicted": totals / counts,
                           "planned": flight[48:, airport, 1]},
                          index=steps)
    hourly = hourly.groupby(hourly.index.floor("h")).sum(min_count=2)
    dates = json.loads((prepared / "date_list.json").read_text(encoding="utf-8"))["date_list"]
    records = []
    from STGMAGNet.backlog import detect_backlog_hours
    days = {}
    for day_index, date in enumerate(dates[1:], 1):
        actual, predicted, deviation, planned = {}, {}, {}, {}
        for hour in range(8, 24):
            stamp = pd.Timestamp(date).replace(hour=hour)
            if stamp not in hourly.index:
                continue
            observed, estimate, demand = hourly.loc[stamp]
            if not np.isfinite(estimate) or not np.isfinite(observed):
                continue
            key = f"Day{day_index}_Hour{hour:02d}"
            actual[key], predicted[key] = int(observed), float(estimate)
            planned[f'Hour{hour:02d}'] = int(demand)
            deviation[key] = abs(estimate - observed) / observed if observed else None
        records.extend((actual, predicted, deviation))
        if planned:
            releases = {key.split('_')[1]: value for key, value in predicted.items()}
            start, end, volume = detect_backlog_hours(planned, releases)
            days[date] = dict(planned_departures=planned, predicted_backlog_start_hour=start,
                              predicted_backlog_end_hour=end, predicted_backlog_volume=volume)
    if not any(records):
        raise ValueError("没有可以发布的预测时间段")
    write_json(output / "all.json", records)
    # Preserve the first forecast's top-level fields for existing consumers.
    first = next(iter(days))
    write_json(output / "backlog.json", {**days[first], 'date': first, 'days': days})


def snapshot(source, prepared, date, airport='ZGGG', start=None, end=None):
    import pandas as pd

    string_columns = {'recovery_id': 'string', '唯一序列号': 'string', '航班号': 'string'}
    if source.suffix == '.xlsx':
        flights = pd.read_excel(source, dtype=string_columns)
    else:
        flights = pd.read_csv(source, dtype=string_columns, low_memory=False)
    flights = with_recovery_ids(flights)
    flights['计划离港时间'] = pd.to_datetime(flights['计划离港时间'], format='mixed', errors='coerce')
    flights['计划到港时间'] = pd.to_datetime(flights['计划到港时间'], format='mixed', errors='coerce')
    outlook = {}
    if start is not None:
        import numpy as np
        from DQNGNNFlightRecovery.outlook import prepare, limits, digest

        data = prepare(flights, pd.read_csv(prepared / 'weather.csv', low_memory=False), start)
        path = prepared / 'outlook.npz'
        np.savez_compressed(path, **data)
        outlook = dict(dynamicCapacity=limits(data, airport, end), outlookSha256=digest(path))
    flights = flights.loc[flights['计划离港时间'].dt.date == pd.Timestamp(date).date()].copy()
    flights.to_csv(prepared / 'flight_full.csv', index=False, encoding='utf-8-sig')
    departures = flights.loc[flights['计划起飞站四字码'] == airport].copy()
    if start is not None:
        departures['cohort'] = recovery_cohort(departures, start, end)
        from DQNGNNFlightRecovery.rotations import rotations
        affected = departures.loc[departures['cohort'] != 'excluded', 'recovery_id']
        outlook['rotations'] = rotations(flights, affected, start)
    records = []
    for row in departures.to_dict('records'):
        records.append({
            'id': row['recovery_id'],
            'number': str(row['航班号']) if pd.notna(row.get('航班号')) else None,
            'destination': str(row['计划到达站四字码']) if pd.notna(row.get('计划到达站四字码')) else None,
            'planned': row['计划离港时间'].isoformat(),
            'cohort': row.get('cohort'),
        })
    mapping = json.loads(MAPPING.read_text(encoding='utf-8'))
    weather = pd.read_csv(prepared / 'weather.csv', usecols=['时间', 'OBCC', 'CSRA_INSERT_DT'])
    reports = weather.loc[(weather['OBCC'] == mapping[airport]) & weather['时间'].str.startswith(date)]
    write_json(prepared / 'departures.json', {'flights': records, 'weatherSlots': len(reports),
               'weatherReports': reports['CSRA_INSERT_DT'].nunique(), **outlook})


class RecoveryCache:
    """Process-local, single-entry caches. Only immutable replay artifacts are retained."""
    def __init__(self):
        self.predictor = None
        self.models = {}
        self.daily = None
        self.forecast = None
        self.graph_key = None
        self.artifacts = {}

    def restore(self, pipeline, date):
        inputs = (pipeline.FLIGHTS_DATA_CSV, pipeline.AIRPORT_DB_CSV, pipeline.WEATHER_DATA_CSV)
        key = (date, *(hashlib.sha256(path.read_bytes()).digest() for path in inputs))
        if key != self.graph_key:
            pipeline._preprocess_and_build_graph(date, pipeline.PROC / 'graph.pkl')
            self.artifacts = {name: (pipeline.PROC / name).read_bytes() for name in (
                'graph.pkl', 'filtered_flights.csv', 'airports.csv', 'routes.csv',
                'traffic_timeseries.csv', 'risk_timeseries.csv')}
            self.graph_key = key
            return False
        pipeline.PROC.mkdir(parents=True, exist_ok=True)
        for name, data in self.artifacts.items():
            (pipeline.PROC / name).write_bytes(data)
        return True


def candidate_recovery(prepared, result, start, end, replay, airport, cache, model):
    import pandas as pd
    started = perf_counter()
    import numpy as np
    from DQNGNNFlightRecovery.candidate_policy import CandidateQ, DailyGraph, Dispatch, VERSION, FORECAST_VERSION, ROTATION_VERSION, FAIR_VERSION
    from DQNGNNFlightRecovery.forecast_control import ForecastDispatch
    from DQNGNNFlightRecovery.outlook import digest as file_hash, infer, prepare
    from DQNGNNFlightRecovery.weather_risk import calculate_risk, obcc_name_to_id_map

    digest = file_hash(model)
    hit = digest in cache.models
    loading = perf_counter()
    if not hit:
        cache.models.clear()
        cache.models[digest] = CandidateQ.load(model)
    net = cache.models[digest]
    timings = dict(policy=net.version, model_hit=hit, model_ms=round((perf_counter()-loading)*1000,2), imports_ms=round((perf_counter() - started)*1000, 2))
    before = perf_counter()
    date = pd.Timestamp(start).normalize()
    source = prepared / 'flight_full.csv'
    if not source.exists() and not replay:
        source = SERVER / 'DQNGNNFlightRecovery' / 'Data' / 'raw' / '航班运行数据.xlsx'
    weather = prepared / 'weather.csv'
    key = (net.version, date, *(hashlib.sha256(p.read_bytes()).digest() for p in (source, weather)))
    timings['graph_hit'] = key == cache.graph_key
    if not timings['graph_hit']:
        reader = pd.read_csv if source.suffix == '.csv' else pd.read_excel
        df = with_recovery_ids(reader(source, dtype={'recovery_id': 'string', '唯一序列号': 'string'}))
        df['计划离港时间'] = pd.to_datetime(df['计划离港时间'], format='mixed', errors='coerce')
        df = df[df['计划离港时间'].dt.normalize() == date].copy()
        weather_rows = pd.read_csv(weather, low_memory=False) if net.version == VERSION else pd.DataFrame({'时间': [], 'OBCC': []})
        graph = DailyGraph(df, weather_rows, date, obcc_name_to_id_map, calculate_risk)
        cache.graph_key, cache.daily, cache.artifacts = key, (df, graph), {}
    flights, graph = cache.daily
    timings.update(graph_ms=round((perf_counter()-before)*1000, 2), nodes=len(graph.index),
                   directed_edges=sum(map(len, graph.neighbors)))
    departures = flights[flights['计划起飞站四字码'] == airport].copy()
    if replay:
        snapshot_data = json.loads((prepared / 'departures.json').read_text(encoding='utf8'))
        records = snapshot_data['flights']
        ids = {row['id'] for row in records if row['cohort'] in ('pending', 'closure')}
    else:
        ids = set(departures.loc[recovery_cohort(departures, start, end) != 'excluded', 'recovery_id'])
    config = result / 'dispatch.json'
    rules = json.loads(config.read_text(encoding='utf8')) if config.exists() else {}
    spacing = rules.get('spacing', 1)
    if net.version in (FORECAST_VERSION, ROTATION_VERSION, FAIR_VERSION):
        before = perf_counter()
        result.mkdir(parents=True, exist_ok=True)
        if replay:
            path = prepared / 'outlook.npz'
            if file_hash(path) != snapshot_data['outlookSha256']:
                raise ValueError("Forecast input digest mismatch")
        else:
            path = result / 'outlook.npz'
            reader = pd.read_csv if source.suffix == '.csv' else pd.read_excel
            data = prepare(reader(source), pd.read_csv(weather, low_memory=False), start)
            np.savez_compressed(path, **data)
        with np.load(path, allow_pickle=False) as z:
            data = dict(z)
        forecast_key = file_hash(path)
        timings['forecast_hit'] = cache.forecast is not None and cache.forecast[0] == forecast_key
        if timings['forecast_hit']:
            prediction = cache.forecast[1]
            np.save(result / 'outlook.npy', prediction)
        else:
            if cache.predictor is None:
                infer([path], result)
            else:
                timings['predictor'] = cache.predictor.request('dispatch', path, result)
            prediction = np.load(result / 'outlook.npy', allow_pickle=False)
            cache.forecast = forecast_key, prediction
        timings['forecast_ms'] = round((perf_counter()-before)*1000, 2)
        if net.version in (ROTATION_VERSION, FAIR_VERSION):
            from DQNGNNFlightRecovery.fair_control import FairDispatch
            from DQNGNNFlightRecovery.rotation_control import RotationDispatch
            from DQNGNNFlightRecovery.rotations import rotations
            profiles = rotations(flights, ids, start)
            if replay and profiles != snapshot_data['rotations']:
                raise ValueError('Rotation rules do not match the frozen case')
            dispatch = FairDispatch if net.version == FAIR_VERSION else RotationDispatch
            env = dispatch(graph, airport, ids, end, spacing, data, prediction, profiles, rules.get('departments'))
            write_json(result / 'DQN' / 'rotations.json', profiles)
        else:
            env = ForecastDispatch(graph, airport, ids, end, spacing, data, prediction, rules.get('departments'))
        if replay and env.budgets != snapshot_data['dynamicCapacity']:
            raise ValueError("Forecast capacity does not match the frozen case")
        write_json(result / 'DQN' / 'capacity.json', env.budgets)
    else:
        env = Dispatch(graph, airport, ids, end, spacing, rules.get('departments'))
    before = perf_counter()
    state = env.observe()
    trace = []
    predict = 0
    while state[1].any():
        tick = perf_counter()
        action = net.choose(state)
        predict += perf_counter() - tick
        trace.append(dict(time=str(env.now), candidates=[f.id for f in env.choices],
                          mask=state[1].tolist(), action=action))
        state, _ = env.step(action)
    if net.version == FAIR_VERSION:
        timings['max_bypasses'] = max(env.bypassed.values(), default=0)
    timings.update(episode_ms=round((perf_counter()-before)*1000, 2), predict_ms=round(predict*1000, 2),
                   requested=len(ids), graph_eligible=len(ids)-len(env.outside), outside_graph=env.outside,
                   decisions=len(trace), scheduled=len(env.schedule), unresolved=sorted(env.pending))
    output = result / 'DQN'
    write_json(output / 'schedule.json', env.schedule)
    write_json(output / 'decisions.json', trace)
    pd.DataFrame(env.schedule, columns=['flight_id', 'original_time', 'new_time', 'action']).to_csv(
        output / 'schedule.csv', index=False)
    timings['total_ms'] = round((perf_counter()-started)*1000, 2)
    write_json(output / 'timings.json', timings)
    if not replay:
        (result / 'processed').mkdir(exist_ok=True)
        save_backlog(prepared, result, date.date().isoformat(), departures, ids)


def recover(prepared, result, start, end, replay=False, airport='ZGGG', cache=None):
    model = prepared / 'model.zip' if replay else SERVER / 'DQNGNNFlightRecovery/results/models/fair_dqn_v4.zip'
    with ZipFile(model) as archive:
        if 'candidate-policy.json' in archive.namelist():
            return candidate_recovery(prepared, result, start, end, replay, airport,
                                      cache or RecoveryCache(), model)
    if not replay:
        raise ValueError("Expected a candidate DQN checkpoint")
    legacy_replay(prepared, result, start, end, airport, cache, model)


def legacy_replay(prepared, result, start, end, airport, cache, model):
    import pandas as pd
    started = perf_counter()
    from DQNGNNFlightRecovery import flight_pipeline as pipeline

    timings = {'imports_ms': round((perf_counter() - started) * 1000, 2)}

    date = pd.Timestamp(start).date().isoformat()
    # A worker handles one command at a time. Rebind every per-request path.
    pipeline.PROC = result / "processed"
    pipeline.ROUTES_OUTPUT_FILE = pipeline.PROC / "routes.csv"
    pipeline.FILTERED_FLIGHTS_CSV = pipeline.PROC / "filtered_flights.csv"
    pipeline.WEATHER_DATA_CSV = prepared / "weather.csv"
    pipeline.FLIGHTS_DATA_CSV = prepared / 'flight_full.csv'
    pipeline.AIRPORT_DB_CSV = prepared / 'airports.csv'
    graph = pipeline.PROC / "graph.pkl"
    before = perf_counter()
    if cache is not None:
        timings['graph_hit'] = cache.restore(pipeline, date)
    else:
        pipeline._preprocess_and_build_graph(date, graph)
    timings['graph_ms'] = round((perf_counter() - before) * 1000, 2)
    scenario = {"closed_airport": airport, "start_time": start, "end_time": end}
    records = json.loads((prepared / 'departures.json').read_text(encoding='utf-8'))['flights']
    if any(row.get('cohort') is not None for row in records):
        ids = {row['id'] for row in records if row['cohort'] in ('pending', 'closure')}
        scenario['recovery_ids'] = ids
    else:
        ids = {row['id'] for row in records
               if pd.Timestamp(start) <= pd.Timestamp(row['planned']) < pd.Timestamp(end)}

    candidates = pd.read_csv(pipeline.FILTERED_FLIGHTS_CSV, dtype={'recovery_id': 'string'})
    covered = set(candidates.loc[candidates['计划起飞站四字码'] == airport, 'recovery_id']) & ids
    timings.update(requested=len(ids), graph_eligible=len(covered), outside_graph=sorted(ids - covered))
    os.environ["AIRLINE_RESULT_DIR"] = str(result)
    if not covered or pd.Timestamp(end) > pd.Timestamp(date) + pd.Timedelta(hours=23, minutes=30):
        # The graph has no next-day time slots. Never propose departure before reopening.
        write_json(result / 'DQN' / 'schedule.json', [])
        (result / 'DQN' / 'schedule.csv').write_text('flight_id,original_time,new_time,action\n', encoding='utf-8')
    elif not pipeline.run_scheduling_inference(
            scenario, str(model), str(graph), str(pipeline.FILTERED_FLIGHTS_CSV),
            model_cache=cache.models if cache else None, timings=timings):
        raise RuntimeError("航班恢复模型未生成调度计划")
    timings['total_ms'] = round((perf_counter() - started) * 1000, 2)
    write_json(result / 'DQN' / 'timings.json', timings)


def save_backlog(prepared, result, date, departures, ids):
    flight_csv = result / 'processed' / 'backlog_input.csv'
    departures = departures.copy()
    departures['in_recovery'] = departures['recovery_id'].isin(ids)
    departures.to_csv(flight_csv, index=False, encoding='utf-8-sig')
    run_script(STGMAGNET / "backlog_analysis.py", prepared, result, date, str(flight_csv))
    plot_evaluation(result, date)


def plot_evaluation(result, date):
    import pandas as pd
    import matplotlib.pyplot as plt

    data = pd.read_csv(result / "backlog" / f"{date}_merged_df.csv", index_col=0, parse_dates=True)
    if data.empty:
        raise ValueError(f"{date} 没有广州机场离港数据可供评估")
    output = result / "evaluation"
    output.mkdir(exist_ok=True)
    fig, (flow, backlog) = plt.subplots(2, 1, figsize=(11, 6), sharex=True, layout="constrained")
    fig.suptitle(f"ZGGG departure recovery · {date}")
    for name, label in (("plan_dep", "Planned"), ("real_dep", "Observed"), ("AI_dep", "Rescheduled")):
        flow.plot(data.index, data[name], label=label)
    for name, label in (("real_dep_delay", "Observed"), ("AI_dep_delay", "Rescheduled")):
        backlog.plot(data.index, data[name], label=label)
    flow.set_ylabel("Departures / 30 min")
    backlog.set_ylabel("Backlog (flights)")
    for ax in (flow, backlog):
        ax.legend()
        ax.grid(alpha=0.25)
    fig.savefig(output / f"{date}.png", dpi=130)
    plt.close(fig)


def serve_recovery():
    """One JSON command per line. A failed command terminates the worker."""
    cache = RecoveryCache()
    cache.predictor = ForecastProcess()
    try:
        for line in sys.stdin:
            operation, *args = json.loads(line)
            if operation == 'warmup':
                cache.predictor.request('warmup')
            elif operation in ('replay', 'recover', 'forecast'):
                prepared, output, *params = args
                result = Path(output)
                with (result / f'{operation}.log').open('w', encoding='utf-8') as log:
                    with redirect_stdout(log), redirect_stderr(log):
                        try:
                            if operation == 'forecast':
                                forecast(Path(prepared), result, cache.predictor)
                            else:
                                start, end, *airport = params
                                recover(Path(prepared), result, start, end, operation == 'replay',
                                        airport[0] if airport else 'ZGGG', cache)
                        except Exception:
                            traceback.print_exc()
                            return 1
            else:
                raise ValueError('Unsupported worker command')
            print("RECOVERY_DONE", flush=True)
    finally:
        cache.predictor.close()
    return 0


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="operation", required=True)
    commands.add_parser("serve-recovery")
    commands.add_parser("prepare").add_argument("batch", type=Path)
    snapshot_command = commands.add_parser('snapshot')
    snapshot_command.add_argument('source', type=Path)
    snapshot_command.add_argument('prepared', type=Path)
    snapshot_command.add_argument('date')
    snapshot_command.add_argument('airport', nargs='?', default='ZGGG')
    snapshot_command.add_argument('start', nargs='?')
    snapshot_command.add_argument('end', nargs='?')
    for operation in ("forecast", "recover", "replay"):
        command = commands.add_parser(operation)
        command.add_argument("prepared", type=Path)
        command.add_argument("result", type=Path)
        if operation != "forecast":
            command.add_argument("start")
            command.add_argument("end")
        if operation == "replay":
            command.add_argument("airport", nargs='?', default='ZGGG')
    args = parser.parse_args()
    try:
        if args.operation == "serve-recovery":
            return serve_recovery()
        if args.operation == "prepare":
            prepare(args.batch)
        elif args.operation == 'snapshot':
            snapshot(args.source, args.prepared, args.date, args.airport, args.start, args.end)
        elif args.operation == "forecast":
            forecast(args.prepared, args.result)
        else:
            recover(args.prepared, args.result, args.start, args.end, replay=args.operation == 'replay',
                    airport=getattr(args, 'airport', 'ZGGG'))
    except InvalidUpload as error:
        print(error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
