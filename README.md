# 航班运行管理与恢复演练系统

> **公开源码版** · 本仓库提供工作台、恢复服务、航班服务、网关、模型训练及推理代码、监控配置和汇总实验报告。原始航班与天气数据、逐班回放证据、模型权重、运行数据库和本地密钥未公开。完整回放需自行准备获授权的数据和模型。历史报告记录原实验条件，部分本地文件名仅供参考。
>
> 前端构建可运行 `npm ci` 和 `npm run build`。后端可运行 `mvn -f springboot-enterprise/pom.xml -DskipTests package`。使用开发环境或容器时请先设置 `DB_PASSWORD`、`APP_SECURITY_PASSWORD`。模型输入目录见 [analytics_worker.py](src/server/analytics_worker.py)，调度子项目保留[原许可声明](src/server/DQNGNNFlightRecovery/LICENSE)。

系统支持历史航班导入、航班状态管理、流量预测和停航恢复回放。恢复工作台可用广州白云（ZGGG）和深圳宝安（ZGSZ）的历史航班生成 DQN、FIFO 和三种启发式候选方案。用户可以按航班核对调时与积压、查看校验依据和版本化证据，并将人工确认的方案应用到独立演练航班库。

## 多策略工作台与监控

新建带轮转数据的案例时，系统在同一输入上运行 DQN、FIFO、最早轮转期限、最大传播损失、边际传播优先五种策略。工作台支持按策略查看积压曲线、逐航班对账、校验、审核和应用。历史案例重跑沿用原策略集合。每个新案例需要 5 个可用任务名额。DQN 进入通用池，四种规则进入基线池。

