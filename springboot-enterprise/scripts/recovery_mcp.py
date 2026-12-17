"""Local MCP tools backed by the workbench's read-only Java APIs."""

from collections import Counter
from contextlib import closing
from http.client import HTTPConnection, HTTPException
import json
import os
from typing import Annotated, Any
from uuid import UUID

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field


CASE_PATH = '/api/recovery/cases'
JOB_PATH = '/api/analytics/jobs'
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)


class RecoveryApi:
    def __init__(self, port: int):
        self.port = port
        self.origin = f'http://127.0.0.1:{port}'

    def read(self, path: str, subject: str) -> Any:
        try:
            with closing(HTTPConnection('127.0.0.1', self.port, timeout=5)) as connection:
                connection.request('GET', path, headers={'Accept': 'application/json'})
                response = connection.getresponse()
                if response.status == 404:
                    raise ToolError(f'{subject}不存在或尚不可读。')
                if response.status != 200:
                    raise ToolError(f'读取{subject}失败（HTTP {response.status}）。')
                return json.load(response)
        except (OSError, HTTPException) as failure:
            raise ToolError(f'无法读取{subject}，请检查本地航班服务是否正在运行。') from failure
        except ValueError as failure:
            raise ToolError(f'{subject}返回了无效的 JSON。') from failure

    def case_url(self, case_id: UUID) -> str:
        return f'{self.origin}/?view=recovery&case={case_id}'

    def case_summary(self, replay: dict) -> dict:
        fields = ('batchId', 'airport', 'timezone', 'start', 'end', 'sourceCaseId', 'createdAt')
        case_id = UUID(replay['id'])
        summary = {'caseId': str(case_id), **{field: replay.get(field) for field in fields}, 'caseUrl': self.case_url(case_id)}
        if replay.get('minimumDepartureSpacingMinutes') is not None:
            summary['minimumDepartureSpacingMinutes'] = replay['minimumDepartureSpacingMinutes']
        return summary

    def candidate(self, case_id: UUID, candidate: dict) -> dict:
        job_id = UUID(candidate['jobId'])
        version = UUID(candidate['artifactVersion']) if candidate.get('artifactVersion') else None
        artifact_url = f'{self.origin}{CASE_PATH}/{case_id}/plans/{job_id}/{version}' if version else None
        fields = ('method', 'jobId', 'status', 'statusMessage', 'version', 'artifactVersion')
        return {**{key: candidate.get(key) for key in fields}, 'jobUrl': f'{self.origin}{JOB_PATH}/{job_id}',
                'evidenceUrl': artifact_url}


