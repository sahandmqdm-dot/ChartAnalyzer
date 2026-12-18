[CmdletBinding()]
param(
    [switch]$SkipMigrations,
    [switch]$AllowDegradedGateway,
    [int]$StartupTimeoutSeconds = 30
)

$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$Runtime = Join-Path $Root "runtime"

$Logs = Join-Path $Runtime "logs"
$Pids = Join-Path $Runtime "pids"
$State = Join-Path $Runtime "state"

$Python = Join-Path $Backend ".venv\Scripts\python.exe"
$Vite = Join-Path $Frontend "node_modules\vite\bin\vite.js"

$BackendPort = 8010
$FrontendPort = 5173

$ErrorActionPreference = "Stop"

function Write-Status {
    param(
        [string]$Message,
        [string]$Color = "Gray"
    )

    Write-Host $Message -ForegroundColor $Color
}

function Import-ProjectEnvironment {
    param([string]$Path)

    if (-not (Test-Path $Path)) {
        throw "Project .env file not found."
    }

    foreach ($Line in Get-Content $Path) {
        $Text = $Line.Trim()

        if (-not $Text -or $Text.StartsWith("#")) {
            continue
        }

        if ($Text.StartsWith("export ")) {
            $Text = $Text.Substring(7).Trim()
        }

        if ($Text -notmatch '^([A-Za-z_][A-Za-z0-9_]*)=(.*)$') {
            continue
        }

        $Name = $Matches[1]
        $Value = $Matches[2].Trim()

        if (
            $Value.Length -ge 2 -and
            (
                ($Value.StartsWith('"') -and $Value.EndsWith('"')) -or
                ($Value.StartsWith("'") -and $Value.EndsWith("'"))
            )
        ) {
            $Value = $Value.Substring(1, $Value.Length - 2)
        }

        [Environment]::SetEnvironmentVariable(
            $Name,
            $Value,
            "Process"
        )
    }
}

function Test-PortAvailable {
    param([int]$Port)

    $Connection = Get-NetTCPConnection `
        -LocalPort $Port `
        -State Listen `
        -ErrorAction SilentlyContinue

    return ($null -eq $Connection)
}

function Test-ProcessOwnedByProject {
    param(
        [int]$ProcessId,
        [string]$ExpectedExecutable,
        [string]$ExpectedArgument
    )

    $ProcessInfo = Get-CimInstance Win32_Process `
        -Filter "ProcessId = $ProcessId" `
        -ErrorAction SilentlyContinue

    if (-not $ProcessInfo) {
        return $false
    }

    if (-not $ProcessInfo.ExecutablePath) {
        return $false
    }

    if (
        $ProcessInfo.ExecutablePath -ine $ExpectedExecutable
    ) {
        return $false
    }

    if (
        $ProcessInfo.CommandLine -notlike "*$ExpectedArgument*"
    ) {
        return $false
    }

    if (
        $ProcessInfo.CommandLine -notlike "*$Root*"
    ) {
        return $false
    }

    return $true
}

function Read-ProjectPid {
    param([string]$Name)

    $File = Join-Path $Pids "$Name.pid"

    if (-not (Test-Path $File)) {
        return $null
    }

    $Value = (Get-Content $File -Raw).Trim()

    $Parsed = 0

    if (-not [int]::TryParse($Value, [ref]$Parsed)) {
        return $null
    }

    return $Parsed
}

function Wait-ForBackend {
    param(
        [int]$ProcessId,
        [int]$TimeoutSeconds
    )

    $Url = "http://127.0.0.1:$BackendPort/api/v1/health"
    $Deadline = (Get-Date).AddSeconds($TimeoutSeconds)

    while ((Get-Date) -lt $Deadline) {
        $Process = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue

        if (-not $Process) {
            throw "Backend process exited during startup. Check backend.log."
        }

        try {
            $Response = Invoke-RestMethod `
                -Uri $Url `
                -TimeoutSec 3 `
                -ErrorAction Stop

            if ($Response.status -eq "ok") {
                return $true
            }
        }
        catch {
            Start-Sleep -Milliseconds 800
        }
    }

    throw "Backend health check timed out. Check backend.log."
}

