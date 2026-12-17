[CmdletBinding()]
param(
    [string]$PrometheusHome = (Join-Path $env:LOCALAPPDATA 'AirlineMonitoring/tools/prometheus-3.5.0.windows-amd64'),
    [string]$GrafanaHome = (Join-Path $env:LOCALAPPDATA 'AirlineMonitoring/tools/grafana-12.1.1'),
    [string]$DataRoot = (Join-Path $env:LOCALAPPDATA 'AirlineMonitoring'),
    [ValidateRange(1,65535)][int]$RecoveryPort = 5000,
    [ValidateRange(1,65535)][int]$PrometheusPort = 9090,
    [ValidateRange(1,65535)][int]$GrafanaPort = 3000
)
$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrWhiteSpace($env:AIRLINE_MONITORING_PASSWORD)) {
    throw 'Set AIRLINE_MONITORING_PASSWORD in this shell and the Spring Boot environment.'
}
if ([string]::IsNullOrWhiteSpace($env:GF_SECURITY_ADMIN_PASSWORD)) {
    throw 'Set GF_SECURITY_ADMIN_PASSWORD for the first Grafana sign-in.'
}
$PrometheusHome = (Resolve-Path -LiteralPath $PrometheusHome).Path
$GrafanaHome = (Resolve-Path -LiteralPath $GrafanaHome).Path
$prom = Join-Path $PrometheusHome 'prometheus.exe'
$graf = Join-Path $GrafanaHome 'bin/grafana.exe'
foreach ($exe in $prom,$graf) { if (!(Test-Path -LiteralPath $exe -PathType Leaf)) { throw "Missing $exe" } }
if ($PrometheusPort -eq $GrafanaPort -or $RecoveryPort -in $PrometheusPort,$GrafanaPort) { throw 'Monitoring ports must be distinct' }
foreach ($port in $PrometheusPort,$GrafanaPort) {
    if ([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains $port) {
        throw "Port $port is already in use"
    }
}
$root = (New-Item -ItemType Directory -Path $DataRoot -Force).FullName
$utf8 = [Text.UTF8Encoding]::new($false)
[IO.File]::WriteAllText((Join-Path $root 'metrics.key'), $env:AIRLINE_MONITORING_PASSWORD, $utf8)
$config = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'prometheus.yml')).Replace('127.0.0.1:5000',"127.0.0.1:$RecoveryPort")
[IO.File]::WriteAllText((Join-Path $root 'prometheus.yml'), $config, $utf8)
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'rules.yml') -Destination $root -Force
& (Join-Path $PrometheusHome 'promtool.exe') check config (Join-Path $root 'prometheus.yml')
if ($LASTEXITCODE) { throw 'Invalid Prometheus configuration' }
$env:AIRLINE_PROMETHEUS_URL = "http://127.0.0.1:$PrometheusPort"
$env:AIRLINE_DASHBOARD_PATH = Join-Path $PSScriptRoot 'dashboards'
$env:GF_PATHS_PROVISIONING = Join-Path $PSScriptRoot 'provisioning'
$env:GF_PATHS_DATA = Join-Path $root 'grafana'
$env:GF_PATHS_LOGS = Join-Path $root 'logs'
$env:GF_PATHS_PLUGINS = Join-Path $root 'plugins'
foreach ($folder in $env:GF_PATHS_DATA,$env:GF_PATHS_LOGS,$env:GF_PATHS_PLUGINS) {
    New-Item -ItemType Directory -Path $folder -Force | Out-Null
}
$env:GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH = Join-Path $env:AIRLINE_DASHBOARD_PATH 'recovery.json'
$env:GF_SERVER_HTTP_ADDR = '127.0.0.1'
$env:GF_SERVER_HTTP_PORT = "$GrafanaPort"
$env:GF_ANALYTICS_REPORTING_ENABLED = 'false'
$env:GF_ANALYTICS_CHECK_FOR_UPDATES = 'false'
$env:GF_PLUGINS_PREINSTALL_DISABLED = 'true'
$env:GF_AUTH_ANONYMOUS_ENABLED = 'false'
$common = @{WindowStyle='Hidden';PassThru=$true}
$p = Start-Process @common -FilePath $prom -WorkingDirectory $root -ArgumentList '--config.file=prometheus.yml','--storage.tsdb.path=tsdb','--storage.tsdb.retention.time=7d',"--web.listen-address=127.0.0.1:$PrometheusPort" -RedirectStandardError "$root/prometheus.log"
try {
    $g = Start-Process @common -FilePath $graf -WorkingDirectory $GrafanaHome -ArgumentList 'server' -RedirectStandardOutput "$root/grafana.log" -RedirectStandardError "$root/grafana.err"
    for ($i=0; $i -lt 60; $i++) {
        if ($p.HasExited -or $g.HasExited) { throw "See logs under $root" }
        try {
            $ready = Invoke-RestMethod "http://127.0.0.1:$GrafanaPort/api/health" -TimeoutSec 2
            $up = Invoke-RestMethod "$env:AIRLINE_PROMETHEUS_URL/api/v1/query?query=up%7Bjob%3D%22airline-recovery%22%7D" -TimeoutSec 2
            if ($ready.database -eq 'ok' -and $up.data.result[0].value[1] -eq '1') {
                Write-Output "Prometheus $env:AIRLINE_PROMETHEUS_URL (PID $($p.Id))"
                Write-Output "Grafana http://127.0.0.1:$GrafanaPort/d/airline-recovery (PID $($g.Id))"
                return
            }
        } catch { Write-Verbose $_ }
        Start-Sleep -Seconds 1
    }
    throw "Monitoring did not become ready. Check recovery port and credentials. Logs under $root"
} catch {
    if ($g -and !$g.HasExited) { $g.Kill() }
    if (!$p.HasExited) { $p.Kill() }
    throw
}
