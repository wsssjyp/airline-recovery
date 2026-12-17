# 航班智能恢复系统设计文档

下一阶段的实施顺序和验收标准见 [航班异常恢复辅助工作台改造计划](RECOVERY_ROADMAP.md)。

## Java 任务可靠性改造

这一节对应 Vue 上传页和停航重算使用的真实模型链路。Spring Boot 管理数据批次、任务状态和结果版本，Python 执行原有预测和恢复模型。

| 发现项目不足 | 如何改进 | 改进效果 |
|---|---|---|
| 任务在 Java 进程内排队，状态文件只记录进度。终止服务后缺少恢复需要的执行参数。 | 用 Flyway 新增任务和阶段表。持久化输入批次、模型版本和调度时段。worker 短事务领取阶段，通过租约续期确认占有。失联后，下一个 worker 接管过期阶段。 | 实际中断对照中，旧版重启后原任务停在 `interrupted`。新版沿用原任务 ID 完成恢复。计算执行 2 次，发布执行 1 次，生成 72 条调度记录、积压数据和评估图。 |
| 同样的停航时段被多次提交时，每次都创建任务。 | 用数据批次、机场、规范化起止时间和模型版本计算幂等键。数据库唯一约束保证并发提交只产生一条任务记录。 | PostgreSQL 并发测试验证 20 个同键提交只创建 1 个任务。端到端演示中，20 次重复 HTTP 请求返回同一个任务 ID。 |
| 计算结果逐个覆盖。多 worker 下，晚完成的旧任务还可能盖过新结果。 | 每次执行尝试写入独立目录。结果文件齐全后，在同一事务提交阶段完成状态和整组结果的引用。按请求顺序限制旧版本覆盖，带版本的链接可固定读取同一组文件。 | PostgreSQL 测试让新版先发布、旧版后完成，当前指针仍指向新版，两版结果均可追溯。实际恢复演示中，数据库只保留 1 个当前发布版本。 |
| 原来需要对照多份日志才能区分排队、执行和重试。 | 通过 Actuator 和 Micrometer 记录 HTTP 耗时、阶段就绪后的排队耗时、执行耗时和重试次数。任务查询同时返回每个阶段的状态和错误码。 | PostgreSQL 本地演示中，从终止服务到原任务完成用时 84.44 秒，包含服务启动和真实模型执行。20 次重复提交以 8 个客户端线程发起，HTTP 往返 p95 为 231.33 毫秒。这是一轮本机实测。 |

### 关键设计

- 上传同步校验并预处理文件，以便沿用已有上传接口的成功和错误反馈。预处理通过后，数据批次切换与后台任务创建在同一事务提交。预测、按日恢复和发布分别持久化。独立日期的任务可以继续执行，失败阶段的发布会显示为 `skipped`。
- worker 通过 `FOR UPDATE SKIP LOCKED` 领取可运行的阶段。Python 在事务外执行。默认租约 15 秒，运行中定期续期。异常默认最多执行 3 次，失败原因和各次日志可按任务 ID 查询。
- 阶段完成依赖当前租约令牌。旧进程即使继续计算，也只能写入原尝试目录。执行可以重试，结果发布通过数据库事务和版本检查保证幂等。批次文件和模型产物在磁盘，多个 worker 使用同一数据库时也需访问同一数据目录。
- `GET /api/analytics/jobs/{id}` 返回任务与阶段状态。 `GET /api/analytics/results/{date}` 返回同一版本的调度表、积压 JSON 和评估图链接。每个链接都固定到具体任务。

### 复现与验证

先按项目根目录的 运行方式.txt（原实验文件） 准备 Python 环境。在项目根目录运行下列命令。Maven 测试用 Testcontainers 启动 PostgreSQL 16，需要 Docker 正在运行。

```powershell
mvn -f springboot-enterprise/pom.xml package
python -u springboot-enterprise/scripts/restart-demo.py
```

演示脚本在临时目录运行真实 DQN/GNN 停航重算，等到模型进程启动后强制终止它和 Java，再用同一数据目录重启。脚本验证原任务 ID、计算和发布次数、三份结果、重复提交和 Prometheus 指标，并打印日志目录。默认使用磁盘 H2。如需在 PostgreSQL 上复现，为一个空的演示数据库配置 `DB_URL`、`DB_USERNAME`、`DB_PASSWORD`，并传入 `--profile dev`。如果保留了改造前的 JAR，可用 `--jar <旧版JAR路径> --expect-legacy-interruption` 复现实验对照。

