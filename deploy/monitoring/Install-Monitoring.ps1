[CmdletBinding()]
param(
    [string]$Destination = (Join-Path $env:LOCALAPPDATA 'AirlineMonitoring/tools'),
    [string]$ArchiveDirectory
)
$ErrorActionPreference = 'Stop'
$tools = (New-Item -ItemType Directory -Path $Destination -Force).FullName
function Install-MonitoringArchive($Name, $Url, $Sha256, $Executable) {
    $homePath = Join-Path $tools $Name
    if (Test-Path -LiteralPath $homePath) {
        if (Test-Path -LiteralPath (Join-Path $homePath $Executable) -PathType Leaf) {
            Write-Output "Already installed at $homePath"
            return
        }
        throw "Incomplete installation at $homePath"
    }
    if ($ArchiveDirectory) {
        $archive = Join-Path $ArchiveDirectory "$Name.zip"
    } else {
        $archive = [IO.Path]::GetTempFileName()
    }
    try {
        if (!$ArchiveDirectory) {
            curl.exe --fail --location --retry 2 --output $archive $Url
            if ($LASTEXITCODE) { throw "Download failed for $Name" }
        }
        if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $Sha256) {
            throw "Invalid SHA256 for $Name"
        }
        tar.exe -xf $archive -C $tools
        if ($LASTEXITCODE -or !(Test-Path -LiteralPath (Join-Path $homePath $Executable))) {
            throw "Extraction failed for $Name"
        }
        Write-Output "Installed at $homePath"
    } finally {
        if (!$ArchiveDirectory) { Remove-Item -LiteralPath $archive -Force }
    }
}
Install-MonitoringArchive 'prometheus-3.5.0.windows-amd64' 'https://github.com/prometheus/prometheus/releases/download/v3.5.0/prometheus-3.5.0.windows-amd64.zip' 'B3C2607D1E80A277735FD3CDE86432EB1B6843897CB82FB04FBF4C7FFB1D1C36' 'prometheus.exe'
Install-MonitoringArchive 'grafana-12.1.1' 'https://dl.grafana.com/oss/release/grafana-12.1.1.windows-amd64.zip' '03674B63E8AF100B4601798D44C2435194BB0C294F4A29D18237F77E566854D1' 'bin/grafana.exe'
