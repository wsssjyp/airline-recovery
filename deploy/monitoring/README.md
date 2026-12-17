# 恢复工作台本机监控

在 Windows x64 的 PowerShell 7 中从项目根目录执行。先按[本机启动](../../README.md#本机启动)准备 Python、前端 dist 和 JAR。已有恢复服务需带采集口令重启。示例使用本机 H2，启动前确认 5000、9090、3000 可用。

```powershell
.\deploy\monitoring\Install-Monitoring.ps1
$env:AIRLINE_MONITORING_PASSWORD = [guid]::NewGuid().ToString('N')
$app = Start-Process -FilePath java -ArgumentList '-jar','springboot-enterprise/target/platform-1.0.0.jar','--spring.profiles.active=airline-local' -WindowStyle Hidden -PassThru -RedirectStandardOutput "$env:TEMP/airline-app.log" -RedirectStandardError "$env:TEMP/airline-app.err"
$app.Id
$env:GF_SECURITY_ADMIN_PASSWORD = Read-Host 'Grafana admin password' -MaskInput
.\deploy\monitoring\Start-Monitoring.ps1
```

安装脚本校验 SHA256，在当前用户的 `%LOCALAPPDATA%\AirlineMonitoring\tools` 下安装 Prometheus 3.5.0 和 Grafana 12.1.1。已有其他安装可跳过安装并向启动脚本传入 `-PrometheusHome` 和 `-GrafanaHome`。端口可以用 `-RecoveryPort`、`-PrometheusPort`、`-GrafanaPort` 调整，采集端口须与 Spring Boot 实际端口一致。

启动脚本检查规则、Grafana 数据库和采集目标，成功后输出两个 PID。打开[恢复工作台](http://127.0.0.1:5000/?view=recovery)创建案例，在 [Prometheus Targets](http://127.0.0.1:9090/targets) 确认 airline-recovery 为 UP，用 admin 和首次初始化时输入的密码登录 [Grafana 看板](http://127.0.0.1:3000/d/airline-recovery)。重启不会重置已保存的 Grafana 密码。关闭时可在任务管理器中按本次输出的 PID 结束进程。

## 指标和排查

- 采集间隔 10 秒，保留 7 天。设置非空 `AIRLINE_MONITORING_PASSWORD` 后，独立 Basic 账号 prometheus 只用于 GET /actuator/prometheus。401 时核对恢复服务和启动脚本使用同一口令。仅重启监控时沿用原口令。
- 运行目录默认是 `%LOCALAPPDATA%\AirlineMonitoring`，包含日志、Grafana 数据库、时序数据和明文采集口令 metrics.key。限制目录访问权限，勿提交或分享。服务仅监听本机回环地址。多副本需分别采集各实例，跨主机部署应配置加密传输和访问控制。
- 16 个面板覆盖任务积压、线程池、排队、重试、领取、模型预热与预测、各策略耗时与校验、延误和 JVM。近 5 分钟无新任务时，排队 P95 可能为空。合计延误包含本班及下游传播延误，P95 面板展示各有效方案本班 P95 的均值。累计指标随实例重启清零，严格的配对比较请查看同一案例的工作台。
- [三条告警规则](rules.yml)每 15 秒评估。采集中断持续 1 分钟、队列占用达到 80% 持续 5 分钟、同一实例同一池在 10 分钟内失败或丢失租约累计达到 3 次时，可在 [Alerts](http://127.0.0.1:9090/alerts) 查看。未配置外部通知渠道。

## 本机验证样本

广州白云 2025-05-24 08:00–11:00，间隔 1 分钟。75 班中 4 班来自停航前积压，71 班在窗口内新增。五套方案均通过校验。下表来自同一案例，仅用于验证接入和[离线结果](../../springboot-enterprise/reports/recovery-2026-12-17/fairness/README.md)的一致性。

|策略|合计延误（分钟）|本班 P95（分钟）|
|---|---:|---:|
|FIFO|58182|348.9|
|DQN|57609|349.2|
|最早轮转期限|57721|352.4|
|最大传播损失|57384|354.5|
|边际传播优先|57375|354.5|
