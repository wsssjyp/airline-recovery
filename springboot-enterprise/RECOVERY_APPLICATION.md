# 将已确认的恢复方案应用到演练航班

航班服务保存航班的当前版本和演练离港时间。恢复服务在建案或按原输入重跑时，保存受影响航班的实例 ID 和版本。人工确认绑定候选方案的产物版本。随后由单独的应用请求将整组离港安排提交给航班服务。

## 按机场建立回放

工作台的新建表单提供广州白云（ZGGG）和深圳宝安（ZGSZ）。`GET /api/recovery/airports` 返回可选机场、默认机场和 IANA 时区。机场清单位于恢复服务的 `airline.recovery` 配置。当前两机场的航班与天气样例均使用 `Asia/Shanghai` 的本地时间。扩充清单时，机场须存在于模型机场-天气映射中，输入数据的时间口径须与对应机场配置一致。

调用 `POST /api/recovery/cases` 时，`start` 和 `end` 使用机场当地时间，`timezone` 如提供，须和机场配置一致。原有仅传 `start` 与 `end` 的请求使用默认机场。示例为深圳的历史演练。

```json
{
  "airport": "ZGSZ",
  "timezone": "Asia/Shanghai",
  "start": "2025-05-24T08:00:00",
  "end": "2025-05-24T11:00:00",
  "minimumDepartureSpacingMinutes": 2
}
```

`minimumDepartureSpacingMinutes` 可选，取值为 1 至 60 的整数。填写后，规则方案按该间隔依次安排受影响航班。候选方案的校验会拦截间隔不足的恢复离港安排。该约束只衡量本案受影响航班之间的间隔，机场实际放行能力和其他运行约束仍在证据中标记为未评估。留空时沿用原有规则方案和校验口径。原输入重跑和部门回放继承原案例的机场、时区及间隔。

## 配置演练环境

准备独立演练数据库，启动 [航班服务](../flight-service/README.md)，并导入所选机场的回放快照。也可以使用带稳定外部标识的历史 CSV。

在启动恢复工作台的终端配置下列参数。

| 参数 | 用途 |
| --- | --- |
| `AIRLINE_FLIGHT_SERVICE_URL` | 航班服务地址，例如 `http://127.0.0.1:8081`。设置后，新案例和重跑案例会保存航班绑定。 |
| `AIRLINE_FLIGHT_SERVICE_USER` | 航班服务账号，默认为 `operator`。 |
| `AIRLINE_FLIGHT_SERVICE_PASSWORD` | 航班服务账号密码。 |
| `AIRLINE_FLIGHT_SOURCE_SYSTEM` | 可选。批次指纹下找不到记录时，按此来源下的稳定外部标识匹配。配置值与历史导入的 `--source-system` 一致。 |

已经保存的历史案例可从工作台选择「按原输入重跑」，用相同输入建立带航班版本的新案例。案例保存前会逐条核对航班号、起降机场和原计划离港时间。准备好 [本机网关](../api-gateway/README.md) 后，可用下列接口查询和应用。

| 请求 | 结果 |
| --- | --- |
| `GET /api/recovery/cases/{id}/flight-bindings` | 查询受影响航班的源记录编号、航班实例 ID 和建案时的版本。 |
| `POST /api/recovery/cases/{id}/application` | 通过恢复服务认证后，应用案例中已确认的方案，返回产物版本、航班数和应用时间。 |
| `GET /api/recovery/cases/{id}/application` | 查询应用回执。 |
| `GET /api/v1/flight-instances/{id}/recovery-history` | 通过航班服务认证后，查询调整前后离港时间、案例和产物版本。 |

先在恢复工作台确认通过校验的候选方案，再用恢复服务账号发送应用请求。示例中的案例 ID 取自本次重跑结果。

```powershell
curl.exe --user admin -X POST "http://127.0.0.1:8088/api/recovery/cases/<案例ID>/application"
```

航班服务在一个事务内执行版本检查、离港调整、历史和回执写入。若任一航班的版本或可调整状态发生变化，整批返回 HTTP 409。查询航班实例时，`scheduledDeparture` 仍表示历史计划，`recoveryDeparture` 表示演练调整后的离港时间。

同一应用请求可以重试。若航班服务已提交，恢复服务可用同一案例和方案命令取回原回执。新增方案时，先重跑案例取得新的航班版本，再重新审核。

## 可靠通知

航班服务在应用事务内登记 Outbox 记录。通知包含已提交的回执、每班演练离港时间和调整后的版本，案例 ID 同时用作事件 ID。恢复服务消费事件时在同一事务内登记事件、补齐回执并更新航班调整视图。晚到的旧版本仍可补齐所属案例的回执，航班视图保留较新版本。

要启用通知，在两个服务的启动环境设置相同的随机密钥 `AIRLINE_RECOVERY_EVENTS_TOKEN`，并在航班服务环境设置 `FLIGHT_RECOVERY_EVENTS_URL` 为恢复服务直连地址，例如 `http://127.0.0.1:5000`。服务通过内部接口发送 HTTP 通知。演练库升级时，已有的应用回执也会登记到 Outbox。

- `GET /api/recovery/flight-adjustments/{flightId}` 返回恢复服务已同步的最新演练离港时间及版本。
- 发送失败后，Outbox 保留原事件并延迟重试，最长重试间隔为 60 秒。发送进程中断后，新进程可以领取租约已过期的事件。
- 查询航班库中的 `flight_recovery_outbox` 可按案例核对 `attempts`、`next_attempt`、`last_error` 和 `delivered_at`。恢复库的 `recovery_application_event` 按事件 ID 留存消费记录。
