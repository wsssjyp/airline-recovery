"""Variable-size daily airport graph and masked, flight-conditioned DQN."""
from dataclasses import dataclass
from datetime import timedelta
import json
from zipfile import ZipFile, ZIP_DEFLATED

import numpy as np
import pandas as pd
import torch
from torch import nn

K = 10
VERSION = 'candidate-dqn-v1'
FORECAST_VERSION = 'forecast-dqn-v2'
ROTATION_VERSION = 'rotation-dqn-v3'
FAIR_VERSION = 'fair-dqn-v4'
MEMBER = 'candidate-policy.json'
# Features per endpoint: departures, arrivals, risk, missing weather, and neighbor means.
ENDPOINT = 8
FEATURES = ENDPOINT * 2 + 8


@dataclass(frozen=True)
class Flight:
    id: str
    planned: pd.Timestamp
    dest: int
    duration: int
    arrival: int


class DailyGraph:
    """An airport is identified by its ICAO code, never by a training-set index."""
    def __init__(self, flights, weather, day, mapping, risk_fn):
        self.day = pd.Timestamp(day).normalize()
        df = flights.copy()
        for col in ('计划离港时间', '计划到港时间'):
            df[col] = pd.to_datetime(df[col], format='mixed', errors='coerce')
        df = df[df['计划离港时间'].dt.normalize() == self.day]
        origin, dest = '计划起飞站四字码', '计划到达站四字码'
        for col in (origin, dest):
            df[col] = df[col].astype('string').str.strip().str.upper()
            df = df[df[col].str.fullmatch('[A-Z]{4}', na=False)]
        codes = sorted(set(df[origin]) | set(df[dest]))
        self.index = {c: i for i, c in enumerate(codes)}
        n = len(codes)
        # Retain the next day for long-haul arrivals and late reopening.
        self.traffic = np.zeros((96, n, 2), dtype=np.float32)
        self.routes = {}
        neighbors = [set() for _ in codes]
        fields = ['recovery_id', origin, dest, '计划离港时间', '计划到港时间']
        for fid, src, dst, dep, arr in df[fields].itertuples(index=False, name=None):
            u, v = self.index[src], self.index[dst]
            neighbors[u].add(v)
            neighbors[v].add(u)
            self.traffic[self.slot(dep), u, 0] += 1
            arrival = self.slot(arr) if pd.notna(arr) else -1
            if 0 <= arrival < 96:
                self.traffic[arrival, v, 1] += 1
            duration = int((arr - dep).total_seconds() // 60) if pd.notna(arr) and arr > dep else 0
            self.routes.setdefault(src, {})[str(fid)] = Flight(str(fid), dep, v, duration, arrival)
        self.neighbors = [np.array(sorted(row), dtype=int) for row in neighbors]
        self.risk = np.zeros((96, n, 2), dtype=np.float32)
        self.risk[:, :, 1] = 1
        stations = {value: code for code, value in mapping.items() if code in self.index}
        times = pd.to_datetime(weather['时间'], format='mixed', errors='coerce')
        w = weather[(times >= self.day - pd.Timedelta(hours=1)) &
                    (times < self.day + pd.Timedelta(days=2))].copy()
        w['slot'] = ((times.loc[w.index] - self.day).dt.total_seconds() / 1800).apply(np.ceil)
        for row in w.sort_values('时间', kind='stable').to_dict('records'):
            code = stations.get(row['OBCC'])
            if code is not None:
                slot = int(row['slot'])
                # Do not extrapolate weather to an unobserved day.
                self.risk[max(0, slot):max(0, slot + 2), self.index[code]] = (risk_fn(row) / 100, 0)

    def slot(self, when):
        return int((when - self.day).total_seconds() // 1800)


class Dispatch:
    """Action zero waits. Actions 1..10 refer to the currently visible flight IDs."""
    def __init__(self, graph, airport, ids, reopen, spacing=1, departments=None):
        self.graph = graph
        self.origin = graph.index.get(airport)
        routes = graph.routes.get(airport, {})
        self.outside = sorted(set(ids) - routes.keys())
        self.pending = {key: routes[key] for key in sorted(set(ids) & routes.keys())}
        self.now = pd.Timestamp(reopen)
        self.until = graph.day + pd.Timedelta(days=2)
        self.delta = timedelta(minutes=spacing)
        if not 1 <= spacing <= 60:
            raise ValueError('Departure spacing must be 1..60 minutes')
        self.board = graph.traffic.copy()
        self.windows = {}
        self.quota = []
        self.schedule = []
        self.bypassed = {key: 0 for key in self.pending}
        departments = departments or {}
        for kind in ('crew', 'ground'):
            for row in (departments.get(kind) or {}).get('windows', []):
                fid = row['flightId']
                begin, end = self.windows.get(fid, (self.now, self.until))
                self.windows[fid] = (max(begin, pd.Timestamp(row['from'])),
                                     min(end, pd.Timestamp(row['until'])))
        for row in (departments.get('capacity') or {}).get('windows', []):
            self.quota.append([pd.Timestamp(row['from']), pd.Timestamp(row['until']), int(row['maxDepartures'])])
        self.quota.sort()
        for f in self.pending.values():
            self.board[graph.slot(f.planned), self.origin, 0] -= 1
            if 0 <= f.arrival < 96:
                self.board[f.arrival, f.dest, 1] -= 1

    def _next_open(self, flight):
        begin, end = self.windows.get(flight.id, (self.now, self.until))
        t = max(begin, self.now)
        for left, right, count in self.quota:
            if count == 0 and left <= t < right:
                t = right
        return t if t < end else None

    def _endpoint(self, node, slot):
        if slot >= 96:
            return np.array([0, 0, 0, 1] * 2, dtype=np.float32)
        if slot not in self._states:
            x = np.concatenate((self.board[slot] / 30, self.graph.risk[slot]), axis=1)
            self._states[slot] = x
        x = self._states[slot]
        return np.concatenate((x[node], x[self.graph.neighbors[node]].mean(axis=0)))

    def observe(self):
        """Scan the whole queue before truncating so a blocked prefix cannot starve others."""
        x = np.zeros((K + 1, FEATURES), dtype=np.float32)
        mask = np.zeros(K + 1, dtype=bool)
        self._states = {}
        available, later = [], []
        for f in self.pending.values():
            t = self._next_open(f)
            if t == self.now:
                available.append(f)
            elif t is not None:
                later.append(t)
        def order(f):
            return self.windows.get(f.id, (None, self.until))[1], f.planned, f.id
        self.choices = sorted(available, key=order)[:K]
        self.next_time = min(later, default=self.until)
        if self.choices:
            self.next_time = min(self.next_time, self.now + self.delta)
            deadline = order(self.choices[0])[0]
            # Do not wait away the last feasible departure for an expiring window.
            mask[0] = self.next_time < deadline and self.next_time + (len(available)-1)*self.delta < self.until
            mask[1:len(self.choices)+1] = True
            if self.now + self.delta >= deadline:
                mask[2:] = False
            else:
                # Bound overtaking among flights with the same deadline. Hard
                # windows take precedence over the oldest-first tie breaker.
                for i, f in enumerate(self.choices, 1):
                    if self.bypassed[f.id] >= K - 1:
                        mask[0] = False
                        mask[i+1:] = False
                        break
        elif later:
            mask[0] = True
        self.mask = mask
        if not mask.any():
            return x, mask
        slot = self.graph.slot(self.now)
        src = self._endpoint(self.origin, slot)
        for i, f in enumerate([None] + self.choices):
            x[i, :ENDPOINT] = src
            x[i, -8:] = [float(i == 0), len(self.pending)/100, slot/48,
                         self.delta.total_seconds()/3600, 0, 0, 0, 0]
            if f:
                eta = self.now + timedelta(minutes=f.duration)
                x[i, ENDPOINT:2*ENDPOINT] = self._endpoint(f.dest, self.graph.slot(eta))
                x[i, -4:] = [(self.now-f.planned).total_seconds()/43200,
                              f.duration/720, float(f.duration == 0),
                              min(1, (order(f)[0]-self.now).total_seconds()/3600)]
        return x, mask

    def step(self, action):
        if not 0 <= action <= K or not self.mask[action]:
            raise ValueError('Masked or out-of-range action')
        if action == 0:
            self.now = self.next_time
            reward = -2.0
        else:
            f = self.choices[action-1]
            for earlier in self.choices[:action-1]:
                self.bypassed[earlier.id] += 1
            del self.pending[f.id]
            for window in self.quota:
                if window[0] <= self.now < window[1]:
                    window[2] -= 1
            slot = self.graph.slot(self.now)
            arrival = self.graph.slot(self.now + timedelta(minutes=f.duration))
            self.board[slot, self.origin, 0] += 1
            load = risk = 0.0
            if arrival < 96 and f.duration:
                self.board[arrival, f.dest, 1] += 1
                load = self.board[arrival, f.dest, 1]/30
                risk = self.graph.risk[arrival, f.dest, 0]
            # Cost of delaying the remaining queue, with a higher holding cost for older flights.
            holding = sum(min((self.now - other.planned).total_seconds()/3600, 12)
                          for other in self.pending.values()) * self.delta.total_seconds()/36000
            reward = 2 - holding - load - max(risk, self.graph.risk[slot,self.origin,0])
            self.schedule.append(dict(flight_id=f.id, original_time=str(f.planned),
                                      new_time=str(self.now), action=action))
            self.now += self.delta
        state = self.observe()
        if not state[1].any():
            reward -= min(20, len(self.pending)*2)
        return state, float(reward)


class CandidateQ(nn.Module):
    """One shared mean-aggregation GraphSAGE layer and a shared per-action Q head."""
    def __init__(self, version=VERSION):
        super().__init__()
        self.version = version
        self.context = {VERSION: 8, FORECAST_VERSION: 14, ROTATION_VERSION: 18, FAIR_VERSION: 22}[version]
        self.encoder = nn.Sequential(nn.Linear(ENDPOINT, 16), nn.ReLU())
        self.head = nn.Sequential(nn.Linear(32 + self.context, 32), nn.ReLU(), nn.Linear(32, 1))

    def forward(self, x, mask):
        src, dst, context = x.split([ENDPOINT, ENDPOINT, self.context], dim=-1)
        h = torch.cat([self.encoder(src), self.encoder(dst), context], dim=-1)
        return self.head(h).squeeze(-1).masked_fill(~mask, -torch.inf)

    @torch.no_grad()
    def choose(self, state):
        x, mask = state
        if not mask.any():
            raise ValueError("No feasible action")
        return int(self(torch.from_numpy(x), torch.from_numpy(mask)).argmax())

    def save(self, path, metadata):
        payload = dict(version=self.version, candidates=K, metadata=metadata,
                       weights={k: v.tolist() for k, v in self.state_dict().items()})
        with ZipFile(path, 'w', compression=ZIP_DEFLATED) as z:
            z.writestr(MEMBER, json.dumps(payload, allow_nan=False))

    @classmethod
    def load(cls, path):
        with ZipFile(path) as z:
            data = json.loads(z.read(MEMBER))
        if data['version'] not in (VERSION, FORECAST_VERSION, ROTATION_VERSION, FAIR_VERSION) or data['candidates'] != K:
            raise ValueError("Incompatible candidate checkpoint")
        net = cls(data['version'])
        net.load_state_dict({k: torch.tensor(v) for k, v in data['weights'].items()})
        return net.eval()

