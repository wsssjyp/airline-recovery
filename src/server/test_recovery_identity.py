import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pandas as pd

from recovery_identity import recovery_cohort, with_recovery_ids


class RecoveryIdentityTest(unittest.TestCase):
    def test_excess_departures_drain_the_queue_and_threshold_only_controls_alert(self):
        from STGMAGNet.backlog import detect_backlog_hours
        start, end, volume = detect_backlog_hours(
            {'Hour08': 25, 'Hour09': 5, 'Hour10': 4}, {'Hour08': 5, 'Hour09': 20, 'Hour10': 15})
        self.assertEqual((start, end), ('Hour08', 'Hour09'))
        self.assertEqual(list(volume.values()), [20, 5, 0])

    def test_cohort_as_of_closure_start(self):
        day = '2025-05-24 '
        flights = pd.DataFrame({
            '计划离港时间': [day + t for t in ['07:00', '07:10', '07:30', '08:00', '08:05', '10:59', '11:00']]
                          + ['2025-05-23 23:59'],
            '实际离港时间': [day + '07:55', day + '09:00', None, '-', day + '08:00', None, None, None],
            '取消时间': ['-', None, day + '07:59', day + '08:30', None, None, None, None]
        })
        self.assertEqual(recovery_cohort(flights, day + '08:00', day + '11:00').tolist(),
                         ['excluded', 'pending', 'excluded', 'closure', 'excluded', 'closure', 'excluded', 'excluded'])
        flights.loc[2, '取消时间'] = 'bad-date'
        with self.assertRaisesRegex(ValueError, '取消时间'):
            recovery_cohort(flights, day + '08:00', day + '11:00')

    def test_backlog_keeps_the_unadjusted_flight_with_the_same_planned_time(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'DQN').mkdir()
            (root / 'flights.csv').write_text(
                '唯一序列号,计划起飞站四字码,计划离港时间,实际离港时间\n'
                'one,ZGGG,2025-05-24 08:15,2025-05-24 08:20\n'
                'two,ZGGG,2025-05-24 08:15,2025-05-24 08:20\n', encoding='utf-8')
            (root / 'DQN' / 'schedule.csv').write_text(
                'flight_id,original_time,new_time\n'
                'one,2025-05-24 08:15,2025-05-24 09:00\n'
                'unknown,2025-05-24 08:15,2025-05-24 10:00\n', encoding='utf-8')
            subprocess.run([sys.executable, str(Path(__file__).parent / 'STGMAGNet' / 'backlog_analysis.py'),
                            '2025-05-24', str(root / 'flights.csv')], check=True, capture_output=True,
                           env=dict(os.environ, AIRLINE_RESULT_DIR=directory, PYTHONUTF8='1'))
            data = json.loads((root / 'backlog' / '2025-05-24_merged_df.json').read_text(encoding='utf-8'))
            self.assertEqual(data['plan_dep']['2025-05-24 08:00:00'], 2)
            self.assertEqual(data['AI_dep']['2025-05-24 08:00:00'], 1)
            self.assertEqual(data['AI_dep']['2025-05-24 09:00:00'], 1)
            self.assertEqual(sum(data['AI_dep'].values()), 2)
            self.assertEqual(data['real_dep_delay']['2025-05-24 08:30:00'], 0)
            self.assertEqual(data['AI_dep_delay']['2025-05-24 08:30:00'], 1)
            self.assertEqual(data['AI_dep_delay']['2025-05-24 09:00:00'], 0)
            unmatched = json.loads((root / 'backlog' / '2025-05-24_unmatched.json').read_text(encoding='utf-8'))
            self.assertEqual(unmatched, [{'row': 2, 'flightId': 'unknown', 'reason': 'unknown_flight_id'}])

    def test_source_ids_and_batch_row_fallback_are_repeatable(self):
        source = pd.DataFrame({'唯一序列号': ['001', '8', '8.0', None]})
        identified = with_recovery_ids(source)
        self.assertEqual(identified['recovery_id'].tolist(), ['001', 'row:2', 'row:3', 'row:4'])
        self.assertEqual(with_recovery_ids(identified.iloc[::-1])['recovery_id'].tolist(),
                         ['row:4', 'row:3', 'row:2', '001'])


if __name__ == '__main__':
    unittest.main()