function Wait-ForFrontend {
    param(
        [int]$ProcessId,
        [int]$TimeoutSeconds
    )

    $Url = "http://127.0.0.1:$FrontendPort/"
    $Deadline = (Get-Date).AddSeconds($TimeoutSeconds)

    while ((Get-Date) -lt $Deadline) {
        $Process = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue

        if (-not $Process) {
            throw "Frontend process exited during startup. Check frontend-error.log."
        }

        try {
            $Response = Invoke-WebRequest `
                -Uri $Url `
                -TimeoutSec 3 `
                -UseBasicParsing `
                -ErrorAction Stop

            if ($Response.StatusCode -ge 200 -and $Response.StatusCode -lt 400) {
                return $true
            }
        }
        catch {
            Start-Sleep -Milliseconds 800
        }
    }

    throw "Frontend HTTP readiness check timed out."
}
# ---------------------------------------------------------
# Initialize
# ---------------------------------------------------------

New-Item -ItemType Directory -Force -Path $Logs, $Pids, $State |
    Out-Null

Write-Status "`n========== CHARTANALYZER START ==========" Cyan

if (-not (Test-Path $Python)) {
    throw "Backend Python environment not found."
}

if (-not (Test-Path $Vite)) {
    throw "Vite executable not found. Run npm install first."
}

$NodeCommand = Get-Command node -ErrorAction SilentlyContinue

if (-not $NodeCommand) {
    throw "Node.js executable not found."
}

Import-ProjectEnvironment (Join-Path $Root ".env")

$ConfiguredBackendPort = 0
if ($env:CHARTANALYZER_BACKEND_PORT) {
    if (-not [int]::TryParse($env:CHARTANALYZER_BACKEND_PORT, [ref]$ConfiguredBackendPort) -or
        $ConfiguredBackendPort -lt 1024 -or $ConfiguredBackendPort -gt 65535) {
        throw "CHARTANALYZER_BACKEND_PORT must be an integer from 1024 to 65535."
    }
    $BackendPort = $ConfiguredBackendPort
}

if (-not $env:APP_SECRET -or $env:APP_SECRET.Length -lt 32) {
    throw "APP_SECRET is missing or shorter than 32 characters."
}

if (-not $env:FUTURES_MARKET_DATA_PROVIDER) {
    $env:FUTURES_MARKET_DATA_PROVIDER = "bybit_linear"
}

if (-not $env:MARKET_DATA_PROVIDER) {
    $env:MARKET_DATA_PROVIDER = "nobitex_spot"
}

if ($env:MARKET_DATA_PROVIDER -eq "atlas_gateway_spot") {
    $AtlasGatewayStart = "F:\TradingProjects\Atlas-Engineering\workspace\scripts\start_atlas_gateway.ps1"
    if (-not (Test-Path -LiteralPath $AtlasGatewayStart)) {
        throw "Central Atlas gateway start script is missing."
    }
    Write-Status "[ATLAS] Verifying central read-only Spot gateway on 127.0.0.1:8773..." Cyan
    try {
        & $AtlasGatewayStart
        if (-not $?) {
            throw "Gateway startup returned an unsuccessful status."
        }
    }
    catch {
        if (-not $AllowDegradedGateway) {
            throw
        }
        Write-Status "[DEGRADED] Atlas Spot Gateway is unavailable; ChartAnalyzer will start, but Spot market-data requests remain fail-closed until the gateway is healthy." Yellow
    }
}

if (-not $env:APP_ENV) {
    $env:APP_ENV = "development"
}

$env:VITE_API_URL = "http://127.0.0.1:$BackendPort"

# ---------------------------------------------------------
# Check existing processes
# ---------------------------------------------------------

$ExistingBackendPid = Read-ProjectPid "backend"
$ExistingFrontendPid = Read-ProjectPid "frontend"

if ($ExistingBackendPid) {
    if (
        Test-ProcessOwnedByProject `
            $ExistingBackendPid `
            $Python `
            "uvicorn"
    ) {
        Write-Status "[ALREADY RUNNING] Backend PID $ExistingBackendPid" Yellow
    }
    else {
        Remove-Item (Join-Path $Pids "backend.pid") -Force `
            -ErrorAction SilentlyContinue

        $ExistingBackendPid = $null
    }
}

