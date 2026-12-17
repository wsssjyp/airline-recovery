import unittest
from pathlib import Path

import numpy as np
import pandas as pd
import torch

from DQNGNNFlightRecovery.candidate_policy import CandidateQ, DailyGraph, Dispatch, K


DAY = '2025-05-24 '
OPEN = DAY + '11:00'


def window(fid, start, end):
    return {'flightId': fid, 'from': DAY + start, 'until': DAY + end}


def environment(n=3, rules=None, spacing=2):
    data = pd.DataFrame({
        'recovery_id': [str(i) for i in range(n)],
        '计划起飞站四字码': ['ZGGG'] * n,
        '计划到达站四字码': ['EGSS', 'OERK', 'OMDW'] * (n//3) + ['EGSS'] * (n%3),
        '计划离港时间': [DAY + '08:00'] * n,
        '计划到港时间': [DAY + '17:00'] * n
    })
    weather = pd.DataFrame({'时间': [OPEN], 'OBCC': [1]})
    graph = DailyGraph(data, weather, DAY, {'ZGGG': 1}, lambda _: 50)
    return Dispatch(graph, 'ZGGG', data.recovery_id, OPEN, spacing, rules)


class CandidateTest(unittest.TestCase):
    def test_airports_without_weather_still_have_edges_and_are_selectable(self):
        env = environment()
        x, mask = env.observe()
        self.assertEqual(len(env.graph.index), 4)
        self.assertEqual(len(env.graph.neighbors[env.origin]), 3)
        self.assertEqual(x[1, 3], 0)
        self.assertEqual(x[1, 11], 1)
        self.assertEqual(mask.tolist(), [True]*4 + [False]*7)
        with self.assertRaises(ValueError):
            env.step(4)
        env.step(3)
        self.assertEqual(env.schedule[0]['flight_id'], '2')
        self.assertNotIn('2', env.pending)
        env.step(1)
        self.assertEqual(env.schedule[1]['new_time'], DAY + '11:02:00')

    def test_window_conflict_stays_unresolved(self):
        rules = {'crew': {'windows': [window('0', '11:05', '12:00')]},
                 'ground': {'windows': [window('0', '11:00', '11:05')]}}
        env = environment(1, rules)
        self.assertFalse(env.observe()[1].any())
        self.assertEqual(list(env.pending), ['0'])
        self.assertFalse(env.schedule)

    def test_search_beyond_blocked_prefix_and_wait_for_quota(self):
        rules = {'crew': {'windows': [window(str(i), '11:08', '12:00') for i in range(K)]},
                 'capacity': {'windows': [{'from': OPEN, 'until': DAY + '11:10', 'maxDepartures': 1}]}}
        env = environment(K + 1, rules)
        env.observe()
        self.assertEqual([f.id for f in env.choices], ['10'])
        (x, mask), _ = env.step(1)
        self.assertEqual(np.flatnonzero(mask).tolist(), [0])
        self.assertEqual(CandidateQ().choose((x, mask)), 0)
        env.step(0)
        self.assertEqual(env.now, pd.Timestamp(DAY + '11:10'))
        self.assertEqual(len(env.choices), K)

    def test_flight_cannot_be_bypassed_indefinitely(self):
        env = environment(K + 4)
        env.observe()
        oldest = env.choices[0].id
        for _ in range(K - 1):
            env.step(2)
        self.assertEqual(env.choices[0].id, oldest)
        self.assertEqual(np.flatnonzero(env.mask).tolist(), [1])
        env.step(1)
        self.assertEqual(env.schedule[-1]['flight_id'], oldest)

    def test_deadline_and_masked_q_values(self):
        env = environment(rules={'ground': {'windows': [window('2', '11:00', '11:02')]}})
        x, mask = env.observe()
        self.assertEqual(np.flatnonzero(mask).tolist(), [1])
        self.assertEqual(env.choices[0].id, '2')
        net = CandidateQ.load(Path(__file__).parent / 'DQNGNNFlightRecovery/results/models/candidate_dqn_v1.zip')
        q = net(torch.from_numpy(x), torch.from_numpy(mask))
        self.assertTrue(torch.isneginf(q[~torch.from_numpy(mask)]).all())
        self.assertEqual(net.choose((x, mask)), 1)

    def test_cache_does_not_share_live_state_and_unknown_ids_are_reported(self):
        env = environment()
        env.observe()
        env.step(1)
        another = Dispatch(env.graph, 'ZGGG', {'0', '1', '2', 'unknown'}, OPEN)
        self.assertEqual(another.outside, ['unknown'])
        self.assertEqual(another.board[22, another.origin, 0], 0)
        self.assertEqual(env.board[22, env.origin, 0], 1)

