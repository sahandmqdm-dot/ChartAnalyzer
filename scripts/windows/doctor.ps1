$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$Python = Join-Path $Backend ".venv\Scripts\python.exe"
$EnvFile = Join-Path $Root ".env"
$Vite = Join-Path $Frontend "node_modules\vite\bin\vite.js"
$Tsc = Join-Path $Frontend "node_modules\typescript\bin\tsc"

$script:Passed = 0
$script:Warnings = 0
$script:Failed = 0

function Report {
    param(
        [string]$Name,
        [ValidateSet("PASS", "WARN", "FAIL")]
        [string]$Status,
        [string]$Detail = ""
    )

    switch ($Status) {
        "PASS" {
            $script:Passed++
            $Color = "Green"
        }
        "WARN" {
            $script:Warnings++
            $Color = "Yellow"
        }
        "FAIL" {
            $script:Failed++
            $Color = "Red"
        }
    }

    $Message = "[$Status] $Name"
    if ($Detail) { $Message += " - $Detail" }

    Write-Host $Message -ForegroundColor $Color
}

function Read-ProjectEnv {
    param([string]$Path)

    $Values = @{}

    if (-not (Test-Path $Path)) {
        return $Values
    }

    foreach ($Line in Get-Content $Path) {
        $Text = $Line.Trim()

        if (-not $Text -or $Text.StartsWith("#")) {
            continue
        }

        $Text = $Text -replace '^export\s+', ''

        if ($Text -match '^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
            $Key = $Matches[1]
            $Value = $Matches[2].Trim()

            if (
                ($Value.StartsWith('"') -and $Value.EndsWith('"')) -or
                ($Value.StartsWith("'") -and $Value.EndsWith("'"))
            ) {
                $Value = $Value.Substring(1, $Value.Length - 2)
            }

            $Values[$Key] = $Value
        }
    }

    return $Values
}

function Test-ProjectProcess {
    param(
        [int]$ProcessId,
        [string]$ExpectedExecutable,
        [string]$ExpectedArgument
    )

    if ($ProcessId -le 0) { return $false }

    try {
        $Info = Get-CimInstance Win32_Process `
            -Filter "ProcessId = $ProcessId" `
            -ErrorAction Stop

        if (-not $Info) { return $false }

        if (-not $Info.ExecutablePath) { return $false }

        if ($Info.ExecutablePath -ine $ExpectedExecutable) {
            return $false
        }

        if (-not $Info.CommandLine) { return $false }

        if ($Info.CommandLine.IndexOf(
            $ExpectedArgument,
            [StringComparison]::OrdinalIgnoreCase
        ) -lt 0) {
            return $false
        }

        return $true
    }
    catch {
        return $false
    }
}

function Test-ProcessDescendant {
    param(
        [int]$ProcessId,
        [int]$AncestorProcessId
    )

    if ($ProcessId -le 0 -or $AncestorProcessId -le 0) { return $false }
    $Current = $ProcessId

    for ($Depth = 0; $Depth -lt 8; $Depth++) {
        if ($Current -eq $AncestorProcessId) { return $true }
        try {
            $Info = Get-CimInstance Win32_Process -Filter "ProcessId = $Current" -ErrorAction Stop
            if (-not $Info -or [int]$Info.ParentProcessId -le 0) { return $false }
            $Current = [int]$Info.ParentProcessId
        }
        catch {
            return $false
        }
    }

    return $false
}
function Test-HttpEndpoint {
    param([string]$Uri)

    try {
        $Response = Invoke-WebRequest `
            -Uri $Uri `
            -UseBasicParsing `
            -TimeoutSec 4 `
            -ErrorAction Stop

        return ($Response.StatusCode -ge 200 -and $Response.StatusCode -lt 400)
    }
    catch {
        return $false
    }
}