def build_server(api: RecoveryApi) -> MCPServer:
    server = MCPServer('airline-recovery', instructions=(
        '机场历史离港停航回放。先查询案例，再按案例查询任务和方案。引用版本化证据。'
        '只有全部方案的已评估校验均通过时，才可直接比较总调时。'))

    @server.tool(title='查询恢复案例', annotations=READ_ONLY)
    def get_recovery_case(
        case_id: Annotated[UUID | None, Field(description='案例 ID。省略时列出最近案例。')] = None,
        limit: Annotated[int, Field(ge=1, le=50, description='只在列举案例时生效。')] = 10,
    ) -> dict[str, Any]:
        """查询机场历史回放案例、固定输入及审核状态，或列出最近的案例。"""
        if case_id is None:
            replays = api.read(CASE_PATH, '恢复案例列表')
            return {'cases': [api.case_summary(replay) for replay in replays[:limit]]}

        case = api.read(f'{CASE_PATH}/{case_id}', '恢复案例')
        replay = case['replay']
        reviews = case['reviews']
        result = {
            **api.case_summary(replay),
            'affected': case['affected'],
            'weatherSlots': case['weatherSlots'],
            'weatherReports': case['weatherReports'],
            'inputUrl': f'{api.origin}{CASE_PATH}/{case_id}/input',
            'inputFingerprints': {key: replay[key] for key in ('flightSha256', 'weatherSha256', 'airportSha256',
                                                               'modelSha256')},
            'candidates': [api.candidate(case_id, candidate) for candidate in case['candidates']],
            'reviewStatus': 'confirmed' if any(review['outcome'] == 'confirmed' for review in reviews) else 'pending',
            'reviews': [{key: review[key] for key in ('outcome', 'jobId', 'artifactVersion', 'reviewedAt')} for review in reviews],
        }
        if replay.get('departmentSha256'):
            result['departmentInputs'] = {'sha256': replay['departmentSha256'],
                                          'evidenceUrl': f'{api.origin}{CASE_PATH}/{case_id}/department-inputs'}
        return result

    @server.tool(title='查询恢复任务状态', annotations=READ_ONLY)
    def get_recovery_job_status(case_id: UUID, job_id: UUID) -> dict[str, Any]:
        """查询指定案例的候选任务及阶段状态、尝试次数和错误代码。"""
        case = api.read(f'{CASE_PATH}/{case_id}', '恢复案例')
        candidate = next((item for item in case['candidates'] if UUID(item['jobId']) == job_id), None)
        if candidate is None:
            raise ToolError('该任务不属于所选案例，请使用查询案例返回的任务 ID。')
        job = api.read(f'{JOB_PATH}/{job_id}', '恢复任务')
        return {**api.candidate(case_id, candidate), 'caseId': str(case_id), 'status': job['status'],
                'statusMessage': job['message'], 'steps': job['steps']}

    @server.tool(title='读取恢复方案对比', annotations=READ_ONLY)
    def compare_recovery_plans(
        case_id: UUID,
        flight_ref: Annotated[str | None, Field(min_length=1, max_length=100,
                                               description='可选，精确查询航班号或航班记录编号。')] = None,
    ) -> dict[str, Any]:
        """读取各候选策略的版本化指标、校验状态及证据，可核对指定航班。"""
        reference = flight_ref.strip() if flight_ref is not None else None
        if reference == '':
            raise ToolError('航班号或航班记录编号不能为空。')

        case = api.read(f'{CASE_PATH}/{case_id}', '恢复案例')
        summaries = []
        matches = []
        for candidate in case['candidates']:
            plan = api.candidate(case_id, candidate)
            if plan['artifactVersion'] is None:
                plan['availability'] = 'failed' if plan['status'] == 'failed' else 'pending'
                summaries.append(plan)
                continue

            path = f"{CASE_PATH}/{case_id}/plans/{plan['jobId']}/{plan['artifactVersion']}"
            try:
                evaluation = api.read(path, '方案证据')
            except ToolError as failure:
                summaries.append({**plan, 'availability': 'unavailable', 'evidenceError': str(failure)})
                continue

            summary = {**plan, 'availability': 'available',
                       **{key: evaluation[key] for key in ('valid', 'validatorVersion', 'metrics',
                                                           'unassessedConstraints', 'generationMillis')},
                       'issueCounts': dict(Counter(issue['code'] for issue in evaluation['issues']))}
            if assessment := evaluation.get('departmentAssessment'):
                summary['departmentAssessment'] = {'version': assessment['version'], 'coverage': assessment['coverage'],
                                                   'conflicts': len(assessment['conflicts']),
                                                   'violations': len(assessment['violations'])}
                if capacity := assessment.get('capacity'):
                    summary['capacityAssessment'] = {
                        **{key: capacity[key] for key in ('source', 'version', 'provenance', 'assessedDepartures',
                                                        'outsideWindows', 'missingDeparture')},
                        'excessDepartures': sum(window['excess'] for window in capacity['windows']),
                    }
            summaries.append(summary)
            if reference is not None:
                for flight in evaluation['flights']:
                    keys = (flight['flightId'], flight.get('flightNumber'))
                    if any(key is not None and str(key).casefold() == reference.casefold() for key in keys):
                        match = {**flight, 'method': plan['method'], 'evidenceUrl': plan['evidenceUrl']}
                        if assessment:
                            for field in ('conflicts', 'violations'):
                                match[field] = [item for item in assessment[field] if item['flightId'] == flight['flightId']]
                        matches.append(match)

        ready = len(summaries) >= 2 and all(plan['availability'] == 'available' for plan in summaries)
        comparable = ready and all(plan['valid'] for plan in summaries)
        message = '候选方案的版本化证据尚未齐备。'
        if ready:
            message = '全部候选方案均通过已评估的校验。' if comparable else '至少一套方案被校验拦截。'
        comparison = {
            **api.case_summary(case['replay']), 'affected': case['affected'], 'plans': summaries,
            'availability': 'complete' if ready else 'partial', 'canCompareTotalShift': comparable,
            'comparisonMessage': message,
        }
        if reference is not None:
            status = 'unavailable'
            if matches:
                status = 'matched'
            elif any(plan['availability'] == 'available' for plan in summaries):
                status = 'not_found'
            comparison['flightQuery'] = {'reference': reference, 'status': status, 'matches': matches}
        return comparison

    return server


def main() -> None:
    try:
        port = int(os.environ.get('AIRLINE_MCP_BACKEND_PORT', '5000'))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise SystemExit('AIRLINE_MCP_BACKEND_PORT 须为 1–65535 之间的整数。') from None
    build_server(RecoveryApi(port)).run(transport='stdio')


if __name__ == '__main__':
    main()
