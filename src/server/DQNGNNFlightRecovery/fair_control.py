"""Shared action limits for fair recovery and policy comparisons."""
import numpy as np

from .rotation_control import RotationDispatch
from .rotations import propagated

MAX_BYPASSES = 3
MAX_GAP_MINUTES = 15


class FairDispatch(RotationDispatch):
    def observe(self):
        x, mask = super().observe()
        context = np.zeros((len(mask), 4), np.float32)
        if self.choices:
            # First feasible by deadline, then planned time, then stable id.
            head = self.choices[0]
            mask[0] = False
            for i, f in enumerate(self.choices, 1):
                gap = max(0, (f.planned-head.planned).total_seconds()/60)
                if gap > MAX_GAP_MINUTES:
                    mask[i] = False
                if self.bypassed[f.id] >= MAX_BYPASSES:
                    mask[i+1:] = False
                context[i] = [gap/MAX_GAP_MINUTES, self.bypassed[f.id]/MAX_BYPASSES,
                              (i-1)/MAX_BYPASSES, self.closure_hours/6]
        self.context = context
        return np.column_stack((x, context)), mask

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.closure_hours = (self.graph.slot(self.now)-self.first)/2

    def _dispatch_reward(self, f, action):
        delay = (self.now-f.planned).total_seconds()
        downstream = propagated(self.rules[f.id], delay)
        regret = self.marginal[self.mask].max() - self.marginal[action]
        # Additional displacement is more expensive when the head is already overdue.
        age = (self.now-self.choices[0].planned).total_seconds()/3600
        gap = self.context[action, 0]
        skipped = sum(1 + self.bypassed[g.id] for g in self.choices[:action-1])
        fairness = .08*skipped + .35*gap*(1 + max(0, age-2)/4)
        return 1 - (delay+downstream)/72000 - .8*regret - fairness