function Test-Port {
    param([int]$Port)

    try {
        $Connections = @(
            Get-NetTCPConnection `
                -LocalPort $Port `
                -State Listen `
                -ErrorAction Stop
        )

        if ($Connections.Count -eq 0) {
            return @{ State = "FREE"; Connections = @() }
        }

        return @{ State = "LISTENING"; Connections = $Connections }
    }
    catch {
        $ErrorMessage = $_.Exception.Message

        if ($ErrorMessage -like "*No matching MSFT_NetTCPConnection objects found*") {
            return @{ State = "FREE"; Connections = @() }
        }

        return @{ State = "UNKNOWN"; Connections = @() }
    }
}

Write-Host ""
Write-Host "========== WINDOWS NATIVE DOCTOR v2 ==========" -ForegroundColor Cyan
Write-Host "Project: $Root"

Write-Host "`n========== PROJECT FILES ==========" -ForegroundColor Cyan

Report "Backend directory" $(if (Test-Path $Backend) { "PASS" } else { "FAIL" })
Report "Frontend directory" $(if (Test-Path $Frontend) { "PASS" } else { "FAIL" })
Report "Backend virtual environment" $(if (Test-Path $Python) { "PASS" } else { "FAIL" })
Report "Frontend node_modules" $(if (Test-Path (Join-Path $Frontend "node_modules")) { "PASS" } else { "FAIL" })
Report "Vite executable" $(if (Test-Path $Vite) { "PASS" } else { "FAIL" })
Report "TypeScript executable" $(if (Test-Path $Tsc) { "PASS" } else { "FAIL" })

Write-Host "`n========== TOOLCHAIN ==========" -ForegroundColor Cyan

if (Test-Path $Python) {
    try {
        $PythonVersion = (& $Python -c "import sys; print('.'.join(map(str, sys.version_info[:3])))" 2>&1 | Out-String).Trim()

        if ($LASTEXITCODE -eq 0 -and [version]$PythonVersion -ge [version]"3.12") {
            Report "Python >= 3.12" "PASS" $PythonVersion
        }
        else {
            Report "Python >= 3.12" "FAIL" $PythonVersion
        }
    }
    catch {
        Report "Python version" "FAIL" $_.Exception.Message
    }

    $ImportCode = "import fastapi, uvicorn, sqlalchemy, alembic, httpx, pydantic_settings"
    & $Python -c $ImportCode *> $null

    if ($LASTEXITCODE -eq 0) {
        Report "Backend core dependencies" "PASS"
    }
    else {
        Report "Backend core dependencies" "FAIL" "One or more imports failed"
    }

    & $Python -m pytest --version *> $null
    if ($LASTEXITCODE -eq 0) {
        Report "Pytest" "PASS"
    }
    else {
        Report "Pytest" "FAIL" "Unavailable"
    }

    & $Python -m ruff --version *> $null
    if ($LASTEXITCODE -eq 0) {
        Report "Ruff" "PASS"
    }
    else {
        Report "Ruff" "WARN" "Unavailable"
    }
}

$NodeCommand = Get-Command node -ErrorAction SilentlyContinue

if ($NodeCommand) {
    Report "Node.js" "PASS" ((& node --version 2>&1 | Out-String).Trim())
}
else {
    Report "Node.js" "FAIL" "Not found"
}

$NpmCommand = Get-Command npm -ErrorAction SilentlyContinue

if ($NpmCommand) {
    Report "npm" "PASS" ((& npm --version 2>&1 | Out-String).Trim())
}
else {
    Report "npm" "FAIL" "Not found"
}

Write-Host "`n========== FRONTEND DEPENDENCIES ==========" -ForegroundColor Cyan

if ($NodeCommand -and (Test-Path $Vite)) {
    & node $Vite --version *> $null
    if ($LASTEXITCODE -eq 0) {
        Report "Vite" "PASS"
    }
    else {
        Report "Vite" "FAIL"
    }
}

if ($NodeCommand -and (Test-Path $Tsc)) {
    & node $Tsc --version *> $null
    if ($LASTEXITCODE -eq 0) {
        Report "TypeScript" "PASS"
    }
    else {
        Report "TypeScript" "FAIL"
    }
}

Write-Host "`n========== ENVIRONMENT ==========" -ForegroundColor Cyan

$EnvValues = Read-ProjectEnv $EnvFile
$BackendPort = 8010
$ConfiguredBackendPort = [string]$EnvValues["CHARTANALYZER_BACKEND_PORT"]
if ($ConfiguredBackendPort) {
    $ParsedBackendPort = 0
    if ([int]::TryParse($ConfiguredBackendPort, [ref]$ParsedBackendPort) -and
        $ParsedBackendPort -ge 1024 -and $ParsedBackendPort -le 65535) {
        $BackendPort = $ParsedBackendPort
    } else {
        Report "Backend port configuration" "FAIL" "CHARTANALYZER_BACKEND_PORT must be 1024..65535"
    }
}

Report ".env file" $(if (Test-Path $EnvFile) { "PASS" } else { "FAIL" })

$Secret = [string]$EnvValues["APP_SECRET"]

if ($Secret.Length -ge 32) {
    Report "APP_SECRET length" "PASS" "At least 32 characters"
}
else {
    Report "APP_SECRET length" "FAIL" "Missing or too short"
}

$AppEnvironment = [string]$EnvValues["APP_ENV"]
if (-not $AppEnvironment) { $AppEnvironment = "development" }

if ($AppEnvironment -in @("development", "testing", "production")) {
    Report "APP_ENV" "PASS" $AppEnvironment
}
else {
    Report "APP_ENV" "WARN" "Unusual value"
}

$MarketProvider = [string]$EnvValues["MARKET_DATA_PROVIDER"]
if (-not $MarketProvider) { $MarketProvider = "nobitex_spot" }

if ($MarketProvider -in @("nobitex_spot", "bybit_spot", "atlas_gateway_spot")) {
    Report "Spot provider" "PASS" $MarketProvider
}
else {
    Report "Spot provider" "FAIL" $MarketProvider
}

$FuturesProvider = [string]$EnvValues["FUTURES_MARKET_DATA_PROVIDER"]
if (-not $FuturesProvider) { $FuturesProvider = "okx_linear" }

if ($FuturesProvider -in @("okx_linear", "bybit_linear")) {
    Report "Futures provider" "PASS" $FuturesProvider
}
else {
    Report "Futures provider" "FAIL" $FuturesProvider
}

if ($AppEnvironment -eq "production") {
    $AdminPassword = [string]$EnvValues["ADMIN_PASSWORD"]

    if ($AdminPassword.Length -ge 16) {
        Report "Production ADMIN_PASSWORD" "PASS"
    }
    else {
        Report "Production ADMIN_PASSWORD" "FAIL" "At least 16 characters required"
    }
}

$DatabaseUrl = [string]$EnvValues["DATABASE_URL"]

if ($DatabaseUrl) {
    if ($DatabaseUrl -match '^postgres(?:ql)?(?:\+asyncpg)?://') {
        Report "DATABASE_URL format" "PASS" "PostgreSQL URL detected"
    }
    else {
        Report "DATABASE_URL format" "WARN" "Unexpected URL format"
    }
}
else {
    Report "Database configuration" "WARN" "DATABASE_URL not configured; database disabled"
}

Write-Host "`n========== RUNTIME AND SCRIPTS ==========" -ForegroundColor Cyan

foreach ($RelativePath in @("runtime\logs", "runtime\pids", "runtime\state")) {
    $FullPath = Join-Path $Root $RelativePath

    if (Test-Path $FullPath) {
        Report $RelativePath "PASS"
    }
    else {
        Report $RelativePath "WARN" "Created by start.ps1 when needed"
    }
}

foreach ($ScriptName in @("start.ps1", "stop.ps1", "doctor.ps1")) {
    $Path = Join-Path $PSScriptRoot $ScriptName

    if (Test-Path $Path) {
        Report $ScriptName "PASS"
    }
    else {
        Report $ScriptName "FAIL"
    }
}

Write-Host "`n========== PROCESS OWNERSHIP ==========" -ForegroundColor Cyan

$PidDir = Join-Path $Root "runtime\pids"

foreach ($Service in @(
    @{ Name = "Backend"; File = "backend.pid"; Executable = $Python; Argument = "-m uvicorn app.main:app" },
    @{ Name = "Frontend"; File = "frontend.pid"; Executable = $(if ($NodeCommand) { $NodeCommand.Source } else { "" }); Argument = $Vite }
)) {
    $PidFile = Join-Path $PidDir $Service.File

    if (-not (Test-Path $PidFile)) {
        Report "$($Service.Name) process" "WARN" "Not started"
        continue
    }

    try {
        $ServicePid = [int](Get-Content $PidFile -Raw).Trim()

        if (Test-ProjectProcess $ServicePid $Service.Executable $Service.Argument) {
            Report "$($Service.Name) PID ownership" "PASS" "PID $ServicePid"
        }
        else {
            Report "$($Service.Name) PID ownership" "WARN" "PID file does not match expected process"
        }
    }
    catch {
        Report "$($Service.Name) PID file" "WARN" "Invalid or unreadable"
    }
}

Write-Host "`n========== HTTP HEALTH ==========" -ForegroundColor Cyan

if (Test-HttpEndpoint "http://127.0.0.1:$BackendPort/api/v1/health") {
    Report "Backend HTTP health" "PASS"
}
else {
    Report "Backend HTTP health" "WARN" "Not responding"
}

if (Test-HttpEndpoint "http://127.0.0.1:5173/") {
    Report "Frontend HTTP health" "PASS"
}
else {
    Report "Frontend HTTP health" "WARN" "Not responding"
}

Write-Host "`n========== PORT INSPECTION ==========" -ForegroundColor Cyan

foreach ($Port in @($BackendPort, 5173)) {
    $Result = Test-Port $Port

    if ($Result.State -eq "FREE") {
        Report "Port $Port" "PASS" "Available"
        continue
    }

    if ($Result.State -eq "UNKNOWN") {
        Report "Port $Port" "WARN" "Could not inspect port"
        continue
    }

    if ($Port -eq $BackendPort) {
        $ServiceName = "Backend"
        $ServicePidFile = Join-Path $PidDir "backend.pid"
        $ServiceExecutable = $Python
        $ServiceArgument = "-m uvicorn app.main:app"
    }
    else {
        $ServiceName = "Frontend"
        $ServicePidFile = Join-Path $PidDir "frontend.pid"
        $ServiceExecutable = if ($NodeCommand) { $NodeCommand.Source } else { "" }
        $ServiceArgument = $Vite
    }

    $ExpectedPid = 0
    if (Test-Path $ServicePidFile) {
        try { $ExpectedPid = [int](Get-Content $ServicePidFile -Raw).Trim() } catch { $ExpectedPid = 0 }
    }

    foreach ($Connection in $Result.Connections) {
        if (
            $ExpectedPid -gt 0 -and
            ((Test-ProjectProcess $ExpectedPid $ServiceExecutable $ServiceArgument) -and (Test-ProcessDescendant $Connection.OwningProcess $ExpectedPid))
        ) {
            Report "Port $Port" "PASS" "Owned by $ServiceName PID $ExpectedPid"
        }
        else {
            Report "Port $Port" "WARN" "Listening by unexpected PID $($Connection.OwningProcess)"
        }
    }
}

Write-Host "`n========== DOCTOR SUMMARY ==========" -ForegroundColor Cyan
Write-Host "PASS: $script:Passed" -ForegroundColor Green
Write-Host "WARN: $script:Warnings" -ForegroundColor Yellow
Write-Host "FAIL: $script:Failed" -ForegroundColor Red

if ($script:Failed -gt 0) {
    Write-Host "Doctor result: ATTENTION REQUIRED" -ForegroundColor Red
}
elseif ($script:Warnings -gt 0) {
    Write-Host "Doctor result: READY WITH WARNINGS" -ForegroundColor Yellow
}
else {
    Write-Host "Doctor result: READY" -ForegroundColor Green
}

Write-Host "`nRead-only check completed. No processes or project settings were modified."
