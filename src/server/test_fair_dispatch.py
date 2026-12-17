import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from DQNGNNFlightRecovery.candidate_policy import CandidateQ, DailyGraph, FAIR_VERSION
from DQNGNNFlightRecovery.fair_control import FairDispatch
from DQNGNNFlightRecovery.fair_experiment import BASELINES, heuristic
from DQNGNNFlightRecovery.outlook import prepare
from DQNGNNFlightRecovery.rotations import rotations


def fixture(minutes, departments=None):
    start = pd.Timestamp('2025-05-24 08:00')
    times = start + pd.to_timedelta(minutes, unit='min')
    df = pd.DataFrame(dict(recovery_id=list(map(str, range(len(times)))),
                           计划起飞站四字码='ZGGG', 计划到达站四字码='ZGSZ',
                           计划离港时间=times, 计划到港时间=times+pd.Timedelta(hours=1),
                           实际离港时间=None, 实际到港时间=None))
    weather = pd.DataFrame({'时间': [], 'OBCC': []})
    graph = DailyGraph(df, weather, start, {}, None)
    data = prepare(df, weather, start)
    data['actual'].fill(10)
    rules = rotations(df, df.recovery_id, start)
    return FairDispatch(graph, 'ZGGG', df.recovery_id, start+pd.Timedelta(hours=3),
                        1, data, np.zeros((48,112,2)), rules, departments)


class FairTests(unittest.TestCase):
    def test_boundary_and_bypass_cap(self):
        env = fixture([0,1,2,3,15,16])
        _, mask = env.observe()
        self.assertEqual(np.flatnonzero(mask).tolist(), [1,2,3,4,5])
        with self.assertRaises(ValueError):
            env.step(6)
        for _ in range(3):
            (_, mask), _ = env.step(2)
        self.assertEqual(np.flatnonzero(mask).tolist(), [1])
        self.assertEqual(env.bypassed['0'], 3)
        with self.assertRaises(ValueError):
            env.step(2)

    def test_heuristics_and_masks(self):
        env = fixture([0,1,2,30])
        env.rules['0']['slackSeconds'] = [0]
        env.rules['1']['slackSeconds'] = [600,600]
        env.rules['2']['slackSeconds'] = [9000]*3
        env.rules['3']['slackSeconds'] = [0]*8
        env.observe()
        self.assertEqual([heuristic(env,m) for m in BASELINES], [1,1,2,3])
        self.assertFalse(env.mask[4])

    def test_forced_wait_and_last_chance(self):
        windows = [{'flightId':str(i), 'from':'2025-05-24T11:10',
                    'until':'2025-05-24T11:11' if i else '2025-05-24T12:00'} for i in range(2)]
        env = fixture([0,35], {'crew':{'windows':windows}})
        env.observe()
        self.assertTrue(all(heuristic(env,m)==0 for m in BASELINES))
        (_, mask), _ = env.step(0)
        self.assertEqual(np.flatnonzero(mask).tolist(), [1])
        self.assertEqual(env.choices[0].id, '1')
        env.step(1)
        env.step(1)
        self.assertFalse(env.mask.any())

    def test_checkpoint_and_reward_tradeoff(self):
        net = CandidateQ.load(Path(__file__).parent/'DQNGNNFlightRecovery/results/models/fair_dqn_v4.zip')
        self.assertEqual(net.version, FAIR_VERSION)
        env = fixture([0,10,16])
        state = env.observe()
        self.assertIn(net.choose(state), [1,2])
        self.assertGreater(env._dispatch_reward(env.choices[0],1),
                           env._dispatch_reward(env.choices[1],2))
        env.rules['1']['slackSeconds'] = [0,0]
        env.observe()
        self.assertLess(env._dispatch_reward(env.choices[0],1),
                        env._dispatch_reward(env.choices[1],2))
