import unittest

import numpy as np
import pandas as pd

from DQNGNNFlightRecovery.forecast_control import ForecastDispatch
from DQNGNNFlightRecovery.outlook import prepare, INDEX, limits
from test_candidate_policy import DAY, OPEN, environment


class ForecastTests(unittest.TestCase):
    def setUp(self):
        self.rows = pd.DataFrame({
            '计划起飞站四字码': ['ZGGG'], '计划到达站四字码': ['ZGSZ'],
            '计划离港时间': [DAY+'08:05'], '计划到港时间': [DAY+'09:00'],
            '实际离港时间': [DAY+'08:15'], '实际到港时间': [DAY+'09:20']})
        self.weather = pd.DataFrame({'时间': [DAY+'07:30', DAY+'08:00'],
                                     'CSRA_INSERT_DT': [DAY+'08:01', DAY+'08:00'],
                                     'OBCC': [1, 1]})
        self.data = prepare(self.rows, self.weather, DAY+'08:00')

    def test_as_of(self):
        self.rows['实际离港时间'] = DAY+'08:00'
        self.rows['实际到港时间'] = DAY+'16:00'
        other = prepare(self.rows, self.weather.iloc[:0], DAY+'08:00')
        for key in other:
            np.testing.assert_array_equal(self.data[key], other[key])
        self.assertEqual(self.data['actual'].sum(), 0)
        self.assertEqual(self.data['schedule'].sum(), 2)

    def test_partial_reopen_and_expired_horizon(self):
        self.data['actual'][:, INDEX['ZGGG'], 1] = 8
        self.data['risk'][INDEX['ZGGG'], 0] = .5
        self.data['schedule'][6, INDEX['ZGGG'], 1] = 2
        budgets = limits(self.data, 'ZGGG', DAY+'11:15')
        self.assertEqual([w['maxDepartures'] for w in budgets[:2]], [2, 6])
        self.assertFalse(limits(self.data, 'ZGGG', '2025-05-25 08:00'))

    def test_forecasts_and_intersection_of_quotas(self):
        base = environment()
        self.data['schedule'][6, INDEX['ZGGG'], 1] = 1
        forecast = np.zeros((48,112,2))
        forecast[7, INDEX['ZGGG'], 1] = 15
        rules = {'capacity': {'windows': [{'from': DAY+'11:30', 'until': DAY+'11:40',
                                            'maxDepartures': 0}]}}
        env = ForecastDispatch(base.graph, 'ZGGG', base.pending, OPEN, 2, self.data, forecast, rules)
        _, mask = env.observe()
        self.assertEqual(mask.sum(), 1)
        (x, mask), _ = env.step(0)
        self.assertEqual(env.now, pd.Timestamp(DAY+'11:40'))
        self.assertFalse(mask[0])
        self.assertEqual(x[1, -6], .5)
        self.assertEqual(x[1, -2], 1)
        (_, mask), _ = env.step(1)
        self.assertTrue(mask[0])
        self.assertFalse(mask[1:].any())
        env.step(0)
        self.assertEqual(env.now, pd.Timestamp(DAY+'12:00'))
