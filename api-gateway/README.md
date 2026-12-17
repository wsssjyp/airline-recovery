# 航班系统本地网关

网关为航班服务和恢复工作台提供同一个本机入口。它为每个转发请求分配 `X-Request-Id`，并在响应中返回该编号。

## 启动

先按项目的运行说明启动恢复工作台和 [航班服务](../flight-service/README.md)。然后在网关目录启动 Go 进程。需要 Go 1.24 或以上。启用 OIDC 的配置见 [本机统一登录](../identity/README.md)。

```powershell
Set-Location api-gateway
go run .
```

浏览器打开 `http://127.0.0.1:8088/`。网关只监听本机回环地址。

| 路径 | 目标 |
| --- | --- |
| `/api/v1/flight-instances` 及其子路径 | 航班服务，默认 `127.0.0.1:8081`。 |
| `/__gateway/health` | 网关进程自身的存活检查。 |
| `/__gateway/ready` | 两个上游服务各有至少一个就绪实例时返回 HTTP 200，否则返回 HTTP 503。返回体包括各服务的就绪数和配置副本数。 |
| `/internal` 及其子路径 | 返回 HTTP 404。服务间通知走恢复服务直连地址。 |
| 其他路径 | 现有恢复工作台和前端资源，默认 `127.0.0.1:5000`。 |

通过 `AIRLINE_GATEWAY_PORT`、`AIRLINE_FLIGHT_UPSTREAM`、`AIRLINE_RECOVERY_UPSTREAM` 可以调整端口和上游地址。业务认证由各上游服务处理。航班查询和导入可使用与直接访问航班服务相同的凭据。

```powershell
curl.exe --user operator "http://127.0.0.1:8088/api/v1/flight-instances?departureAirport=ZGGG&operatingDate=2025-05-24"
```

上游地址支持用逗号分隔的 HTTP 地址列表。网关每秒通过 `/actuator/health/readiness` 检查实例，在就绪实例间轮询。某服务没有就绪实例时返回 HTTP 503。向实例转发时遇到连接错误且无法完成请求时返回 HTTP 502。参见[本机多副本与故障演练](../deploy/README.md)。

在网关目录执行 `go test ./...` 可检查路由、请求头、写请求来源和故障响应。

## 入口限流

查询和写请求使用独立的令牌桶。案例证据摘要和评估图链接是只读操作，使用查询额度。网关健康检查、页面和静态资源不消耗查询额度。

| 环境变量 | 默认值 |
| --- | --- |
| `AIRLINE_GATEWAY_READ_RATE` | 每秒 3,000 个查询 |
| `AIRLINE_GATEWAY_READ_BURST` | 允许瞬时 300 个查询 |
| `AIRLINE_GATEWAY_WRITE_RATE` | 每秒 8 个写请求 |
| `AIRLINE_GATEWAY_WRITE_BURST` | 允许瞬时 8 个写请求 |

计数范围是单个网关进程。额度耗尽时，网关直接返回 HTTP 429、`gateway_rate_limited` 和 `Retry-After: 1`。恢复服务另有数据库任务容量检查，返回 `analytics_queue_full` 时可通过 `GET /api/analytics/queue` 查询积压。
