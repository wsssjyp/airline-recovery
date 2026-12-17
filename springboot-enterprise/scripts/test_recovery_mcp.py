import copy
import unittest

from mcp import Client
from mcp.server.mcpserver.exceptions import ToolError

from recovery_mcp import CASE_PATH, JOB_PATH, RecoveryApi, build_server


CASE = '00000000-0000-4000-8000-000000000001'
DQN = '00000000-0000-4000-8000-000000000002'
FIFO = '00000000-0000-4000-8000-000000000003'
DQN_ARTIFACT = '00000000-0000-4000-8000-000000000004'
FIFO_ARTIFACT = '00000000-0000-4000-8000-000000000005'
OTHER = '00000000-0000-4000-8000-000000000006'


class FixtureApi(RecoveryApi):
    def __init__(self):
        super().__init__(5000)
        self.paths = []
        replay = {'id': CASE, 'airport': 'ZGGG', 'timezone': 'Asia/Shanghai', 'batchId': OTHER,
                  'start': '2025-05-24T08:00:00', 'end': '2025-05-24T11:00:00',
                  **{key: 'sha256' for key in ('flightSha256', 'weatherSha256', 'airportSha256', 'modelSha256')}}
        self.case = {'replay': replay, 'affected': 1, 'weatherSlots': 0, 'weatherReports': 0,
                     'reviews': [{'outcome': 'confirmed', 'jobId': FIFO, 'artifactVersion': FIFO_ARTIFACT,
                                  'reviewedAt': '2026-11-21T20:00:00+08:00', 'note': 'private', 'reviewer': 'private'}],
                     'candidates': [{'method': method, 'jobId': job, 'status': 'completed', 'version': 'v1',
                                     'artifactVersion': artifact, 'evidenceUrl': 'https://invalid.example/path'}
                                    for method, job, artifact in (('dqn', DQN, DQN_ARTIFACT), ('fifo', FIFO, FIFO_ARTIFACT))]}
        self.artifacts = {}
        for job, artifact in ((DQN, DQN_ARTIFACT), (FIFO, FIFO_ARTIFACT)):
            recovery_time = '2025-05-24T11:00:00' if job == FIFO else None
            self.artifacts[f'{CASE_PATH}/{CASE}/plans/{job}/{artifact}'] = {
                'valid': job == FIFO, 'validatorVersion': 'departure-closure-v1',
                'metrics': {'affected': 1, 'adjusted': int(job == FIFO)},
                'unassessedConstraints': ['机组'], 'generationMillis': 30,
                'issues': [] if job == FIFO else [{'code': 'missing_assignment'}],
                'flights': [{'flightId': 'f-1', 'flightNumber': 'CZ101', 'proposed': recovery_time}],
            }

    def read(self, path, subject):
        self.paths.append(path)
        if path == CASE_PATH:
            return [copy.deepcopy(self.case['replay'])]
        if path == f'{CASE_PATH}/{CASE}':
            return copy.deepcopy(self.case)
        if path == f'{JOB_PATH}/{DQN}':
            return {'status': 'completed', 'message': '计算完成', 'steps': [{'attempts': 2}]}
        if path in self.artifacts:
            return copy.deepcopy(self.artifacts[path])
        raise ToolError(f'{subject}不存在或尚不可读。')


class RecoveryMcpTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.api = FixtureApi()
        self.server = build_server(self.api)

    async def test_tools_scope_job_and_publish_version_evidence(self):
        async with Client(self.server) as client:
            tools = (await client.list_tools()).tools
            self.assertEqual({tool.name for tool in tools}, {'get_recovery_case', 'get_recovery_job_status',
                                                             'compare_recovery_plans'})
            self.assertTrue(all(tool.annotations.read_only_hint and not tool.annotations.destructive_hint for tool in tools))
            listed = await client.call_tool('get_recovery_case', {'limit': 1})
            self.assertEqual(listed.structured_content['cases'][0]['caseId'], CASE)
            case = await client.call_tool('get_recovery_case', {'case_id': CASE})
            self.assertEqual(case.structured_content['reviewStatus'], 'confirmed')
            self.assertNotIn('private', str(case.structured_content))
            status = await client.call_tool('get_recovery_job_status', {'case_id': CASE, 'job_id': DQN})
            self.assertEqual(status.structured_content['steps'][0]['attempts'], 2)
            self.assertTrue(status.structured_content['evidenceUrl'].endswith(DQN_ARTIFACT))
            wrong_job = await client.call_tool('get_recovery_job_status', {'case_id': CASE, 'job_id': OTHER})
            self.assertTrue(wrong_job.is_error)
            self.assertNotIn(f'{JOB_PATH}/{OTHER}', self.api.paths)
            invalid = await client.call_tool('get_recovery_case', {'case_id': 'wrong-id'})
            self.assertTrue(invalid.is_error)

    async def test_blocked_plan_keeps_its_metrics_and_exact_flight_results(self):
        self.api.case['replay']['departmentSha256'] = 'department-hash'
        self.api.artifacts[f'{CASE_PATH}/{CASE}/plans/{DQN}/{DQN_ARTIFACT}']['departmentAssessment'] = {
            'version': 'department-departure-window-v1', 'coverage': [],
            'conflicts': [{'flightId': 'f-1'}], 'violations': [{'flightId': 'f-1', 'department': 'crew'}],
        }
        async with Client(self.server) as client:
            case = await client.call_tool('get_recovery_case', {'case_id': CASE})
            self.assertTrue(case.structured_content['departmentInputs']['evidenceUrl'].endswith('/department-inputs'))
            result = await client.call_tool('compare_recovery_plans', {'case_id': CASE, 'flight_ref': ' cz101 '})
            comparison = result.structured_content
            self.assertFalse(result.is_error)
            self.assertEqual(comparison['availability'], 'complete')
            self.assertFalse(comparison['canCompareTotalShift'])
            self.assertEqual(comparison['plans'][0]['issueCounts'], {'missing_assignment': 1})
            self.assertEqual(comparison['plans'][0]['departmentAssessment']['conflicts'], 1)
            flights = comparison['flightQuery']['matches']
            self.assertEqual([flight['flightId'] for flight in flights], ['f-1', 'f-1'])
            self.assertIsNone(flights[0]['proposed'])
            self.assertEqual(flights[0]['violations'][0]['department'], 'crew')
            self.assertTrue(flights[1]['evidenceUrl'].endswith(FIFO_ARTIFACT))
            unknown = await client.call_tool('compare_recovery_plans', {'case_id': CASE, 'flight_ref': 'FAKE-9999'})
            self.assertEqual(unknown.structured_content['flightQuery']['status'], 'not_found')
            self.assertEqual(unknown.structured_content['flightQuery']['matches'], [])

    async def test_pending_and_missing_artifact_are_distinct(self):
        dqn_path = f'{CASE_PATH}/{CASE}/plans/{DQN}/{DQN_ARTIFACT}'
        self.api.artifacts.pop(dqn_path)
        fifo = self.api.case['candidates'][1]
        fifo.update(status='running', artifactVersion=None)
        async with Client(self.server) as client:
            partial = await client.call_tool('compare_recovery_plans', {'case_id': CASE, 'flight_ref': 'CZ101'})
            comparison = partial.structured_content
            self.assertEqual(comparison['availability'], 'partial')
            self.assertEqual([plan['availability'] for plan in comparison['plans']], ['unavailable', 'pending'])
            self.assertEqual(comparison['flightQuery']['status'], 'unavailable')
            self.assertNotIn(f'{CASE_PATH}/{CASE}/plans/{FIFO}/{FIFO_ARTIFACT}', self.api.paths)
            fifo.update(status='failed')
            failed = await client.call_tool('compare_recovery_plans', {'case_id': CASE})
            self.assertEqual(failed.structured_content['plans'][1]['availability'], 'failed')


if __name__ == '__main__':
    unittest.main()
