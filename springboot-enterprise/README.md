# 恢复服务

恢复服务用 Spring Boot 3.4.4 提供恢复工作台与 API，通过 Python 子进程运行数据预处理、STGMAGNet 流量预测和 DQN/GNN 恢复模型。服务持久化任务与执行租约，并为历史回放冻结输入、保存候选方案证据和人工审核记录。航班实例和演练调整由[独立航班服务](../flight-service/README.md)管理。

## 运行与配置

[监控配置](../deploy/monitoring/README.md)列出了独立采集账号、Prometheus 告警和 Grafana 看板的启动方法。

从[项目根目录的启动说明](../README.md#本机启动)构建 Vue、准备 Python 环境并打包 JAR。已完成准备时，可在项目根目录运行以下命令。

```powershell
java -jar springboot-enterprise/target/platform-1.0.0.jar --spring.profiles.active=airline-local
curl.exe http://127.0.0.1:5000/actuator/health/readiness
```

| 配置 | 用途 |
| --- | --- |
| `airline-local` | 监听 `127.0.0.1:5000`，用磁盘 H2 保存任务与案例，并提供已构建的 Vue 页面。 |
| `airline-local,airline-replica` | 使用 PostgreSQL 和共享产物目录。按[多副本部署说明](../deploy/README.md)配置数据库凭据和存储标识。 |
| `dev` | 默认开发配置，端口为 8080，可通过 `DB_URL`、`DB_USERNAME`、`DB_PASSWORD` 配置开发用 PostgreSQL。 |

`AIRLINE_DATA_ROOT` 可调整数据目录，默认从项目根目录使用 `springboot-enterprise/data/analytics`。`AIRLINE_WORKERS` 和 `AIRLINE_BASELINE_WORKERS` 分别控制通用与规则基线执行器数量，默认各为 1。`AIRLINE_WORKERS=0` 暂停全部任务领取，可用于独立扩容 API。待完成阶段上限 `AIRLINE_MAX_PENDING_STEPS` 默认为 128。

每个通用工作进程在启动时预热 STGMAGNet。如 TensorFlow 单独安装，设置 `AIRLINE_FORECAST_PYTHON` 为对应解释器路径。H2 使用本机提交回调，PostgreSQL 每个执行实例另外使用一条常驻监听连接。补查周期 `AIRLINE_RECONCILIATION_INTERVAL` 默认 PT30S，旧环境显式指定的 `AIRLINE_POLL_INTERVAL` 仍会生效。详见[常驻推理及任务唤醒说明](reports/recovery-2026-12-17/runtime/README.md)。

本机 Basic 认证凭据可用 `APP_SECURITY_USERNAME` 和 `APP_SECURITY_PASSWORD` 设置。跨服务统一登录与角色配置见 [Keycloak 登录说明](../identity/README.md)。

## 工作台 API

| 请求 | 用途 |
| --- | --- |
| `GET /api/recovery/airports` | 查询默认机场、可选机场和当地时区。 |
| `POST /api/recovery/cases` | 新建历史停航回放，保存停航窗口及可选的最小恢复离港间隔。 |
| `GET /api/recovery/cases/{id}` | 查询案例、候选任务、版本化证据链接及审核状态。 |
| `POST /api/recovery/cases/{id}/replay` | 用冻结的原输入按原策略集合重新生成候选方案。 |
| `POST /api/recovery/cases/{id}/department-replay` | 用机组、地服或恢复离港配额数据创建派生回放。 |
| `POST /api/recovery/cases/{id}/reviews` | 记录人工确认或驳回。存在校验问题的方案无法确认。 |
| `POST /api/recovery/cases/{id}/application` | 将已确认方案应用到绑定的独立演练航班库。 |
| `GET /api/analytics/jobs/{id}` · `GET /api/analytics/queue` | 查看任务阶段、尝试次数以及全局积压。 |

恢复 API 实例和后台执行器共享数据库与产物目录。后台实例在任务租约到期后可以接管未完成阶段。应用方案时，航班服务在同一事务中核对版本、写入调整与历史并登记 Outbox，恢复服务按事件 ID 去重。参见[方案应用](RECOVERY_APPLICATION.md)和[任务可靠性设计](SYSTEM_DESIGN.md#java-任务可靠性改造)。

OpenAPI 可从当前服务的 `/v3/api-docs` 获取，在 `/swagger-ui.html` 浏览。流量预测、态势推演和恢复方案的独立演示接口也可从该文档查看。

## 测试与资料

在项目根目录运行 `mvn -f springboot-enterprise/pom.xml test`。PostgreSQL 集成测试通过 Testcontainers 启动数据库，Docker 不可用时跳过该组测试。

- [机组、地服与容量约束](RECOVERY_DEPARTMENTS.md)
- [只读 MCP 查询](RECOVERY_MCP.md)
- [微服务路线图和验收记录](FLIGHT_MANAGEMENT_ROADMAP.md)
- [广州停航回放样例](reports/2025-05-24-zggg/README.md) · [广州与深圳对照](reports/multi-airport-2026-11-23/README.md)
