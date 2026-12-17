# 航班服务

航班服务是航班运行管理项目中独立部署的服务。它保存有计划离港时间的航班实例、当前状态和状态变更记录。第一期使用恢复工作台的历史回放作为演练数据。

## 本地运行

从项目根目录执行。需要 Java 18 或以上、Maven，以及用于导入样例的 Python 3.11 和时区数据库。Windows 上 Python 缺少时区数据库时可安装 `tzdata`。

```powershell
mvn -f flight-service/pom.xml package
java -jar flight-service/target/flight-service-1.0.0.jar
```

服务默认监听 `127.0.0.1:8081`，使用 `flight-service/data/state.mv.db` 持久化数据。业务请求通过 HTTP Basic 认证，默认用户名为 `operator`。使用启动日志里的本地密码，或启动前通过 `SPRING_SECURITY_USER_PASSWORD` 提供密码。可通过 `FLIGHT_API_USER` 和 `FLIGHT_PORT` 修改用户名和端口。

## 导入广州样例并查询

另开终端执行以下命令，按提示输入服务密码。样例包含当天 384 班计划离港航班，其中 82 班落在停航窗口内。

```powershell
python flight-service/scripts/import-replay.py springboot-enterprise/reports/2025-05-24-zggg/replay-evidence.json
curl.exe --user operator "http://127.0.0.1:8081/api/v1/flight-instances?departureAirport=ZGGG&operatingDate=2025-05-24&size=10"
```

导入使用回放快照指纹和源记录编号。同一快照重复导入会复用实例，并保留其当前状态。同一批次和记录编号出现不同原始数据时，整个导入请求以 HTTP 409 回滚。

## 回填历史航班

跨批次归并使用 `sourceSystem` 和该来源提供的稳定 `externalFlightId`。历史 CSV 以「唯一序列号」作为外部标识。同一来源的回放快照和 CSV 使用相同的 `--source-system`，这样两份输入可以关联同一航班实例，并保留各自的来源记录。缺少稳定外部标识的记录按批次追溯。

以下命令从项目根目录执行，可将仓库的历史 CSV 和广州回放导入同一演练库。使用本机网关时，将 `--url http://127.0.0.1:8088` 加到导入命令。

```powershell
python flight-service/scripts/import-history.py src/server/public/flight.csv --source-system history
python flight-service/scripts/import-replay.py springboot-enterprise/reports/2025-05-24-zggg/replay-evidence.json --source-system history
```

历史 CSV 工具先检查整份文件，再每 500 条提交一次。每次请求独立提交，中断后可重复执行命令。相同外部标识的计划数据发生变化时，返回 HTTP 409，保留当前实例及其历史。

## 接口

| 请求 | 用途 |
| --- | --- |
| `GET /actuator/health` | 检查服务与数据库状态。 |
| `POST /api/v1/flight-instances/imports` | 接收 `sourceBatch` 和 1–1000 条 `flights`。 |
| `GET /api/v1/flight-instances` | 可按 `departureAirport`、`operatingDate`、`status` 筛选。分页参数为从零开始的 `page` 和 1–200 的 `size`。 |
| `GET /api/v1/flight-instances/{id}` | 查询实例及其当前版本。 |
| `GET /api/v1/flight-instances/{id}/sources` | 查询关联的批次和源记录编号。 |
| `PATCH /api/v1/flight-instances/{id}/status` | 用 `expectedVersion`、`status`、`reason` 更新状态。实例版本过期时返回 HTTP 409。 |
| `GET /api/v1/flight-instances/{id}/history` | 按版本返回状态变化、操作人、原因和时间。 |
| `GET /api/v1/flight-instances/{id}/recovery-history` | 查询演练离港时间变更和对应的方案版本。 |

恢复服务通过 `POST /api/v1/flight-instances/source-lookup` 批量核对来源编号和航班版本，通过 `POST /api/v1/flight-instances/recovery-applications` 提交整批演练调整。参见 [恢复方案应用](../springboot-enterprise/RECOVERY_APPLICATION.md)。

导入项包含 `sourceRecordId`、`flightNumber`、`departureAirport`、`arrivalAirport`、`scheduledDeparture`。计划离港时间带 UTC 偏移，运行日期取输入偏移下的日期，查询结果的计划时间以 UTC 返回。导入状态为 `SCHEDULED`。

写接口使用 `Content-Type: application/json`，并带 `X-Requested-With: XMLHttpRequest` 请求头。状态更新和历史写入在一个事务中完成。

## PostgreSQL 配置

为服务准备独立 PostgreSQL 数据库和账号，然后设置 `FLIGHT_DB_URL`（例如 `jdbc:postgresql://127.0.0.1:5432/flight_management`）、`FLIGHT_DB_USERNAME` 和 `FLIGHT_DB_PASSWORD`。Flyway 启动时创建表和索引。网关、运行角色授权和恢复方案应用的交付顺序见 [微服务实施计划](../springboot-enterprise/FLIGHT_MANAGEMENT_ROADMAP.md)。

在独立空库上运行集成测试时，设置 `FLIGHT_TEST_DB_URL`、`FLIGHT_TEST_DB_USERNAME`、`FLIGHT_TEST_DB_PASSWORD`，再执行 `mvn -f flight-service/pom.xml test`。默认测试使用内存 H2。
