"""Rotation-aware actions shared by training and recovery."""
from datetime import timedelta

import numpy as np
import pandas as pd

from .forecast_control import ForecastDispatch
from .rotations import propagated


class RotationDispatch(ForecastDispatch):
    def __init__(self, graph, airport, ids, reopen, spacing, data, prediction, rules, departments=None):
        super().__init__(graph, airport, ids, reopen, spacing, data, prediction, departments)
        self.rules = rules
        self.ready = {k: pd.Timestamp(r['ready']) for k,r in rules.items() if r['ready']}
        self.released = {}
        self.parents = {r['predecessor'] for r in rules.values() if r['predecessor']}

    def _next_open(self, flight):
        r = self.rules[flight.id]
        parent = r['predecessor']
        if parent and parent not in self.released:
            return None
        earliest = self.ready.get(flight.id, self.now)
        if parent:
            earliest = max(earliest, self.released[parent]+timedelta(seconds=r['lagSeconds']))
        return self._available_from(flight, earliest)

    def observe(self):
        x, mask = super().observe()
        features = np.zeros((len(mask), 4), np.float32)
        for i,f in enumerate(self.choices, 1):
            rule = self.rules[f.id]
            delay = (self.now-f.planned).total_seconds()
            extra = propagated(rule, delay)
            marginal = (propagated(rule, delay+1800)-extra)/1800
            features[i] = [marginal, len(rule['slackSeconds']), extra/14400, f.id in self.parents]
        self.marginal = features[:,0]
        return np.column_stack((x, features)), mask

    def _dispatch_reward(self, f, action):
        delay = (self.now-f.planned).total_seconds()
        # Direct and downstream delay are charged exactly once at dispatch.
        loss = delay + propagated(self.rules[f.id], delay)
        # Local regret: avoid delaying an alternative whose next legs lack slack.
        regret = self.marginal[self.mask].max() - self.marginal[action]
        return 1 - loss/36000 - regret - .02*(action-1)

    def step(self, action):
        if not 0 <= action < len(self.mask) or not self.mask[action]:
            raise ValueError('Invalid rotation action')
        reward = 0.
        if action:
            f = self.choices[action-1]
            self.released[f.id] = self.now
            reward = self._dispatch_reward(f, action)
        elif self.mask[1:].any():
            reward = -3.
        state, _ = super().step(action)
        if not state[1].any():
            reward -= 20*len(self.pending)
        return state, float(reward)

