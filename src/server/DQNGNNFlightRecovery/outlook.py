"""As-of STGMAGNet inputs, independent of the retrospective flow dashboard."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

from .weather_risk import calculate_risk

ROOT = Path(__file__).resolve().parents[1]
INDEX = {k: v-1 for k, v in json.loads((ROOT/'data/mapping/corrected_airport_mapping.json').read_text()).items()}
WEATHER = ['风速', '能见度_m', '温度', '露点温度', '气压', '风向_E', '风向_ENE', '风向_ESE', '风向_N', '风向_NE', '风向_NNE', '风向_NNW', '风向_NW', '风向_S', '风向_SE', '风向_SSE', '风向_SSW', '风向_SW', '风向_VRB', '风向_W', '风向_WNW', '风向_WSW', '天气无变化_1', 'Descriptive.THUNDERSTORM', 'Descriptive.SHOWERS', 'Descriptive.SHALLOW', 'Descriptive.BLOWING', 'Descriptive.PATCHES', 'Descriptive.DRIFTING', 'Descriptive.PARTIAL', 'Descriptive.FREEZING', 'CB', 'TCU', 'FEW', 'SCT', 'NSC', 'BKN', 'OVC']


def known_weather(weather, at):
    times = pd.to_datetime(weather['时间'], format='mixed', errors='coerce')
    valid = (times >= at - pd.Timedelta(days=1)) & (times < at)
    if 'CSRA_INSERT_DT' in weather:
        valid &= pd.to_datetime(weather['CSRA_INSERT_DT'], format='mixed', errors='coerce') <= at
    data = weather.loc[valid].copy()
    data['时间'] = times[valid]
    return data.sort_values('时间', kind='stable')


def prepare(rows, weather, start):
    """48 historical half hours followed by 48 future slots. No realized future data."""
    at = pd.Timestamp(start).floor('30min')
    ticks = pd.date_range(at-pd.Timedelta(days=1), periods=96, freq='30min')
    flow = np.zeros((96, 112, 4), np.float32)
    for channel, col in enumerate(('计划到港时间', '计划离港时间', '实际到港时间', '实际离港时间')):
        times = pd.to_datetime(rows[col], format='mixed', errors='coerce')
        station = rows['计划起飞站四字码' if channel % 2 else '计划到达站四字码'].map(INDEX)
        upper = ticks[0]+pd.Timedelta(days=2) if channel < 2 else at
        keep = (times >= ticks[0]) & (times < upper) & station.notna()
        slots = ((times[keep]-ticks[0]).dt.total_seconds() // 1800).astype(int)
        np.add.at(flow[:, :, channel], (slots, station[keep].astype(int)), 1)

    observed = known_weather(weather, at)
    met = np.zeros((96, 112, 38), np.float32)
    met[:, :, :5] = [0, 9999, 20, 15, 1013]
    risk = np.zeros((112, 2), np.float32)
    risk[:, 1] = 1
    for row in observed.to_dict('records'):
        j = int(row['OBCC']) - 1
        if 0 <= j < 112:
            i = int((row['时间'] - ticks[0]).total_seconds() // 1800)
            met[i:, j] = [row.get(name, 0) for name in WEATHER]
            risk[j] = [calculate_risk(row)/100, 0]
    if not np.isfinite(met).all():
        raise ValueError("Invalid historical weather")
    hist = flow[:48, :, 2:]
    plan = flow[:, :, :2]
    def norm(x):
        return (x-x.mean()) / max(float(x.std()), 1e-6)
    past = met[:48, :, :5]
    met[:, :, :5] = (met[:, :, :5]-past.mean((0,1)))/np.maximum(past.std((0,1)), 1e-6)
    te = np.column_stack([ticks.weekday, ticks.hour]).astype(np.int32)
    return dict(X=norm(hist), planned=norm(plan), Weather=met, TE=te, risk=risk,
                cutoff=np.int64(at.value), actual=hist, schedule=plan[48:], slot=np.int32(at.hour*2 + at.minute//30))


def limits(data, airport, reopen):
    """Simulation budget for recovery departures, net of other departures."""
    j = INDEX[airport]
    observed = data['actual'][:, j, 1]
    # Conservative proxy only. A sparse history falls back to planned peak.
    peak = np.quantile(observed, .95) if np.count_nonzero(observed) >= 12 else np.quantile(data['schedule'][:, j, 1], .95)
    risk = float(data['risk'][j, 0])
    gross = max(1, int(np.ceil(peak * (1 - .5*risk))))
    end = pd.Timestamp(reopen)
    if 'cutoff' in data:
        offset = int((end - pd.Timestamp(int(data['cutoff']))) // pd.Timedelta(minutes=30))
        if offset < 0:
            raise ValueError('Reopening precedes forecast')
    else:
        offset = (end.hour * 2 + end.minute//30 - int(data['slot'])) % 48
    slots = []
    for i in range(offset, 48):
        left = end.floor('30min') + pd.Timedelta(minutes=30*(i-offset))
        right = left + pd.Timedelta(minutes=30)
        # For a partial reopening slot reserve only the remaining share.
        share = (right-max(left,end)).total_seconds()/1800
        free = max(0, int(np.floor((gross-data['schedule'][i,j,1])*share)))
        slots.append({'from': max(left,end).isoformat(), 'until': right.isoformat(), 'maxDepartures': free})
    return slots


def infer(inputs, destination):
    python = os.environ.get('AIRLINE_FORECAST_PYTHON') or sys.executable
    subprocess.run([python, str(ROOT/'STGMAGNet/dispatch_predict.py'), str(destination),
                    *map(str,inputs)], check=True, stdout=sys.stderr, timeout=480)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

