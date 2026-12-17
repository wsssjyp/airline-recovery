import unittest
import pandas as pd

from DQNGNNFlightRecovery.rotations import rotations, propagated

DAY = '2025-05-24 '
START = DAY+'08:00'


class RotationTest(unittest.TestCase):
    def setUp(self):
        self.rows = pd.DataFrame({
            'recovery_id': list('abcde'), '机尾号': ['B1234']*5,
            '计划起飞站四字码': ['ZBAA','ZGGG','ZGSZ','ZGGG','ZSPD'],
            '计划到达站四字码': ['ZGGG','ZGSZ','ZGGG','ZSPD','ZBAA'],
            '计划离港时间': [DAY+x for x in ['07:00','10:00','12:00','14:00','17:00']],
            '计划到港时间': [DAY+x for x in ['09:00','11:00','13:00','16:00','19:00']],
            '实际离港时间': [DAY+'07:50']+[None]*4})

    def test_release_and_propagation_stop_at_next_affected_leg(self):
        r = rotations(self.rows, ['b','d'], START)
        self.assertEqual(pd.Timestamp(r['b']['ready']), pd.Timestamp(DAY+'10:30'))
        self.assertEqual(r['b']['slackSeconds'], [1200])
        self.assertEqual(r['d']['predecessor'], 'b')
        self.assertEqual(r['d']['lagSeconds'], 200*60)
        self.assertEqual(propagated(r['b'], 3600), 2400)
        full = rotations(self.rows, ['b'], START)
        self.assertEqual(full['b']['slackSeconds'], [1200,2400,3600])
        self.assertEqual(propagated(full['b'], 3600), 3600)

    def test_no_lookahead_and_broken_chain(self):
        ref = rotations(self.rows, ['b','d'], START)
        self.rows['实际到港时间'] = DAY+'20:30'
        self.rows['取消时间'] = DAY+'08:01'
        self.assertEqual(rotations(self.rows, ['b','d'], START), ref)
        self.rows.loc[2,'计划起飞站四字码'] = 'ZBAA'
        result = rotations(self.rows, ['b','d'], START)
        self.assertFalse(result['b']['slackSeconds'])
        self.assertIsNone(result['d']['predecessor'])

    def test_dispatch_waits_for_actual_parent_slot_and_intersects_crew(self):
        import numpy as np
        from DQNGNNFlightRecovery.rotation_control import RotationDispatch
        from DQNGNNFlightRecovery.candidate_policy import DailyGraph
        from DQNGNNFlightRecovery.outlook import prepare
        weather = pd.DataFrame({'时间': [], 'OBCC': []})
        self.rows['实际到港时间'] = None
        graph = DailyGraph(self.rows, weather, START, {}, None)
        data = prepare(self.rows, weather, START)
        data['schedule'].fill(0)
        data['actual'].fill(4)
        ids = ['b', 'd']
        rules = rotations(self.rows, ids, START)
        crew = {'crew': {'windows': [{'flightId': 'b', 'from': DAY+'15:30', 'until': DAY+'16:00'}]}}
        env = RotationDispatch(graph, 'ZGGG', ids, DAY+'15:00', 1, data,
                               np.zeros((48,112,2)), rules, crew)
        _, mask = env.observe()
        self.assertTrue(mask[0] and not mask[1:].any())
        env.step(0)
        self.assertEqual([f.id for f in env.choices], ['b'])
        env.step(1)
        env.step(0)
        self.assertEqual(env.now, pd.Timestamp(DAY+'18:50'))
        self.assertEqual([f.id for f in env.choices], ['d'])

    def test_missing_tail_never_joins_unknown_aircraft(self):
        self.rows['机尾号'] = '-'
        r = rotations(self.rows, ['b','d'], START)
        self.assertTrue(all(v['ready'] is None and not v['slackSeconds'] for v in r.values()))

