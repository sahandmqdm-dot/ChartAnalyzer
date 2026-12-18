$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Pids = Join-Path $Root "runtime\pids"
$StateFile = Join-Path $Root "runtime\state\runtime.json"

$Python = Join-Path $Root "backend\.venv\Scripts\python.exe"
$NodeCommand = Get-Command node -ErrorAction SilentlyContinue
$Vite = Join-Path $Root "frontend\node_modules\vite\bin\vite.js"

$Failures = 0

function Get-ProjectProcess {
    param(
        [int]$ProcessId,
        [string]$ExpectedExecutable,
        [string]$ExpectedArgument
    )

    $Info = Get-CimInstance Win32_Process `
        -Filter "ProcessId = $ProcessId" `
        -ErrorAction SilentlyContinue

    if (-not $Info) {
        return $null
    }

    if (
        -not $ExpectedExecutable -or
        $Info.ExecutablePath -ine $ExpectedExecutable -or
        $Info.CommandLine -notlike "*$ExpectedArgument*"
    ) {
        return $null
    }

    return $Info
}

function Stop-ProjectProcess {
    param(
        [string]$Name,
        [string]$ExpectedExecutable,
        [string]$ExpectedArgument
    )

    $PidFile = Join-Path $Pids "$Name.pid"

    if (-not (Test-Path $PidFile)) {
        Write-Host "[NOT RUNNING] $Name" -ForegroundColor Yellow
        return
    }

    try {
        $Value = (Get-Content $PidFile -Raw).Trim()
    }
    catch {
        Write-Host "[READ ERROR] $Name PID file retained." -ForegroundColor Red
        $script:Failures++
        return
    }

    $ProcessId = 0

    if (-not [int]::TryParse($Value, [ref]$ProcessId) -or $ProcessId -le 0) {
        Write-Host "[INVALID PID] $Name - PID file retained." -ForegroundColor Red
        $script:Failures++
        return
    }

    $Info = Get-ProjectProcess $ProcessId $ExpectedExecutable $ExpectedArgument

    if (-not $Info) {
        $AnyProcess = Get-CimInstance Win32_Process `
            -Filter "ProcessId = $ProcessId" `
            -ErrorAction SilentlyContinue

        if ($AnyProcess) {
            Write-Host "[SAFETY BLOCK] PID $ProcessId is not verified as $Name. PID file retained." -ForegroundColor Red
            $script:Failures++
            return
        }

        Remove-Item $PidFile -Force
        Write-Host "[CLEANED] Stale $Name PID file." -ForegroundColor Yellow
        return
    }

    # Stop only child processes launched for this same project entrypoint.
    # Desktop Commander may leave a Python/Node child after the PID-file launcher exits.
    $ChildProcesses = @(Get-CimInstance Win32_Process | Where-Object {
        $_.ParentProcessId -eq $ProcessId -and
        $_.CommandLine -like "*$ExpectedArgument*" -and
        ($_.CommandLine -like "*$Root*" -or $Name -eq "backend" -or $Name -eq "frontend")
    })

    try {
        foreach ($Child in $ChildProcesses) {
            Stop-Process -Id $Child.ProcessId -Force -ErrorAction SilentlyContinue
        }
        Stop-Process -Id $ProcessId -ErrorAction Stop

        $Deadline = (Get-Date).AddSeconds(10)

        do {
            Start-Sleep -Milliseconds 250
            $Remaining = Get-ProjectProcess $ProcessId $ExpectedExecutable $ExpectedArgument
        } while ($Remaining -and (Get-Date) -lt $Deadline)

        if ($Remaining) {
            # Revalidate ownership immediately before force termination.
            $StillOwned = Get-ProjectProcess $ProcessId $ExpectedExecutable $ExpectedArgument

            if ($StillOwned) {
                Stop-Process -Id $ProcessId -Force -ErrorAction Stop
            }
        }

        $Deadline = (Get-Date).AddSeconds(5)

        do {
            Start-Sleep -Milliseconds 250
            $AnyRemaining = Get-CimInstance Win32_Process `
                -Filter "ProcessId = $ProcessId" `
                -ErrorAction SilentlyContinue
        } while ($AnyRemaining -and (Get-Date) -lt $Deadline)

        if ($AnyRemaining) {
            Write-Host "[STOP FAILED] $Name PID $ProcessId remains. PID file retained." -ForegroundColor Red
            $script:Failures++
            return
        }

        Remove-Item $PidFile -Force
        Write-Host "[STOPPED] $Name PID $ProcessId" -ForegroundColor Green
    }
    catch {
        Write-Host "[STOP ERROR] $Name PID $ProcessId : $($_.Exception.Message)" -ForegroundColor Red
        $script:Failures++
    }
}

Write-Host "`n========== CHARTANALYZER STOP ==========" -ForegroundColor Cyan

if (-not (Test-Path $Pids)) {
    Write-Host "No runtime PID directory." -ForegroundColor Yellow
    exit 0
}

Stop-ProjectProcess `
    -Name "frontend" `
    -ExpectedExecutable $(if ($NodeCommand) { $NodeCommand.Source } else { "" }) `
    -ExpectedArgument $Vite

Stop-ProjectProcess `
    -Name "backend" `
    -ExpectedExecutable $Python `
    -ExpectedArgument "-m uvicorn app.main:app"

$RemainingPidFiles = @(
    Get-ChildItem $Pids -Filter "*.pid" -File -ErrorAction SilentlyContinue
)

if ($RemainingPidFiles.Count -eq 0 -and $Failures -eq 0) {
    if (Test-Path $StateFile) {
        Remove-Item $StateFile -Force
        Write-Host "[CLEANED] Runtime state." -ForegroundColor Yellow
    }
}
else {
    Write-Host "[WARNING] Runtime state retained." -ForegroundColor Yellow

    foreach ($PidFile in $RemainingPidFiles) {
        Write-Host "Remaining PID file: $($PidFile.Name)" -ForegroundColor Yellow
    }
}

if ($Failures -gt 0) {
    Write-Host "`nSTOP COMPLETED WITH $Failures ERROR(S)." -ForegroundColor Red
    exit 1
}

Write-Host "`n========== STOP COMPLETED ==========" -ForegroundColor Green
exit 0