if ($ExistingFrontendPid) {
    if (
        Test-ProcessOwnedByProject `
            $ExistingFrontendPid `
            $NodeCommand.Source `
            "vite"
    ) {
        Write-Status "[ALREADY RUNNING] Frontend PID $ExistingFrontendPid" Yellow
    }
    else {
        Remove-Item (Join-Path $Pids "frontend.pid") -Force `
            -ErrorAction SilentlyContinue

        $ExistingFrontendPid = $null
    }
}

# Recover a valid frontend listener when the PID file points to a launcher
# that has already exited but its owned Node child is still serving Vite.
if (-not $ExistingFrontendPid) {
    $FrontendListeners = Get-NetTCPConnection -LocalPort $FrontendPort -State Listen -ErrorAction SilentlyContinue
    foreach ($Listener in $FrontendListeners) {
        $ListenerProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $($Listener.OwningProcess)" -ErrorAction SilentlyContinue
        if ($ListenerProcess -and
            $ListenerProcess.ExecutablePath -ieq $NodeCommand.Source -and
            $ListenerProcess.CommandLine -like "*ChartAnalyzer*frontend*" -and
            $ListenerProcess.CommandLine -like "*vite.js*" -and
            $ListenerProcess.CommandLine -like "*--port $FrontendPort*") {
            $ExistingFrontendPid = [int]$ListenerProcess.ProcessId
            Set-Content -Path (Join-Path $Pids "frontend.pid") -Value $ExistingFrontendPid -Encoding ASCII
            Write-Status "[RECOVERED] Existing ChartAnalyzer frontend PID $ExistingFrontendPid" Yellow
            break
        }
    }
}

if ($ExistingBackendPid) {
    Write-Status "[VERIFYING] Existing backend health..." Cyan
    Wait-ForBackend $ExistingBackendPid $StartupTimeoutSeconds | Out-Null
    Write-Status "[HEALTHY] Existing backend." Green
}

if ($ExistingFrontendPid) {
    Write-Status "[VERIFYING] Existing frontend HTTP..." Cyan
    Wait-ForFrontend $ExistingFrontendPid $StartupTimeoutSeconds | Out-Null
    Write-Status "[HEALTHY] Existing frontend." Green
}

if ($ExistingBackendPid -and $ExistingFrontendPid) {
    Write-Status "Both services are running and healthy." Green
    exit 0
}

# ---------------------------------------------------------
# Port checks
# ---------------------------------------------------------

if (-not $ExistingBackendPid) {
    if (-not (Test-PortAvailable $BackendPort)) {
        throw "Backend port $BackendPort is occupied by another process."
    }
}

if (-not $ExistingFrontendPid) {
    if (-not (Test-PortAvailable $FrontendPort)) {
        throw "Frontend port 5173 is occupied by another process."
    }
}

# ---------------------------------------------------------
# Optional database migrations
# ---------------------------------------------------------

if ($env:DATABASE_URL) {
    if ($SkipMigrations) {
        Write-Status "[DATABASE] Migration skipped by request." Yellow
    }
    else {
        Write-Status "[DATABASE] Running Alembic migrations..." Cyan

        Push-Location $Backend

        try {
            & $Python -m alembic upgrade head

            if (-not $?) {
                throw "Alembic migration failed."
            }
        }
        finally {
            Pop-Location
        }

        Write-Status "[DATABASE] Migrations completed." Green
    }
}
else {
    Write-Status "[DATABASE DISABLED] DATABASE_URL is not configured." Yellow
}

# ---------------------------------------------------------
# Start backend
# ---------------------------------------------------------

$BackendProcess = $null

