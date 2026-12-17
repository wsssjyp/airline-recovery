# 常驻推理与事件驱动任务领取

2026-12-17 · [窗口实测](latency.csv) · [复现脚本](benchmark.py)

## 结果与测量边界

| 项目 | 本机结果 |
|---|---:|
| Python 启动 TensorFlow 子进程、恢复权重和预热 | 19.034 秒 |
| 24 个不同预测输入的调用耗时中位数 | 263.21 毫秒 |
| 同组 P95 / 最大耗时 | 275.81 / 300.03 毫秒 |
| 调度预测相对原始参考输出的最大绝对误差 | 0 |
| 流量页 Pred.npy 相对旧版最大绝对误差 / True.npy 误差 | 0.0000124 / 0 |
| Java 调用工作进程预热（独立一轮） | 21.660 秒 |
| 预热后广州 75 班首次回放 / 两次重复回放 | 720 / 293 / 338 毫秒 |

24 个窗口使用 2025 年 5 月 18 至 29 日每天 08 时和 14 时的历史输入。直接调用子进程，绕过调度结果缓存，记录发送请求到收到确认的耗时，含文件读写。第 12 和 13 个窗口之间插入一次流量页推理，进程号不变。流量页数值比较使用仓库 public 样本，旧版与新版在绝对与相对容差均为 1e-5 时通过对比。

Java 测试走预热、流量页、同一快照三次调度回放。首次回放的权重、图和预测结果缓存均未命中，预测阶段 298.63 毫秒。两次复用后的方案文件与首次逐字节一致。改造前同一机器该案例一次冷回放为 25.810 秒，含预测阶段 19.330 秒。预热前后的计时起点不同，不能据此推断冷启动本身消失。回放不含创建快照、排队、前端查询和人工审核时间。

## 执行流程

- 每个通用执行线程启动时预热一个工作进程。工作进程通过私有标准输入输出管道调用独立 TensorFlow 子进程，并在等待时导入 PyTorch。流量页和调度预测共用 result8 图与会话，按请求分别指定输入目录、时间轴和输出目录。离线批处理保留一次性入口。
- 常驻进程一次处理一个请求。流量页输出 forecast-timing.json，回放输出 DQN/timings.json，可检查进程号、请求序号、缓存状态和耗时。程序重启或扩容时会重新加载模型。进程超时或命令失败会丢弃异常进程，由任务重试重新建立。工作进程退出时回收子进程。
- 提交批次、创建回放、完成前置阶段、可重试失败时均发出通知。单机 H2 使用 Spring 最外层事务提交回调。PostgreSQL 在写入事务中执行 pg_notify，其他实例通过独立连接 LISTEN airline_analytics_ready。通知只描述来源、线程池和等待时间，本机忽略回送消息。回滚不发出可见通知。
- 空闲执行线程阻塞等待版本号变化，唤醒后连续领取至队列为空。通用与 FIFO 基线分池，基线线程数为零时通用线程兼领。重试按指定延迟唤醒，同时仍检查数据库 available_at。应用启动、监听重连和默认每 30 秒补查可运行任务，覆盖断线、丢通知、未到期重试和租约过期。
- PostgreSQL 通知不承担持久化。数据库通过 FOR UPDATE SKIP LOCKED 和租约令牌确定执行权，定期心跳续租。失效令牌不能发布。崩溃后允许新执行者重新计算，无法保证所有计算只执行一次。任务到来时多个副本可能同时尝试领取。
- 原默认配置两条执行线程空闲时每 500 毫秒各查一次，理论上约每分钟 240 次领取尝试。新默认配置在没有事件和可运行任务时每实例每分钟约 2 次补查。这是按配置估算，不含连接保活、心跳或客户端状态查询。客户端查看进度的方式保持不变。

## 配置与排查

| 参数 | 行为 |
|---|---|
| AIRLINE_WORKERS | 默认 1。每个通用工作进程需要独立模型内存。0 表示仅提供 API，不启动预热和任务监听 |
| AIRLINE_BASELINE_WORKERS | 默认 1。独立 FIFO 线程不加载 TensorFlow |
| AIRLINE_PYTHON / AIRLINE_FORECAST_PYTHON | 主解释器和可选 TensorFlow 解释器，后者缺省使用主解释器 |
| AIRLINE_RECONCILIATION_INTERVAL | 默认 PT30S。兼容旧 AIRLINE_POLL_INTERVAL，若旧环境显式设置 PT0.5S，应移除或覆盖 |
| AIRLINE_JOB_LEASE / AIRLINE_JOB_RETRY_DELAY | 默认 PT15S / PT5S |
| AIRLINE_PROCESS_TIMEOUT | 默认 PT15M，涵盖工作进程预热与单次调用 |

PostgreSQL 模式每个启用执行器的 JVM 额外占用一条持久会话，连接地址须支持会话级 LISTEN。使用事务级连接代理时需验证通知投递。指标 airline.analytics.warmup、airline.analytics.claims、airline.analytics.queue.wait、airline.analytics.stage.duration 可用于区分启动、领取、排队和执行。预热完成前新任务可能排队。更新 result8 权重后应重启工作进程。

## 验证

Python 单测 22 项通过。Maven 全量测试 27 项，17 项通过，10 项需 Docker 而跳过。另将这 10 项测试的容器连接替换为本机隔离的 PostgreSQL 16.4 临时连接，原测试方法全部通过，包括跨连接通知、并发领取和旧租约拒绝。临时实例已停止并清理。H2 测试将补查周期设为一小时，确认空闲期间无反复领取，首次模拟失败后按计时重试并完成后续发布。未做跨主机网络分区或生产负载压测。

从项目根目录复现预测性能，使用已有 forecast_cases 输出目录时可跳过生成步骤。

```powershell
$run = Join-Path $env:TEMP 'airline-forecast-check'
Push-Location src/server
python -m DQNGNNFlightRecovery.forecast_cases --directory $run
Pop-Location
python springboot-enterprise/reports/recovery-2026-12-17/runtime/benchmark.py $run "$run/latency.csv"
python -m unittest discover -s src/server -p 'test_*.py'
mvn -f springboot-enterprise/pom.xml test
```

Java 真实模型测试另需将 AIRLINE_TEST_SNAPSHOT 指向广州 2025-05-24 08:00 至 11:00 的有效回放快照目录。PostgreSQL 集成测试默认使用 Testcontainers。
