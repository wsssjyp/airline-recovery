# 航班恢复工作台的 MCP 接入

本机 MCP 客户端通过标准输入输出（stdio）启动 `recovery_mcp.py`。工具从同一台机器上的 Spring Boot 工作台读取案例和版本化结果，指标沿用 Java 校验与统计口径。[MCP Python SDK](https://py.sdk.modelcontextprotocol.io/)

## 注册本机工具

按项目启动说明（原实验文件）运行 `airline-local` 配置，默认端口为 5000。在项目根目录为 MCP 准备独立 Python 环境。

```powershell
python -m venv springboot-enterprise/.venv-mcp
.\springboot-enterprise\.venv-mcp\Scripts\python.exe -m pip install -r springboot-enterprise/scripts/requirements-mcp.txt
```

在支持 stdio 的客户端注册以下启动配置。切换项目位置时，改用实际的绝对路径。工作台端口有变更时，通过客户端环境变量 `AIRLINE_MCP_BACKEND_PORT` 指定端口。

```json
{
  "mcpServers": {
    "airline-recovery": {
      "command": "/path/to/airline-recovery/springboot-enterprise/.venv-mcp/Scripts/python.exe",
      "args": ["/path/to/airline-recovery/springboot-enterprise/scripts/recovery_mcp.py"]
    }
  }
}
```

## 查询顺序

| 工具 | 入参 | 返回 |
| --- | --- | --- |
| `get_recovery_case` | 可选 `case_id`，列举时可传 `limit`（1–50） | 最近案例，或指定案例的机场、时区、窗口、已填写的最小离港间隔、批次、输入指纹、候选任务及审核状态 |
| `get_recovery_job_status` | `case_id`、`job_id` | 案例所属任务的状态、阶段、尝试次数、错误代码及可用的产物版本 |
| `compare_recovery_plans` | `case_id`、可选 `flight_ref` | 两套候选方案的指标、校验、未评估约束、版本证据及指定航班的原计划和方案时间 |

航班按航班号或记录编号精确查询。`availability` 和各方案的状态会区分任务等待、任务失败、证据不可读和证据可用。`canCompareTotalShift` 仅在两套方案均有版本证据且通过离港校验时为真。`flightQuery.status` 分别标记已匹配、当前方案明细中未找到、证据暂不可用。案例查询包含审核状态和关联版本，审核内容可在工作台查看。

部门演练的案例查询还会返回部门快照指纹与证据链接。方案对比返回两部门的覆盖统计、冲突数及违规数。带 `flight_ref` 查询时，匹配的航班还包含对应的违规和冲突窗口。[部门窗口演练](RECOVERY_DEPARTMENTS.md)

## 广州样例验证

载入此前的回放数据后，依次调用 `get_recovery_case` 和 `compare_recovery_plans`，传入案例 `884733da-9332-4cb9-9461-8dd22156ec54`。对账用 `flight_ref=114928452`。结果显示受影响 82 班、DQN 安排 72 班、规则基线安排 82 班。该航班的 DQN 安排为空，规则基线的离港时间为 11:05。两条结果各自指向其方案版本。[历史样例回放报告](reports/2025-05-24-zggg/README.md)

通过 stdio 实测了 `2026-07-28` 和 `2025-11-25` 两个协议版本。使用广州案例核对了任务状态、方案指标和证据链接，并验证了虚构航班、其他案例的任务 ID 及不存在的案例。

在同一环境运行回归测试。

```powershell
.\springboot-enterprise\.venv-mcp\Scripts\python.exe -m unittest discover -s springboot-enterprise/scripts -p test_recovery_mcp.py -v
```
