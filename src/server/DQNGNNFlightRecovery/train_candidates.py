"""Train the masked Q network with experience replay on pre-validation dates."""
import argparse
from collections import deque
from copy import deepcopy
from pathlib import Path
import random

import numpy as np
import pandas as pd
import torch
from torch.nn.functional import smooth_l1_loss

from recovery_identity import recovery_cohort, with_recovery_ids
from .candidate_policy import CandidateQ, DailyGraph, Dispatch
from .weather_risk import calculate_risk, obcc_name_to_id_map

RAW = Path(__file__).resolve().parent / 'Data' / 'raw'


def training_days(path):
    reader = pd.read_excel if path.suffix == '.xlsx' else pd.read_csv
    rows = with_recovery_ids(reader(path, dtype={'唯一序列号': 'string'}))
    weather = pd.read_csv(RAW / 'filled_weather_data_zhuanhuan.csv', low_memory=False)
    days = []
    for day in pd.date_range('2025-05-18', '2025-05-22'):
        flights = rows[pd.to_datetime(rows['计划离港时间']).dt.normalize() == day]
        graph = DailyGraph(flights, weather, day, obcc_name_to_id_map, calculate_risk)
        days.append((graph, flights))
    return days


def update(net, target, optimizer, batch):
    x, mask, actions, rewards, nx, nm = (torch.from_numpy(np.stack(a)) for a in zip(*batch))
    q = net(x, mask).gather(1, actions[:, None]).squeeze(1)
    with torch.no_grad():
        future = target(nx, nm).amax(dim=1).masked_fill(~nm.any(dim=1), 0)
        expected = rewards.float() + 0.95 * future
    loss = smooth_l1_loss(q, expected)
    optimizer.zero_grad()
    loss.backward()
    torch.nn.utils.clip_grad_norm_(net.parameters(), 5, error_if_nonfinite=True)
    optimizer.step()


def train(args):
    torch.set_num_threads(1)
    torch.manual_seed(args.seed)
    rng = random.Random(args.seed)
    net = CandidateQ()
    target = deepcopy(net)
    optimizer = torch.optim.Adam(net.parameters(), lr=0.002)
    buffer = deque(maxlen=4096)
    days = training_days(args.flights)
    steps = 0
    for episode in range(args.episodes):
        graph, flights = rng.choice(days)
        airport = rng.choice(['ZGGG', 'ZGSZ'])
        start = graph.day + pd.Timedelta(hours=rng.randint(6, 16))
        end = start + pd.Timedelta(hours=rng.randint(1, 3))
        deps = flights[flights['计划起飞站四字码'] == airport]
        ids = deps.loc[recovery_cohort(deps, start, end) != 'excluded', 'recovery_id']
        env = Dispatch(graph, airport, ids, end, rng.choice([1, 2, 3]))
        state = env.observe()
        while state[1].any():
            if rng.random() < max(.08, 1 - steps/2200):
                action = int(rng.choice(np.flatnonzero(state[1]).tolist()))
            else:
                action = net.choose(state)
            after, reward = env.step(action)
            buffer.append((*state, action, reward, *after))
            state = after
            steps += 1
            if len(buffer) >= 64:
                update(net, target, optimizer, rng.sample(buffer, 32))
            if steps % 150 == 0:
                target.load_state_dict(net.state_dict())
        if episode % 10 == 0:
            print('episode', episode, 'transitions', steps, flush=True)
    if steps < 64:
        raise ValueError('Not enough training transitions')
    net.save(args.output, dict(seed=args.seed, episodes=args.episodes, steps=steps,
                               dates=[str(g.day.date()) for g, _ in days]))
    print('saved', args.output, steps)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--flights', type=Path, default=RAW / '航班运行数据.xlsx')
    parser.add_argument('--episodes', type=int, default=80)
    parser.add_argument('--seed', type=int, default=99)
    parser.add_argument('--output', type=Path, required=True)
    train(parser.parse_args())

