# 本机多副本与故障演练

从项目根目录运行。需要 Docker Compose、Java 18、Maven、Go 1.24 或以上，以及已装好模型依赖的 Python。航班服务与恢复服务各运行两个实例。两个服务分别使用自己的 PostgreSQL 数据库和账号，恢复实例还使用同一个产物目录。

## 启动

在同一个 PowerShell 7 终端配置 PostgreSQL。首次启动时创建两个数据库。以后启动同一卷时使用原密码。

```powershell
$env:AIRLINE_POSTGRES_PASSWORD = Read-Host -MaskInput "PostgreSQL 管理密码"
$env:AIRLINE_FLIGHT_DB_PASSWORD = Read-Host -MaskInput "航班库密码"
$env:AIRLINE_RECOVERY_DB_PASSWORD = Read-Host -MaskInput "恢复库密码"
docker compose -p airline-replicas -f deploy/compose.yaml up -d --wait

$env:FLIGHT_DB_URL = "jdbc:postgresql://127.0.0.1:55432/flight"
$env:FLIGHT_DB_USERNAME = "flight"
$env:FLIGHT_DB_PASSWORD = $env:AIRLINE_FLIGHT_DB_PASSWORD
$env:DB_URL = "jdbc:postgresql://127.0.0.1:55432/recovery"
$env:DB_USERNAME = "recovery"
$env:DB_PASSWORD = $env:AIRLINE_RECOVERY_DB_PASSWORD
$env:SPRING_SECURITY_USER_PASSWORD = Read-Host -MaskInput "航班接口演练密码"

$env:AIRLINE_PROJECT_ROOT = (Get-Location).Path
$env:AIRLINE_DATA_ROOT = Join-Path $env:LOCALAPPDATA "airline-replica-artifacts"
$env:AIRLINE_SHARED_STORAGE_ID = "airline-replicas-local"
New-Item -ItemType Directory -Force $env:AIRLINE_DATA_ROOT | Out-Null
Set-Content -LiteralPath (Join-Path $env:AIRLINE_DATA_ROOT ".airline-storage-id") -Value $env:AIRLINE_SHARED_STORAGE_ID -Encoding ascii
```

若设置了 `AIRLINE_POSTGRES_PORT`，同步修改两个 JDBC 地址。按项目运行方式（原实验文件）准备 Vue 构建产物和 `AIRLINE_PYTHON`。只在确认共享目录已挂载后写入标识文件，避免把实例的本地目录误当作共享存储。

```powershell
mvn -f flight-service/pom.xml package
mvn -f springboot-enterprise/pom.xml package

$apps = @()
foreach ($port in 8081, 8082) {
    $apps += Start-Process java -WindowStyle Hidden -PassThru -ArgumentList "-jar", "flight-service/target/flight-service-1.0.0.jar", "--server.port=$port"
}
foreach ($port in 5000, 5001) {
    $apps += Start-Process java -WindowStyle Hidden -PassThru -ArgumentList "-jar", "springboot-enterprise/target/platform-1.0.0.jar", "--spring.profiles.active=airline-local,airline-replica", "--server.port=$port"
}

$env:AIRLINE_FLIGHT_UPSTREAM = "http://127.0.0.1:8081,http://127.0.0.1:8082"
$env:AIRLINE_RECOVERY_UPSTREAM = "http://127.0.0.1:5000,http://127.0.0.1:5001"
Push-Location api-gateway
go run .
Pop-Location
```

另开终端访问 `http://127.0.0.1:8088/`，用 `curl.exe -i http://127.0.0.1:8088/__gateway/ready` 查看各服务的就绪副本数。启动后等待 `flight.ready` 与 `recovery.ready` 都达到 2。恢复服务的副本启动配置使用共享 PostgreSQL 和产物目录。各副本需使用同一版本的模型、静态数据和代码。需要登录和角色授权时，为所有副本及网关配置相同的 [Keycloak 认证参数](../identity/README.md)。

