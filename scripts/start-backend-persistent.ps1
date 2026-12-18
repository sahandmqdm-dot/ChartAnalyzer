param(
    [ValidateRange(1024, 65535)]
    [int]$Port = 8011
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$EnvPath = Join-Path $Root ".env"
$Backend = Join-Path $Root "backend"

if (-not (Test-Path -LiteralPath $EnvPath)) {
    throw "ChartAnalyzer .env file is missing."
}

# Load local configuration without echoing credentials.
foreach ($line in Get-Content -LiteralPath $EnvPath) {
    if ($line -match '^\s*#' -or $line -notmatch '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$') {
        continue
    }
    $name = $Matches[1]
    $value = $Matches[2].Trim()
    if (($value.StartsWith('"') -and $value.EndsWith('"')) -or
        ($value.StartsWith("'") -and $value.EndsWith("'"))) {
        $value = $value.Substring(1, $value.Length - 2)
    }
    [Environment]::SetEnvironmentVariable($name, $value, "Process")
}

if ([string]::IsNullOrWhiteSpace($env:POSTGRES_PASSWORD)) {
    throw "POSTGRES_PASSWORD is required; refusing to start a non-persistent API."
}

$dbName = if ($env:POSTGRES_DB) { $env:POSTGRES_DB } else { "chartanalyzer" }
$dbUser = if ($env:POSTGRES_USER) { $env:POSTGRES_USER } else { "chartanalyzer" }
$dbPort = if ($env:POSTGRES_PORT) { [int]$env:POSTGRES_PORT } else { 5432 }
$dbHost = "127.0.0.1"
$encodedUser = [uri]::EscapeDataString($dbUser)
$encodedPassword = [uri]::EscapeDataString($env:POSTGRES_PASSWORD)
$encodedDatabase = [uri]::EscapeDataString($dbName)
$env:DATABASE_URL = "postgresql+asyncpg://{0}:{1}@{2}:{3}/{4}" -f $encodedUser, $encodedPassword, $dbHost, $dbPort, $encodedDatabase

$pythonCandidates = @(
    (Join-Path $Backend ".venv\Scripts\python.exe"),
    (Join-Path $Root ".venv\Scripts\python.exe")
)
$Python = $pythonCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $Python) {
    $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if ($pythonCommand) { $Python = $pythonCommand.Source }
}
if (-not $Python) {
    throw "Python interpreter for ChartAnalyzer was not found."
}

if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    throw "Port $Port is already in use; the existing backend was not touched."
}
if (-not (Test-NetConnection -ComputerName $dbHost -Port $dbPort -InformationLevel Quiet -WarningAction SilentlyContinue)) {
    throw ("PostgreSQL is not reachable at {0}:{1}; no API process was started." -f $dbHost, $dbPort)
}

$Runtime = Join-Path $Backend "runtime"
New-Item -ItemType Directory -Force -Path $Runtime | Out-Null
$stdout = Join-Path $Runtime "persistent-backend-$Port.stdout.log"
$stderr = Join-Path $Runtime "persistent-backend-$Port.stderr.log"

$process = Start-Process -FilePath $Python -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$Port", "--workers", "1") -WorkingDirectory $Backend -WindowStyle Hidden -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr

$ready = $null
for ($attempt = 0; $attempt -lt 45; $attempt++) {
    Start-Sleep -Seconds 1
    if (-not (Get-Process -Id $process.Id -ErrorAction SilentlyContinue)) { break }
    try {
        $ready = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/v1/ready" -TimeoutSec 2
        break
    } catch {
        # The process may still be starting; continue bounded readiness polling.
    }
}

[pscustomobject]@{
    pid = $process.Id
    port = $Port
    database_host = $dbHost
    database_port = $dbPort
    ready_response_received = ($null -ne $ready)
    readiness = $ready
    stdout_log = $stdout
    stderr_log = $stderr
    existing_backend_8010_untouched = $true
} | ConvertTo-Json -Depth 8

if ($null -eq $ready) {
    exit 2
}
