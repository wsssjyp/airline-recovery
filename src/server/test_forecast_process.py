"""Exercise the worker pipe without requiring a TensorFlow installation."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import analytics_worker


class ForecastProcessTests(unittest.TestCase):
    def test_reuses_process_then_restarts_after_exit(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(analytics_worker, 'STGMAGNET', Path(folder)), \
             patch.dict(os.environ, AIRLINE_FORECAST_PYTHON=sys.executable):
            Path(folder, 'dispatch_predict.py').write_text("""
import json, os, sys
for sequence, line in enumerate(sys.stdin, 1):
    command, *paths = json.loads(line)
    if command == 'fail':
        sys.exit(9)
    print(json.dumps(dict(command=command, pid=os.getpid(), sequence=sequence, paths=paths)), flush=True)
""", encoding='utf8')
            service = analytics_worker.ForecastProcess()
            try:
                first = service.request('dispatch', Path('输入 A'), Path('输出 A'))
                second = service.request('dashboard', Path('输入 B'), Path('输出 B'))
                self.assertEqual(first['pid'], second['pid'])
                self.assertEqual(second['paths'], ['输入 B', '输出 B'])
                self.assertEqual(second['sequence'], 2)
                with self.assertRaisesRegex(RuntimeError, 'exited'):
                    service.request('fail')
                service.process.wait(timeout=5)
                self.assertEqual(service.request('dispatch')['sequence'], 1)
                child = service.process
            finally:
                service.close()
            self.assertIsNotNone(child.poll())
            self.assertIsNone(service.process)
