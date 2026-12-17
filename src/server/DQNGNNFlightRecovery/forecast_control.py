"""Forecast-aware controls. Both policies see the same estimated capacity."""
import copy
from datetime import timedelta
import numpy as np
import pandas as pd

from .candidate_policy import Dispatch, K
from .outlook import INDEX, limits


class ForecastDispatch(Dispatch):
    def __init__(self, graph, airport, ids, reopen, spacing, data, prediction, departments=None, *, allow_idle=False):
        # Never expose realized post-cutoff weather from the retrospective graph.
        graph = copy.copy(graph)
        graph.risk = np.zeros_like(graph.risk)
        graph.risk[:, :, 1] = 1
        self.mapping = {}
        for code, i in graph.index.items():
            if code in INDEX:
                graph.risk[:, i] = data['risk'][INDEX[code]]
                self.mapping[i] = INDEX[code]
        self.allow_idle = allow_idle or bool((departments or {}).get("crew") or (departments or {}).get("ground"))
        self.first = int(data['slot'])
        self.prediction = prediction
        self.budgets = limits(data, airport, reopen)
        super().__init__(graph, airport, ids, reopen, spacing, departments)
        self.until = graph.day + timedelta(minutes=30*(self.first+48))
        self.capacity = {graph.slot(pd.Timestamp(w['from'])):w['maxDepartures'] for w in self.budgets}
        self.used = {}
        self.pressure = 0.0
        self.forecast_count = 0
        self.avoidable_wait = 0

    def _next_open(self, flight):
        return self._available_from(flight, self.now)

    def _available_from(self, flight, ready):
        left, right = self.windows.get(flight.id, (self.now, self.until))
        t = max(left, self.now, ready)
        while t < min(right, self.until):
            blocked = next((b for a,b,n in self.quota if n == 0 and a <= t < b), None)
            if blocked is not None:
                t = blocked
                continue
            slot = self.graph.slot(t)
            if self.used.get(slot, 0) < self.capacity.get(slot, 0):
                return t
            t = self.graph.day + timedelta(minutes=30*(slot+1))
        return None

    def _flow(self, node, slot, channel):
        i = slot - self.first
        if node not in self.mapping or not 0 <= i < 48:
            return 0.0, 1.0
        return float(self.prediction[i, self.mapping[node], channel])/30, 0.0

    def observe(self):
        x, mask = super().observe()
        # No release-time tradeoff without flight-specific windows.
        if not self.allow_idle and mask[1:].any():
            mask[0] = False
        extra = np.zeros((K+1, 6), np.float32)
        if mask.any():
            slot = self.graph.slot(self.now)
            extra[:, 0] = self._flow(self.origin, slot, 1)[0]
            extra[:, 1] = self._flow(self.origin, slot+1, 1)[0]
            extra[:, 2] = (self.capacity.get(slot,0)-self.used.get(slot,0))/30
            for i, f in enumerate(self.choices, 1):
                eta = self.graph.slot(self.now + timedelta(minutes=f.duration))
                extra[i, 3:5] = self._flow(f.dest, eta, 0) if f.duration else (0,1)
                extra[i, 5] = self.bypassed[f.id]/(K-1)
        self.extra = extra
        return np.column_stack((x, extra)), mask

    def step(self, action):
        if not 0 <= action <= K or not self.mask[action]:
            raise ValueError('Invalid forecast dispatch action')
        before = self.now
        if action:
            f = self.choices[action-1]
            slot = self.graph.slot(before)
            self.used[slot] = self.used.get(slot, 0) + 1
            eta = self.graph.slot(before + timedelta(minutes=f.duration))
            load, missing = self.extra[action, 3:5]
            if not missing:
                self.pressure += float(load)*30
                self.forecast_count += 1
            elif eta < 96:
                load = self.board[eta, f.dest, 1]/30
            weather = self.graph.risk[0, f.dest, 0]
            # Pairwise extra squared delay caused by bypassing older flights.
            unfair = sum(max(0, (f.planned-other.planned).total_seconds()/3600)
                         for other in self.choices[:action-1])
            reward = 2 - float(load) - weather - .6*unfair - .15*(action-1)
        else:
            optional = bool(self.mask[1:].any())
            self.avoidable_wait += int(optional)
            reward = -3 if optional else 0
        state, _ = super().step(action)
        # Integral of queue length plus incremental quadratic overdue cost.
        # A forced jump over a closed period costs its full elapsed time.
        dt = (self.now-before).total_seconds()/3600
        hours = [max(0, (before-f.planned).total_seconds()/3600-2) for f in self.pending.values()]
        reward -= (len(hours)*dt + .5*sum(2*h*dt + dt*dt for h in hours))/10
        if not state[1].any():
            reward -= 10*len(self.pending)
        return state, float(reward)

