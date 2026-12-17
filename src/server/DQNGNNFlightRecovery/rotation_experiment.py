"""Paired holdout. Reject incomplete plans instead of rewarding omissions."""
import numpy as np
import pandas as pd

from .candidate_policy import CandidateQ
from .forecast_experiment import cases
from .rotation_control import RotationDispatch
from .rotations import propagated


def evaluate_plan(env, ids, end, spacing, method):
    schedule = env.schedule
    times = {r['flight_id']: pd.Timestamp(r['new_time']) for r in schedule}
    if len(times) != len(schedule) or set(times) != set(ids):
        raise ValueError(f'Incomplete or duplicate schedule: {set(ids)-times.keys()}')
    last = end - pd.Timedelta(minutes=spacing)
    used = {}
    delay, downstream = [], []
    for row in schedule:
        k = row['flight_id']
        t, rule = times[k], env.rules[k]
        p = rule['predecessor']
        if (t < last + pd.Timedelta(minutes=spacing) or t >= env.until
                or t < env.ready.get(k,end)
                or (p and t < times[p]+pd.Timedelta(seconds=rule['lagSeconds']))):
            raise ValueError(f'Invalid timing for {k}')
        slot = env.graph.slot(t)
        used[slot] = used.get(slot,0)+1
        if used[slot] > env.capacity.get(slot,0):
            raise ValueError(f'Over capacity at {t}')
        last = t
        seconds = (t-pd.Timestamp(row['original_time'])).total_seconds()
        delay.append(seconds/60)
        downstream.append(propagated(rule, seconds)/60)
    return dict(method=method, count=len(ids), scheduled=len(times), delay=sum(delay),
                propagation=sum(downstream), loss=sum(delay)+sum(downstream),
                p95=np.percentile(delay,95), maximum=max(delay), clear=(last-end).total_seconds()/60,
                with_next=sum(bool(r['slackSeconds']) for r in env.rules.values()),
                late_ready=sum(t>end for t in env.ready.values()),
                dependencies=sum(bool(r['predecessor']) for r in env.rules.values()),
                reordered=sum(r['action']>1 for r in schedule), violations=0)


def compare(args):
    net = CandidateQ.load(args.model)
    results = []
    for sample in cases(args.directory, range(24,30), rotation=True, closure_hours=args.closure_hours):
        graph, airport, ids, end, spacing = sample[:5]
        for method in ['fifo','dqn']:
            env = RotationDispatch(*sample)
            state = env.observe()
            while state[1].any():
                action = net.choose(state) if method=='dqn' else int(state[1][1])
                state, _ = env.step(action)
            metrics = evaluate_plan(env, ids, end, spacing, method)
            results.append(dict(day=str(graph.day.date()),hour=(end.hour-args.closure_hours)%24,airport=airport,**metrics))
    table = pd.DataFrame(results)
    table.to_csv(args.output,index=False)
    print(table.groupby('method').sum(numeric_only=True).T)