[本机监控指南](deploy/monitoring/README.md)提供 Prometheus 与 Grafana 安装、启动和排查步骤。查看[恢复工作台](http://127.0.0.1:5000/?view=recovery)和[监控看板](http://127.0.0.1:3000/d/airline-recovery)。

## 常驻推理与任务领取（2026-12-17）

通用执行器启动时预热 STGMAGNet，流量页与调度复用同一模型会话。任务在提交后唤醒执行器，PostgreSQL 多副本使用 LISTEN/NOTIFY，默认每 30 秒补查遗漏任务和过期租约。详见[运行配置、实测和复现脚本](springboot-enterprise/reports/recovery-2026-12-17/runtime/README.md)。

## 混合训练与公平调度（2026-12-17）

本阶段实验使用 fair-dqn-v4 和可行 FIFO，工作台补充本班延误 P95 与最大值。84 场配对实验中，DQN 合计延误比 FIFO 少 0.20%，场均 P95 多 0.35 分钟。边际传播优先规则的合计延误最低，但比 FIFO 多等超过半小时的架次更多。详见[实验结果、模型和复现步骤](springboot-enterprise/reports/recovery-2026-12-17/fairness/README.md)。

## 飞机轮转与延误传播（2026-12-17，前一阶段）

该阶段使用 rotation-dqn-v3 与可行 FIFO。根据同日同机尾的连续航段推算最早可用时间，工作台分别显示本班调时与预计后续航段延误。3 小时停航场景的合计延误下降 1.82%，但本班 P95 上升，6 小时停航场景合计延误也上升。保留两份候选供审核。见[实验记录和复现命令](springboot-enterprise/reports/recovery-2026-12-17/rotations/README.md)。

## 流量预测与动态容量（2026-12-16，前一阶段）

该阶段同时生成 FIFO 和 forecast-dqn-v2 候选，按相同的半小时估算配额和最小离港间隔校验。STGMAGNet 使用冻结权重。两套 Python 环境分开时，用环境变量 `AIRLINE_FORECAST_PYTHON` 指向安装 TensorFlow 的解释器。24 组历史演练中 FIFO 的场均 P95 延误更低。详见[实验报告、逐场结果与复现命令](springboot-enterprise/reports/recovery-2026-12-16/forecast-v2/README.md)。

## 动态机场图与候选调度（2026-12-16，前一阶段）

该阶段使用 candidate-dqn-v1。机场图按运行日构建，动作 0 等待、1 至 10 选择可行候选，部门窗口、配额及离港间隔参与决策。旧案例重跑使用快照里的原模型。广州、深圳样例均已完整安排，延误 P95 仍高于 FIFO。见[新策略的训练、对照与局限](springboot-enterprise/reports/recovery-2026-12-16/candidates/README.md)。

## 积压与推理更新（2026-12-16，前一阶段）

**新建案例**按停航开始时已知的离港与取消记录确定同日待恢复名单，包括停航前仍在等待的航班和停航窗口内新增的航班。按原输入重跑保留旧快照的筛选方式。下文历史验收的 82 班属于旧口径。新口径样例、常驻推理进程及实测数据见[恢复演练验证记录](springboot-enterprise/reports/recovery-2026-12-16/README.md)。

## 本机启动

以下命令在项目根目录的 Windows PowerShell 中执行。体验恢复工作台需要 Java 18 或以上、Maven、Node.js/npm 和 Python 3.11。启动独立航班服务与网关时另需 Go 1.24 或以上，PostgreSQL 多副本与 Keycloak 演练还需要 Docker Compose。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r src/server/requirements-analytics.txt
$env:AIRLINE_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path

npm ci
npm run build
mvn -f springboot-enterprise/pom.xml package
java -jar springboot-enterprise/target/platform-1.0.0.jar --spring.profiles.active=airline-local
```

打开[恢复工作台](http://127.0.0.1:5000/?view=recovery)，选择 **2025-05-24 08:00–11:00** 创建回放。表单按机场当地时间填写，可设置最小恢复离港间隔。候选方案生成后，可查看逐航班安排、审核结果及输入快照，也可加入机组、地服和恢复离港配额文件重跑。单机模式使用磁盘 H2，默认将数据库和模型产物保存在 `springboot-enterprise/data/analytics`。参见运行与排查（原实验文件）和[部门约束演练](springboot-enterprise/RECOVERY_DEPARTMENTS.md)。

要联调服务间流程，另开终端启动[独立航班服务](flight-service/README.md)和 [Go 网关](api-gateway/README.md)，再访问[统一入口](http://127.0.0.1:8088/?view=recovery)。导入样例后，按航班绑定配置重启恢复服务，再新建或重跑案例，即可演练人工审核、方案应用和回执查询。参见[方案应用与 Outbox 通知](springboot-enterprise/RECOVERY_APPLICATION.md)、[PostgreSQL 多副本部署](deploy/README.md)和 [Keycloak 登录与角色](identity/README.md)。

## 项目结构

| 目录 | 职责 |
| --- | --- |
| [`src/views`](src/views) | Vue 工作台，包含上传、预测、可视化和恢复回放。 |
| [`api-gateway`](api-gateway) | Go 网关，负责统一入口、OIDC 登录、独立读写限流和按就绪状态转发。 |
| [`flight-service`](flight-service) | Spring Boot 航班服务，管理航班实例、状态、变更历史、演练调整与 Outbox。 |
| [`springboot-enterprise`](springboot-enterprise) | Spring Boot 恢复服务，管理案例、输入快照、持久化任务、证据和审核。API 与执行器可分开扩容。 |
| [`src/server`](src/server) | Python 数据处理、STGMAGNet 流量预测和 DQN/GNN 恢复模型。 |
| [`deploy`](deploy) · [`identity`](identity) | PostgreSQL 演练环境、多副本配置及 Keycloak 域。 |

## 实施复盘与验收结果

已完成微服务路线图的 **14 项验收**，跑通航班导入、停航回放、候选方案校验、人工审核、应用到演练航班库和回执追踪。以下结果来自本机历史回放、故障注入和压力测试。参见[微服务实施路线图](springboot-enterprise/FLIGHT_MANAGEMENT_ROADMAP.md)。

### 航班数据与方案应用

| 遇到的问题 | 解决思路 | 实测结果 |
| --- | --- | --- |
| 同一时刻有多班离港，按时间匹配调度结果会误算未调整航班。跨批次导入也可能生成重复实例。 | 用批次内记录编号关联回放结果，用来源系统和稳定外部标识归并航班实例。单独记录无法匹配的调度条目。 | 同时刻两班的回归中，只调整目标航班，总数仍为 2。回填 11,297 条历史记录后，广州样例重复导入复用了全部 384 班，窗口内 82 班逐条对账一致。[逐航班回放](springboot-enterprise/reports/2025-05-24-zggg/README.md) · [航班服务验收](springboot-enterprise/FLIGHT_MANAGEMENT_ROADMAP.md) |
| 航班在建案与审核期间可能已变化，重复应用也可能反复写入历史。 | 建案时冻结输入和航班版本，审核绑定产物版本。应用时在事务内逐班核对版本，整批写入调整、变更历史和回执。 | 广州旧案例因一班状态变化在应用时返回 HTTP 409，新案例成功应用 82 班，重复应用返回同一回执。[方案应用](springboot-enterprise/RECOVERY_APPLICATION.md) |
| 航班库已提交后，原响应或通知可能丢失，事件可能重复或乱序到达。 | 航班服务在同一事务登记 Outbox 并持久化重试。恢复服务按事件 ID 去重，按航班版本更新调整视图。 | 模拟响应及通知中断后，航班服务重启并补发，恢复服务补齐回执，航班历史只记录一次调整。先收到新事件再收到旧事件时，调整视图保留较新版本。[可靠通知演练](springboot-enterprise/FLIGHT_MANAGEMENT_ROADMAP.md) |
| 查询、改班、审核和应用需要不同权限，操作也要能追溯。 | 通过 Keycloak 登录，由各服务校验访问令牌并按角色授权，审核、状态变更和应用请求保存登录身份。 | 查询员写入、操作员审核、审核员应用均被服务端拦截。审核与应用可追溯到两个不同的已认证主体。[登录与角色](identity/README.md) |

### 任务可靠性与故障处置

| 遇到的问题 | 解决思路 | 实测结果 |
| --- | --- | --- |
| 服务中断会丢失进程内的排队状态，同一停航重算也可能被重复受理。 | 把任务、输入和执行阶段存入数据库，用租约续期与接管恢复在途任务，对相同的停航重算使用幂等键和唯一约束。 | 中断演练沿用原任务 ID，计算尝试两次、发布一次。PostgreSQL 并发测试中，20 个同键提交只创建一个任务。H2 强制终止时发现默认延迟写入会影响最近提交，配置 `WRITE_DELAY=0` 后复测通过。[任务可靠性设计](springboot-enterprise/SYSTEM_DESIGN.md#java-任务可靠性改造) |
| 旧任务可能晚于新任务完成，逐个覆盖文件也会让调度表和评估图来自不同版本。 | 各次执行写入独立目录，产物齐备后事务性切换结果引用，按请求顺序保护最新版本。证据摘要引用已发布的版本。 | 乱序发布测试中，当前结果仍指向新版，两版均可查。摘要也验证了天气观测缺失、航班编号无法核实、方案证据读取失败的返回状态。[任务可靠性设计](springboot-enterprise/SYSTEM_DESIGN.md#java-任务可靠性改造) · [回放证据](springboot-enterprise/reports/2025-05-24-zggg/README.md) |
| 集中提交重跑会挤满队列，影响正常查询。 | 网关按读写分别限流，恢复服务在数据库事务内检查剩余队列容量。超限返回 HTTP 429 和重试时间。 | 持续提交 60 次，9 次确认受理、50 次收到队列限额响应、1 次响应中断。18 个确认受理的候选任务全部完成，队列归零。同期 16 并发查询成功 49,613 次，零错误。[负载对照](springboot-enterprise/reports/microservices-load-2026-11-23/README.md) |
| 实例退出、数据库停机或产物路径失效会影响查询和任务发布。 | 网关按就绪状态转发。执行器共用数据库和产物目录，在领任务和登记成功前检查存储。 | 停止一个航班实例时，14 次航班查询均成功。终止运行模型的恢复实例时，16 次案例查询均成功，另一实例约 **6 秒**接管原任务。数据库重启后应用在原进程重连。模拟目录失效时，恢复路由返回 HTTP 503，航班查询继续可用，目录恢复后原任务重试成功。[多副本故障演练](springboot-enterprise/reports/replicas-2026-11-23/README.md) |

### 模型校验与性能

| 遇到的问题 | 解决思路 | 实测结果 |
| --- | --- | --- |
| 原有回放集中于广州，模型输出也可能遗漏航班或违反离港约束。 | 将机场、时区、停航窗口和输入指纹固定在案例中。用同一批航班校验 DQN 与规则方案的覆盖、离港间隔和部门约束。 | 广州 82 班中 DQN 安排 72 班，规则方案覆盖 82 班。深圳 34 班中，DQN 有 31 条间隔违规和 1 班缺少安排，被校验拦截。规则方案按 2 分钟间隔安排并应用 34 班。[广州与深圳回放](springboot-enterprise/reports/multi-airport-2026-11-23/README.md) |
| 机组和地服允许窗口可能没有交集，安排也可能超出时段配额。 | 保存带来源和版本的部门快照，逐项校验，标记覆盖缺口，并阻止违规方案确认。 | 深圳合成样例中，部门窗口无交集，首窗配额 1 班却安排 2 班，确认返回 HTTP 409。修订输入后，规则方案可确认，DQN 仍被拦截。[部门约束演练](springboot-enterprise/reports/scaling-2026-11-23/README.md#部门约束) |
| 规则任务计算较快，却可能被 DQN 长任务堵在同一个队列。案例查询也有重复读取。 | 单独分配规则执行器，合并候选状态查询，并按产物版本缓存已发布的评估数据。 | 四案并发重跑时，最慢的规则方案就绪时间从 **82.17 秒降至 3.06 秒**。H2 对照中，32 并发查询吞吐从约 2,169 提高到 2,377 请求/秒。[恢复服务并发优化](springboot-enterprise/reports/concurrency-2026-11-22/README.md) |
| 拆分后出现查询性能下降和网关响应中断，需要量化各配置的差距。 | 复用同一套查询，分别对照直连、经网关、PostgreSQL 双副本，以及独立增加 API 或执行器。 | 32 并发下，H2 直连约 **2,386 请求/秒**，网关加 PostgreSQL 双副本约 **878 请求/秒**。同一 H2 实例加网关后平均吞吐低约 14.2%，复现了 6 次证据摘要响应中断。独立增加 API 副本使平均吞吐提高 10.4%。执行器由 1 增至 2 后，三案全部就绪时间从 81.11 秒降至 55.05 秒。[部署性能对照](springboot-enterprise/reports/microservices-load-2026-11-23/README.md) · [独立扩容](springboot-enterprise/reports/scaling-2026-11-23/README.md) |

### 上线前待验证事项

- **网关传输与端到端性能**。网关日志记录了复制上游响应体时连接关闭，根因仍待定位。端到端对照同时改变了数据库、网关和实例配置，现有数据用于评估整套部署的差距。
- **基础设施单点**。本机演练使用单网关、单 PostgreSQL 实例和共享目录，已验证应用接管、数据库重启重连及模拟存储故障，跨主机故障转移仍待验证。
- **真实部门约束**。部门联调用的是合成窗口和恢复离港配额。完整机组与地服排班、机场实际放行容量还需要真实数据验证。

## 测试

```powershell
npm run build
mvn -f springboot-enterprise/pom.xml test
mvn -f flight-service/pom.xml test
Push-Location api-gateway
go test ./...
Pop-Location
```

恢复服务的 PostgreSQL 集成测试使用 Testcontainers，需要启动 Docker。航班服务默认使用 H2 测试，可按其文档连接独立 PostgreSQL 测试库。参见[恢复服务接口与运行参数](springboot-enterprise/README.md)、[任务可靠性设计](springboot-enterprise/SYSTEM_DESIGN.md)和[只读 MCP 接入](springboot-enterprise/RECOVERY_MCP.md)。
