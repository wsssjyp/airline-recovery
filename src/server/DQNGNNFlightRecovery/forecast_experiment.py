"""Train and evaluate v2. Hold out complete days from scheduling training."""
import argparse
from collections import deque
from copy import deepcopy
from pathlib import Path
import random

import numpy as np
import pandas as pd
import torch

from recovery_identity import recovery_cohort
from .candidate_policy import CandidateQ, DailyGraph, FORECAST_VERSION
from .forecast_control import ForecastDispatch
from .train_candidates import update


def cases(folder, dates, *, rotation=False, closure_hours=3):
    for day in dates:
        df = pd.read_csv(folder/f'{day}.csv', dtype={'recovery_id':'string'})
        date = pd.Timestamp(2025, 5, day)
        graph = DailyGraph(df, pd.DataFrame({'时间':[], 'OBCC':[]}), date, {}, None)
        for hour in (8,14):
            with np.load(folder/f'{day}-{hour}.npz') as z:
                data = dict(z)
            prediction = np.load(folder/f'{day}-{hour}.npy')
            start = date + pd.Timedelta(hours=hour)
            end = start + pd.Timedelta(hours=closure_hours)
            for airport, spacing in [('ZGGG',1), ('ZGSZ',2)]:
                rows = df[df['计划起飞站四字码'] == airport]
                ids = rows.loc[recovery_cohort(rows,start,end)!='excluded','recovery_id'].tolist()
                if ids:
                    case = (graph,airport,ids,end,spacing,data,prediction)
                    if rotation:
                        from .rotations import rotations
                        case += (rotations(df, ids, start),)
                    yield case


def train(args, *, rotation=False, fair=False):
    rng = random.Random(args.seed)
    torch.manual_seed(args.seed)
    if rotation:
        from .rotation_control import RotationDispatch
        from .candidate_policy import ROTATION_VERSION
    if fair:
        from .candidate_policy import FAIR_VERSION
        from .fair_control import FairDispatch
        version = FAIR_VERSION
    else:
        version = ROTATION_VERSION if rotation else FORECAST_VERSION
    net = CandidateQ(version)
    target = deepcopy(net)
    optimizer = torch.optim.Adam(net.parameters(), lr=0.001)
    memory = deque(maxlen=6000)
    hours = (1,3,6) if fair else (3,)
    samples = [s for h in hours for s in cases(args.directory, range(18,23),
                                               rotation=rotation or fair, closure_hours=h)]
    if fair and (len(samples) != 60 or args.episodes <= 0 or args.episodes % len(samples)):
        raise ValueError('Fair training requires complete epochs of 60 scenarios')
    steps = 0
    for ep in range(args.episodes):
        if fair:
            if ep % len(samples) == 0:
                rng.shuffle(samples)
            env = FairDispatch(*samples[ep % len(samples)])
        elif rotation:
            env = RotationDispatch(*rng.choice(samples))
        else:
            env = ForecastDispatch(*rng.choice(samples), allow_idle=True)
        state = env.observe()
        while state[1].any():
            if not state[1][1:].any():
                action = 0
            elif rng.random() < max(.08, 1 - steps/4000):
                action = rng.choice(np.flatnonzero(state[1]).tolist())
            else:
                action = net.choose(state)
            after, reward = env.step(action)
            memory.append((*state, action, reward, *after))
            steps += 1
            if steps >= 64:
                update(net, target, optimizer, rng.sample(memory, 32))
            if steps % 200 == 0:
                target.load_state_dict(net.state_dict())
            state = after
        if ep % 10 == 0:
            print(ep,steps,flush=True)
    if steps < 64:
        raise ValueError('Not enough training samples')
    net.save(args.model, dict(seed=args.seed,episodes=args.episodes,steps=steps,
                              first='2025-05-18',last='2025-05-22',closure_hours=hours))
    print('saved',args.model,steps,flush=True)


def evaluate(args):
    net = CandidateQ.load(args.model)
    results = []
    for sample in cases(args.directory, range(24,30)):
        graph, airport, ids, end, spacing, data, prediction = sample
        for method in ['fifo','dqn','dqn_no_idle']:
            env = ForecastDispatch(*sample, allow_idle=method=='dqn')
            state = env.observe()
            score = 0
            while state[1].any():
                action = net.choose(state) if method!='fifo' else int(state[1][1])
                state,reward = env.step(action)
                score += reward
            rows = env.schedule
            times = [pd.Timestamp(row['new_time']) for row in rows]
            delay = [(when-pd.Timestamp(row['original_time'])).total_seconds()/60
                     for when,row in zip(times,rows)]
            assigned = {row['flight_id'] for row in rows}
            if len(assigned) != len(rows) or not assigned.issubset(ids):
                raise ValueError('Duplicate or foreign flight id')
            if len(rows) != len(ids):
                raise ValueError('Incomplete dispatch: comparison requires full coverage')
            if method == 'fifo':
                assert [r['flight_id'] for r in rows] == sorted(ids, key=lambda k: (graph.routes[airport][k].planned,k))
            assert all(t>=end for t in times)
            assert all((b-a).total_seconds()>=60*spacing for a,b in zip(times,times[1:]))
            assert all(sum(pd.Timestamp(w['from'])<=t<pd.Timestamp(w['until']) for t in times)
                       <=w['maxDepartures'] for w in env.budgets)
            assert all(t < env.until for t in times)
            elapsed = [(t-end).total_seconds()/60 for t in times]
            results.append(dict(day=str(graph.day.date()),hour=end.hour-3,airport=airport,method=method,
                                count=len(ids),scheduled=len(rows),delay=sum(delay),p95=np.percentile(delay,95),
                                maximum=max(delay),clear=elapsed[-1],queue_minutes=sum(elapsed),
                                forecast_sum=env.pressure,forecast_n=env.forecast_count,
                                reordered=sum(x['action']>1 for x in rows),waits=env.avoidable_wait,
                                reward=score, violations=0))
    pd.DataFrame(results).to_csv(args.output,index=False)
    print(pd.DataFrame(results).groupby('method').mean(numeric_only=True).T)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--episodes', type=int)
    parser.add_argument('--seed', type=int, default=99)
    parser.add_argument('--evaluate-only',action='store_true')
    parser.add_argument('--rotation', action='store_true')
    parser.add_argument('--train-fair', action='store_true',
                        help='Train v4 only. Use fair_experiment for paired evaluation.')
    parser.add_argument('--closure-hours', type=int, default=3, choices=range(1,11),
                        help='Duration for rotation evaluation only')
    args = parser.parse_args()
    if args.episodes is None:
        args.episodes = 120 if args.train_fair else 100
    torch.set_num_threads(1)
    if args.train_fair:
        if args.rotation or args.evaluate_only:
            parser.error('--train-fair does not accept --rotation or --evaluate-only')
        train(args, fair=True)
        raise SystemExit
    if args.output is None:
        parser.error('--output is required for evaluation')
    if not args.evaluate_only:
        train(args, rotation=args.rotation)
    if args.rotation:
        from .rotation_experiment import compare
        compare(args)
    else:
        evaluate(args)

