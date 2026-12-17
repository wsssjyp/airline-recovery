"""Paired multi-duration benchmark with a common feasibility and fairness mask."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd
import torch

from .candidate_policy import CandidateQ, FAIR_VERSION
from .fair_control import FairDispatch, MAX_BYPASSES, MAX_GAP_MINUTES
from .forecast_experiment import cases
from .rotation_experiment import evaluate_plan
from .rotations import propagated

BASELINES = ('fifo', 'edd', 'max_propagation', 'marginal')


def heuristic(env, method):
    """Ties keep the first feasible flight. EDD uses a soft rotation deadline."""
    feasible = np.flatnonzero(env.mask[1:]) + 1
    if not len(feasible):
        return 0

    def key(i):
        f = env.choices[i-1]
        rule = env.rules[f.id]
        delay = (env.now-f.planned).total_seconds()
        if method == 'edd':
            slack = rule['slackSeconds']
            return slack[0]-delay if slack else float('inf')
        if method == 'max_propagation':
            return -propagated(rule, delay)
        if method == 'marginal':
            return -env.marginal[i]
        if method != 'fifo':
            raise ValueError(method)
        return 0

    return int(min(feasible, key=key))


def run(sample, method, net, reference):
    _, _, ids, end, spacing = sample[:5]
    env = FairDispatch(*sample)
    state = env.observe()
    max_gap = 0
    while state[1].any():
        action = net.choose(state) if net is not None else heuristic(env, method)
        if action:
            gap = (env.choices[action-1].planned-env.choices[0].planned).total_seconds()/60
            max_gap = max(max_gap, gap)
        state, _ = env.step(action)
    check = evaluate_plan(env, ids, end, spacing, method)
    maximum = max(env.bypassed.values())
    if maximum > MAX_BYPASSES or max_gap > MAX_GAP_MINUTES:
        raise ValueError('Fairness invariant violated')
    if reference is None:
        reference = env.released
    extra = [(t-reference[k]).total_seconds()/60 for k,t in env.released.items()]
    check.update(max_bypasses=maximum, max_gap=max_gap, max_extra=max(extra),
                 over_30=sum(d>30 for d in extra))
    return check, reference


def compare(folder, models, durations, output):
    nets = {p.stem: CandidateQ.load(p) for p in models}
    if len(nets) != len(models) or set(nets).intersection(BASELINES):
        raise ValueError('Each model must have a distinct name')
    if any(net.version != FAIR_VERSION for net in nets.values()):
        raise ValueError('Expected v4 weights')
    results = []
    for hours in durations:
        for sample in cases(folder, range(23,30), rotation=True, closure_hours=hours):
            graph, airport, _, end = sample[:4]
            reference = None
            for method in (*BASELINES, *nets):
                metrics, reference = run(sample, method, nets.get(method), reference)
                results.append(dict(day=str(graph.day.date()), hour=end.hour-hours, airport=airport,
                                    closure_hours=hours, **metrics))
        print('completed', hours, len(results), flush=True)
    df = pd.DataFrame(results)
    if len(df) != len(durations)*28*(len(nets)+len(BASELINES)):
        raise ValueError('Incomplete benchmark grid')
    write_results(df, output)
    print(df.groupby(['closure_hours','method']).agg(
        loss=('loss','sum'), p95=('p95','mean'), maximum=('maximum','mean'),
        max_extra=('max_extra','max'), over_30=('over_30','sum')))


def write_results(df, output):
    keys = ['day', 'hour', 'airport', 'closure_hours']
    if df.duplicated(keys+['method']).any() or not df.groupby(keys).size().eq(df.method.nunique()).all():
        raise ValueError('Unpaired scenarios or duplicate methods')
    base = df[df.method=='fifo'].set_index(keys)
    df = df.join(base[['count','loss','p95','maximum']].add_prefix('fifo_'), on=keys, validate='many_to_one')
    if not df.fifo_count.eq(df['count']).all():
        raise ValueError('Flight count mismatch')
    df['win'] = df.loss < df.fifo_loss
    df['tie'] = df.loss == df.fifo_loss
    df['diff_p95'] = df.p95 - df.fifo_p95
    df['diff_max'] = df.maximum - df.fifo_maximum
    summary = df.groupby(['closure_hours','method']).agg(
        n=('count','sum'), loss=('loss','sum'), base=('fifo_loss','sum'),
        win=('win','sum'), tie=('tie','sum'), p95=('p95','mean'), maximum=('maximum','mean'),
        worst=('max_extra','max'), over30=('over_30','sum'), propagation=('propagation','sum'),
        direct=('delay','sum'))
    summary['change'] = 100*(summary.loss/summary.base-1)
    df.to_csv(output,index=False)
    summary.round(4).to_csv(output.with_name(output.stem + '-summary.csv'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--directory', type=Path, required=True)
    parser.add_argument('--models', type=Path, nargs='+', required=True)
    parser.add_argument('--hours', type=int, nargs='+', default=[1,3,6], choices=[1,3,6])
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    torch.set_num_threads(1)
    compare(args.directory, args.models, args.hours, args.output)