本地 H2 的演示还发现，领取任务后立即强制终止可能使最近一次提交赶不上默认的延迟写入。改用 `WRITE_DELAY=0` 后重跑，原任务在 70.88 秒内恢复，仍是计算尝试 2 次、发布 1 次。[H2 WRITE_DELAY 文档](https://h2database.com/html/commands.html#set_write_delay)

PostgreSQL 测试覆盖并发提交、跳过已锁定的任务、租约过期后的接管、旧版本保护、有限重试、批次事务回滚。对应的指标可在已认证的 `/actuator/prometheus` 查看。演示脚本同时将抓取的指标保存在临时目录。

## 1. 系统概述

本系统基于中国南方航空竞赛主题"基于多源数据的航班态势推演与智能恢复"设计，是一个完整的航班运营管理和智能恢复平台。

### 1.1 核心目标
- **流量预测**：24小时航班流量预测
- **态势推演**：航班运行状态仿真推演
- **智能恢复**：飞机-机组-旅客协同优化恢复

### 1.2 技术架构
- **语言**: Java 18+
- **框架**: Spring Boot 3.4.4
- **数据库**: PostgreSQL
- **API文档**: OpenAPI 3.0 (Swagger)
- **部署**: Docker Compose

---

## 2. 模块设计

### 2.1 航班流量预测模块 (FlowPredictionService)

**功能**：基于天气预报和历史数据的24小时航班流量预测

#### 核心方法
| 方法 | 说明 |
|------|------|
| `predictAirportFlow()` | 预测指定机场的流量 |
| `batchPredictFlow()` | 批量预测多个机场的流量 |
| `predict24HourFlow()` | 获取24小时分小时的流量预测 |
| `getFlowAlertLevel()` | 获取流量预警等级 |

#### 输出数据结构 (FlowPredictionResult)
```java
{
    "airportCode": "PEK",
    "forecastTime": "2025-05-25T08:00:00",
    "predictedDepartures": 45,
    "predictedArrivals": 42,
    "predictedTotalFlow": 87,
    "weatherSeverity": 2,      // 1-5，天气影响等级
    "capacityUtilization": 0.75, // 容量利用率
    "delayRate": 0.15,           // 延误率
    "remark": "Normal flow with slight weather impact"
}
```

#### API端点
- `GET /api/v1/flow-prediction/{airportCode}` - 预测机场流量
- `POST /api/v1/flow-prediction/batch` - 批量预测
- `GET /api/v1/flow-prediction/{airportCode}/24-hour` - 24小时预测
- `GET /api/v1/flow-prediction/alert-level` - 预警等级

---

### 2.2 航班态势推演模块 (FlightStatusSimulationService)

**功能**：推演不同场景下的航班运行状态演变

#### 支持场景
| 场景 | 说明 |
|------|------|
| NORMAL | 正常运行 |
| WEATHER_IMPACT | 恶劣天气影响 |
| ATC_RESTRICTION | 空中管制限制 |
| EMERGENCY_STOP | 突发停止起降 |
| MASS_CANCELLATION | 大面积取消 |

#### 核心方法
| 方法 | 说明 |
|------|------|
| `simulateFlight()` | 推演单个航班的运行状态 |
| `simulateFlightByScenario()` | 推演航班在特定场景下的状态 |
| `batchSimulateFlights()` | 批量推演 |
| `simulateRoute()` | 推演特定航线的运行态势 |
| `simulateTimeRange()` | 推演时间段的所有航班态势 |
| `getAvailableScenarios()` | 获取支持的场景列表 |

#### 输出数据结构 (FlightStatusSimulationResult)
```java
{
    "flightNumber": "CA123",
    "simulationTime": "2025-05-25T07:00:00",
    "scheduledDeparture": "2025-05-25T09:00:00",
    "simulatedDeparture": "2025-05-25T09:30:00",
    "scheduledArrival": "2025-05-25T12:00:00",
    "simulatedArrival": "2025-05-25T12:30:00",
    "delayMinutes": 30,
    "status": 1,                 // 0-正常, 1-延误, 2-取消
    "currentLocation": "Gate A10",
    "scenario": "WEATHER_IMPACT",
    "impactFactors": "Thunderstorm, visibility low",
    "confidence": 0.85           // 推演信度
}
```

#### API端点
- `GET /api/v1/flight-simulation/{flightNumber}` - 推演单个航班
- `GET /api/v1/flight-simulation/{flightNumber}/scenario` - 推演特定场景
- `POST /api/v1/flight-simulation/batch` - 批量推演
- `GET /api/v1/flight-simulation/route` - 推演航线态势
- `GET /api/v1/flight-simulation/time-range` - 推演时间段
- `GET /api/v1/flight-simulation/scenarios` - 获取场景列表

---

### 2.3 航班智能恢复模块 (FlightRecoveryService)

**功能**：基于流量预测和态势推演，实现飞机-机组-旅客协同优化恢复

#### 恢复策略类型
| 类型 | 说明 |
|------|------|
| 1 | 机型调整 |
| 2 | 航班合并 |
| 3 | 机组调整 |
| 4 | 旅客转接 |
| 5 | 航班取消 |

#### 核心方法
| 方法 | 说明 |
|------|------|
| `generateRecoveryPlans()` | 生成多个恢复方案 |
| `generateOptimalPlan()` | 生成最优恢复方案 |
| `batchGeneratePlans()` | 批量生成恢复方案 |
| `evaluateRecoveryFeasibility()` | 评估方案可行性 |
| `calculateComprehensiveCost()` | 计算综合成本 |
| `executeRecoveryPlan()` | 执行恢复方案 |
| `getRecoveryConstraints()` | 获取约束条件 |

#### 恢复约束条件
- 飞机维修计划限制
- 机组工作时间限制（飞行时间不超过8小时）
- 机组值班时间限制（24小时内不超过14小时）
- 旅客转接中转时间最少30分钟
- 优先级旅客（老弱病残孕）优先处理
- 同航空公司联程优先保证
- 可用替代机型和机组资源限制
- 目的地机场接收能力限制

#### 输出数据结构 (FlightRecoveryPlan)
```java
{
    "originalFlightNumber": "CA123",
    "recoveryPlanId": "CA123-PLAN-1",
    "planType": 1,               // 恢复策略类型
    "alternativeAircraftType": "B777",
    "affectedPassengers": 250,
    "passengersToReroute": 0,
    "recoveryTimeMinutes": 90,
    "recoveryCost": 15000.0,     // 运营成本
    "passengerImpactScore": 30.0, // 旅客影响评分
    "overallScore": 85.0         // 综合评分
}
```

#### 成本计算公式
```
综合成本 = 运营成本 + 旅客赔偿 + 旅客质量损失
        = operatingCost + (passengersToReroute × 200) + (impactScore × 100)
```

#### API端点
- `GET /api/v1/flight-recovery/{flightNumber}/plans` - 生成恢复方案
- `GET /api/v1/flight-recovery/{flightNumber}/optimal-plan` - 生成最优方案
- `POST /api/v1/flight-recovery/batch-plans` - 批量生成
- `POST /api/v1/flight-recovery/evaluate` - 评估可行性
- `POST /api/v1/flight-recovery/calculate-cost` - 计算成本
- `POST /api/v1/flight-recovery/execute` - 执行方案
- `GET /api/v1/flight-recovery/constraints` - 获取约束条件

---

## 3. 数据库设计

### 3.1 航班表 (flight)
```sql
CREATE TABLE flight (
    flight_number VARCHAR(128) PRIMARY KEY,    -- 航班号
    aircraft_type VARCHAR(5),                  -- 飞机机型
    flight_type VARCHAR(3),                    -- 航班类型
    scheduled_departure_code4 VARCHAR(4),      -- 计划出发地4字代码
    scheduled_departure_code3 VARCHAR(3),      -- 计划出发地3字代码
    actual_departure_code4 VARCHAR(4),         -- 实际出发地4字代码
    scheduled_arrival_code4 VARCHAR(4),        -- 计划到达地4字代码
    actual_arrival_code4 VARCHAR(4),           -- 实际到达地4字代码
    origin VARCHAR(64),                        -- 出发地
    destination VARCHAR(64),                   -- 目的地
    status VARCHAR(32),                        -- 航班状态
    flow_forecast_id VARCHAR(32),              -- 流量预测ID
    simulation_id VARCHAR(32),                 -- 态势推演ID
    recovery_plan_id VARCHAR(32),              -- 恢复方案ID
    delay_minutes INT,                         -- 延误分钟数
    created_at TIMESTAMP,                      -- 创建时间
    updated_at TIMESTAMP,                      -- 更新时间
    
    INDEX idx_origin (origin),
    INDEX idx_destination (destination),
    INDEX idx_status (status),
    INDEX idx_created_at (created_at)
);
```

### 3.2 航班状态枚举 (FlightStatus)
```java
SCHEDULED    // 已安排
ON_TIME      // 准时
DELAYED      // 延误
CANCELLED    // 取消
DEPARTED     // 已起飞
LANDED       // 已降落
```

---

## 4. 核心实体设计

### 4.1 Flight 实体
```java
@Entity
@Table(name = "flight")
public class Flight extends BaseEntity {
    @Id
    private String flightNumber;
    private String aircraftType;
    private String flightType;
    private String scheduledDepartureCode4;
    private String scheduledDepartureCode3;
    private String actualDepartureCode4;
    private String scheduledArrivalCode4;
    private String actualArrivalCode4;
    private String origin;
    private String destination;
    @Enumerated(EnumType.STRING)
    private FlightStatus status;
    
    // 关联字段
    private String flowForecastId;
    private String simulationId;
    private String recoveryPlanId;
    private Integer delayMinutes;
}
```

---

## 5. 系统集成架构

```
┌─────────────────────────────────────────────────────┐
│              REST API 层 (Controllers)              │
├─────────────────────────────────────────────────────┤
│  FlowPredictionController | SimulationController   │
│         RecoveryController | FlightController      │
├─────────────────────────────────────────────────────┤
│            服务层 (Services)                        │
├─────────────────────────────────────────────────────┤
│  FlowPredictionService                             │
│  FlightStatusSimulationService                     │
│  FlightRecoveryService                             │
│  FlightService                                     │
├─────────────────────────────────────────────────────┤
│          数据访问层 (Repository)                    │
├─────────────────────────────────────────────────────┤
│  FlightRepository (Spring Data JPA)                │
├─────────────────────────────────────────────────────┤
│           数据库层 (PostgreSQL)                     │
├─────────────────────────────────────────────────────┤
│  flight | weather | aircraft | crew | passenger   │
└─────────────────────────────────────────────────────┘
```

---

## 6. 工作流程

### 6.1 完整恢复流程

```
1. 航班异常检测
        ↓
2. 流量预测 (24小时预测分析)
        ↓
3. 态势推演 (推演不同场景)
        ↓
4. 恢复方案生成 (多方案生成)
        ↓
5. 方案评估 (可行性、成本、旅客影响)
        ↓
6. 最优方案选择
        ↓
7. 方案执行 (更新数据、通知各部门)
        ↓
8. 效果监控与反馈
```

### 6.2 API调用示例

```bash
# 1. 预测PEK机场的流量
curl -X GET "http://localhost:8080/api/v1/flow-prediction/PEK?startTime=2025-05-25T00:00:00&endTime=2025-05-26T00:00:00" \
  -H "Authorization: Basic admin:admin"

# 2. 推演CA123航班在WEATHER_IMPACT场景的状态
curl -X GET "http://localhost:8080/api/v1/flight-simulation/CA123/scenario?scenario=WEATHER_IMPACT" \
  -H "Authorization: Basic admin:admin"

# 3. 生成CA123航班的所有恢复方案
curl -X GET "http://localhost:8080/api/v1/flight-recovery/CA123/plans" \
  -H "Authorization: Basic admin:admin"

# 4. 获取最优恢复方案
curl -X GET "http://localhost:8080/api/v1/flight-recovery/CA123/optimal-plan" \
  -H "Authorization: Basic admin:admin"

# 5. 执行恢复方案
curl -X POST "http://localhost:8080/api/v1/flight-recovery/execute" \
  -H "Authorization: Basic admin:admin" \
  -H "Content-Type: application/json" \
  -d '{
    "originalFlightNumber": "CA123",
    "recoveryPlanId": "CA123-PLAN-1",
    "planType": 1,
    "recoveryCost": 15000.0,
    "overallScore": 85.0
  }'
```

---

## 7. 完善方向

### 7.1 短期完善
- [ ] 集成真实天气预报API (气象部门数据)
- [ ] 集成历史航班数据分析
- [ ] 实现机器学习预测模型 (LSTM, Prophet)
- [ ] 添加实时监控仪表板

### 7.2 中期完善
- [ ] 机组排班管理模块
- [ ] 飞机维护计划管理模块
- [ ] 旅客管理和补偿系统
- [ ] 多目标优化算法 (遗传算法, 蚁群算法)

### 7.3 长期完善
- [ ] 机器学习预测性维护
- [ ] 大数据分析平台
- [ ] 移动应用端 (App)
- [ ] 分布式架构升级 (微服务)
- [ ] AI智能决策辅助

---

## 8. 测试计划

### 8.1 单元测试
- 流量预测算法测试
- 成本计算逻辑测试
- 可行性评估逻辑测试

### 8.2 集成测试
- 端到端工作流测试
- 多场景推演测试
- 并发恢复方案生成测试

### 8.3 性能测试
- 大批量航班处理能力
- 流量预测响应时间
- 数据库查询优化

---

## 9. 部署指南

### 9.1 Docker部署
```bash
# 构建Docker镜像
docker build -t airline-platform .

# 启动容器
docker run -d \
  -p 8080:8080 \
  -e DB_HOST=postgres \
  -e DB_PORT=5432 \
  -e DB_NAME=airline_db \
  -e DB_USER=admin \
  -e DB_PASSWORD=admin123 \
  airline-platform
```

### 9.2 数据库初始化
```bash
# 运行Flyway迁移
mvn flyway:migrate

# 插入测试数据
# ... (参见test/resources/data.sql)
```

---

## 10. API文档

完整的OpenAPI文档可通过Swagger UI访问：
```
http://localhost:8080/swagger-ui/index.html
```

---

**版本**: 1.0.0  
**最后更新**: 2025-05-25  
**作者**: Airline Platform Development Team