联调方案应用和事件通知时，按[恢复方案应用](../springboot-enterprise/RECOVERY_APPLICATION.md)设置两个服务间地址。若地址指向单个实例，服务间调用依赖该实例。通知发送失败时由 Outbox 保留事件并重试。

## 探针与故障演练

| 检查 | 行为 |
| --- | --- |
| 各服务的 `/actuator/health/liveness` | 确认应用仍在运行。 |
| 各服务的 `/actuator/health/readiness` | 校验数据库连接。恢复服务另外校验共享目录的标识，并试写临时文件。 |
| 网关的 `/__gateway/health` 和 `/__gateway/ready` | 分别报告网关进程存活和各上游可用副本数。两个服务都至少有一个就绪副本时，网关就绪接口返回 HTTP 200。 |

网关每秒检查上游，在就绪副本间轮询。上游在返回响应前发生连接错误时，无请求体的 GET 和 HEAD 可以改投另一就绪副本。写请求由调用方按对应接口的幂等约定处理。某服务的就绪副本为零时，其业务路由返回 HTTP 503。

共享目录标识失效时，恢复执行器暂停领取新任务，并在已经开始的计算登记成功前再检查一次。租约到期后，执行器可在正确目录恢复时重新领取任务。

1. 退出一个航班实例，确认航班查询继续成功。重新启动同一实例，等待其重新加入网关。
2. 提交广州 2025-05-24 08:00–11:00 的停航回放，记录案例和 DQN 任务 ID。在 Python 执行过程中结束持有任务的恢复实例及子进程。轮询原任务 ID，检查另一实例在租约到期后接管，读取已发布的候选方案。重启原实例后，直接从两个实例取得同一产物版本进行比对。
3. 用 `docker compose -p airline-replicas -f deploy/compose.yaml stop postgres` 暂停当前演练库。确认网关就绪和两个业务路由返回 HTTP 503。把命令末尾改为 `start postgres` 恢复数据库，验证应用进程可重新连接并读取原记录。
4. 在演练产物目录中临时移走 `.airline-storage-id`，模拟共享目录未挂载或挂载错误。确认恢复路由返回 HTTP 503，航班查询仍成功。恢复文件后，比对先前产物。

网关、数据库容器和共享目录都运行在同一台机器上。数据库停止后需要启动原实例，目录故障演练验证应用识别与恢复挂载。网关的浏览器登录会话保存在网关进程内。演练结束后可在原终端用 `$apps | Stop-Process` 停止这次启动的应用，再用 Compose 的 `stop postgres` 保留演练数据库。

## 分开扩容 API 与执行器

恢复实例使用同一个 JAR、恢复数据库和产物目录。按下表设置启动变量，为每个进程分配独立端口。

| 实例用途 | 启动设置 | 网关上游 |
| --- | --- | --- |
| 接收查询和任务提交 | `AIRLINE_WORKERS=0`、`AIRLINE_BASELINE_WORKERS=0` | 将实例地址加入 `AIRLINE_RECOVERY_UPSTREAM`。 |
| 执行后台任务 | `AIRLINE_WORKERS=1`、`AIRLINE_BASELINE_WORKERS=1` | 直接访问该实例的健康检查及指标端口。 |

例如将 5000、5001 用于 API，将 5010、5011 用于执行器。两个角色都沿用 `airline-local,airline-replica` 及相同的数据库、目录和模型版本配置。增加 API 实例后，更新网关地址列表并重启网关。增加执行器时，启动新的后台实例即可从共享队列领取任务。

- 查询扩容对照使用相同的请求和并发量，记录吞吐、P95/P99、错误数与宿主机 CPU。压测期间固定执行器数量。
- 执行器扩容前后固定 API 实例数量和提交量。通过 `/api/analytics/queue` 观察未完成阶段数，通过各执行器的 `/actuator/prometheus` 按 `pool` 比对 `airline_analytics_queue_wait_seconds` 计数与总时长。两者结合用于区分查询拥塞和模型排队。采样的 CPU、内存和排队时间受本机共用资源影响。