if (-not $ExistingBackendPid) {
    Write-Status "[STARTING] Backend..." Cyan

    $BackendStdout = Join-Path $Logs "backend.log"
    $BackendStderr = Join-Path $Logs "backend-error.log"

    Push-Location $Backend

    try {
        $BackendProcess = Start-Process `
            -FilePath $Python `
            -ArgumentList @(
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                "$BackendPort",
                "--workers",
                "1"
            ) `
            -WorkingDirectory $Backend `
            -PassThru `
            -WindowStyle Hidden `
            -RedirectStandardOutput $BackendStdout `
            -RedirectStandardError $BackendStderr
    }
    finally {
        Pop-Location
    }

    Set-Content `
        -Path (Join-Path $Pids "backend.pid") `
        -Value $BackendProcess.Id `
        -Encoding ASCII

    try {
        Wait-ForBackend $BackendProcess.Id $StartupTimeoutSeconds
    }
    catch {
        if ($BackendProcess -and -not $BackendProcess.HasExited) {
            Stop-Process -Id $BackendProcess.Id -Force -ErrorAction SilentlyContinue
        }

        Remove-Item (Join-Path $Pids "backend.pid") -Force `
            -ErrorAction SilentlyContinue

        throw
    }

    Write-Status "[READY] Backend PID $($BackendProcess.Id)" Green
}

# ---------------------------------------------------------
# Start frontend
# ---------------------------------------------------------

$FrontendProcess = $null

if (-not $ExistingFrontendPid) {
    Write-Status "[STARTING] Frontend..." Cyan

    $FrontendStdout = Join-Path $Logs "frontend.log"
    $FrontendStderr = Join-Path $Logs "frontend-error.log"

    try {
        $FrontendProcess = Start-Process `
            -FilePath $NodeCommand.Source `
            -ArgumentList @(
                $Vite,
                "--host",
                "127.0.0.1",
                "--port",
                "$FrontendPort",
                "--strictPort"
            ) `
            -WorkingDirectory $Frontend `
            -PassThru `
            -WindowStyle Hidden `
            -RedirectStandardOutput $FrontendStdout `
            -RedirectStandardError $FrontendStderr

        Set-Content `
            -Path (Join-Path $Pids "frontend.pid") `
            -Value $FrontendProcess.Id `
            -Encoding ASCII

        Wait-ForFrontend $FrontendProcess.Id $StartupTimeoutSeconds | Out-Null

        Write-Status "[READY] Frontend PID $($FrontendProcess.Id)" Green
    }
    catch {
        Write-Status "[FRONTEND START FAILED] $($_.Exception.Message)" Red

        # Stop only the frontend process created by this invocation.
        if ($FrontendProcess) {
            Stop-Process -Id $FrontendProcess.Id -Force -ErrorAction SilentlyContinue

            $Deadline = (Get-Date).AddSeconds(5)
            do {
                Start-Sleep -Milliseconds 250
                $FrontendAlive = Get-Process -Id $FrontendProcess.Id -ErrorAction SilentlyContinue
            } while ($FrontendAlive -and (Get-Date) -lt $Deadline)

            if (-not $FrontendAlive) {
                Remove-Item (Join-Path $Pids "frontend.pid") -Force -ErrorAction SilentlyContinue
            }
            else {
                Write-Status "[WARNING] Frontend process still exists; PID file retained." Yellow
            }
        }

        # Roll back only a backend started by this invocation.
        if ($BackendProcess) {
            Stop-Process -Id $BackendProcess.Id -Force -ErrorAction SilentlyContinue

            $Deadline = (Get-Date).AddSeconds(5)
            do {
                Start-Sleep -Milliseconds 250
                $BackendAlive = Get-Process -Id $BackendProcess.Id -ErrorAction SilentlyContinue
            } while ($BackendAlive -and (Get-Date) -lt $Deadline)

            if (-not $BackendAlive) {
                Remove-Item (Join-Path $Pids "backend.pid") -Force -ErrorAction SilentlyContinue
            }
            else {
                Write-Status "[WARNING] Backend process still exists; PID file retained." Yellow
            }
        }

        throw
    }
}
# ---------------------------------------------------------
# Save state
# ---------------------------------------------------------

@{
    project = "ChartAnalyzer"
    started_at = (Get-Date).ToString("o")
    backend_port = $BackendPort
    frontend_port = $FrontendPort
    database_enabled = [bool]$env:DATABASE_URL
} |
    ConvertTo-Json |
    Set-Content (Join-Path $State "runtime.json") -Encoding UTF8

Write-Status "`n========== START COMPLETED ==========" Green

Write-Host "Backend:  http://127.0.0.1:$BackendPort"
Write-Host "Health:   http://127.0.0.1:$BackendPort/api/v1/health"
Write-Host "API Docs: http://127.0.0.1:$BackendPort/docs"
Write-Host "Frontend: http://127.0.0.1:$FrontendPort"

if (-not $env:DATABASE_URL) {
    Write-Status "Database: DISABLED" Yellow
}
else {
    Write-Status "Database: CONFIGURED" Green
}
