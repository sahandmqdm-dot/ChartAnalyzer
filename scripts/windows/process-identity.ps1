

function Test-ProjectUtcTimestamp {
    [CmdletBinding()]
    param(
        [AllowNull()]
        [string]$Value
    )

    if ([string]::IsNullOrWhiteSpace($Value)) {
        return $false
    }

    if (-not $Value.EndsWith(
        "Z",
        [StringComparison]::Ordinal
    )) {
        return $false
    }

    $Parsed = [DateTimeOffset]::MinValue

    $Valid = [DateTimeOffset]::TryParseExact(
        $Value,
        "o",
        [Globalization.CultureInfo]::InvariantCulture,
        [Globalization.DateTimeStyles]::None,
        [ref]$Parsed
    )

    if (-not $Valid) {
        return $false
    }

    if ($Parsed.Offset -ne [TimeSpan]::Zero) {
        return $false
    }

    return $true
}

function Write-ProjectProcessMetadata {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)]
        [string]$Path,

        [Parameter(Mandatory)]
        [hashtable]$Metadata
    )

    $Required = @(
        "schema_version",
        "service",
        "process_id",
        "created_at_utc",
        "executable_path",
        "command_line",
        "working_directory",
        "project_root",
        "expected_argument"
    )

    foreach ($Field in $Required) {
        if (-not $Metadata.ContainsKey($Field)) {
            throw "Missing process metadata field: $Field"
        }

        if ($null -eq $Metadata[$Field] -or
            [string]::IsNullOrWhiteSpace([string]$Metadata[$Field])) {
            throw "Empty process metadata field: $Field"
        }
    }

    if ([int]$Metadata.schema_version -ne 2) {
        throw "Unsupported process metadata schema."
    }

    if ($Metadata.service -notin @("backend", "frontend")) {
        throw "Invalid service name."
    }

    $ParsedPid = 0

    if (-not [int]::TryParse(
        [string]$Metadata.process_id,
        [ref]$ParsedPid
    ) -or $ParsedPid -le 0) {
        throw "Invalid process ID."
    }

    if (-not (Test-ProjectUtcTimestamp -Value ([string]$Metadata.created_at_utc))) {
        throw "Invalid process creation timestamp."
    }

    $Directory = Split-Path -Parent $Path

    if (-not $Directory) {
        throw "Metadata destination directory is invalid."
    }

    New-Item -ItemType Directory -Force -Path $Directory |
        Out-Null

    $TemporaryPath = Join-Path $Directory (
        [IO.Path]::GetFileName($Path) + "." +
        [guid]::NewGuid().ToString("N") + ".tmp"
    )

    try {
        $Json = $Metadata | ConvertTo-Json -Depth 6

        Set-Content `
            -LiteralPath $TemporaryPath `
            -Value $Json `
            -Encoding UTF8

        Move-Item `
            -LiteralPath $TemporaryPath `
            -Destination $Path `
            -Force `
            -ErrorAction Stop
    }
    finally {
        if (Test-Path -LiteralPath $TemporaryPath) {
            Remove-Item -LiteralPath $TemporaryPath -Force
        }
    }
}

function Read-ProjectProcessMetadata {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)]
        [string]$Path
    )

    if (-not (Test-Path -LiteralPath $Path)) {
        return [PSCustomObject]@{
            Status = "NOT_FOUND"
            Metadata = $null
            Error = $null
        }
    }

    try {
        $Raw = Get-Content `
            -LiteralPath $Path `
            -Raw `
            -ErrorAction Stop
    }
    catch {
        return [PSCustomObject]@{
            Status = "ERROR"
            Metadata = $null
            Error = $_.Exception.Message
        }
    }

    if ([string]::IsNullOrWhiteSpace($Raw)) {
        return [PSCustomObject]@{
            Status = "ERROR"
            Metadata = $null
            Error = "Metadata file is empty."
        }
    }

    if ($Raw.Trim() -match '^[0-9]+$') {
        return [PSCustomObject]@{
            Status = "LEGACY_UNVERIFIED"
            Metadata = $null
            Error = "Legacy numeric PID cannot establish process identity."
        }
    }

    try {
        $Data = ConvertFrom-Json `
            -InputObject $Raw `
            -AsHashtable `
            -DateKind String `
            -ErrorAction Stop
    }
    catch {
        return [PSCustomObject]@{
            Status = "ERROR"
            Metadata = $null
            Error = "Invalid JSON: $($_.Exception.Message)"
        }
    }

    if ($Data -isnot [System.Collections.IDictionary]) {
        return [PSCustomObject]@{
            Status = "ERROR"
            Metadata = $null
            Error = "Metadata root must be a JSON object."
        }
    }

    $Required = @(
        "schema_version",
        "service",
        "process_id",
        "created_at_utc",
        "executable_path",
        "command_line",
        "working_directory",
        "project_root",
        "expected_argument"
    )

    foreach ($Field in $Required) {
        if (-not $Data.Contains($Field) -or
            $null -eq $Data[$Field] -or
            [string]::IsNullOrWhiteSpace([string]$Data[$Field])) {

            return [PSCustomObject]@{
                Status = "ERROR"
                Metadata = $null
                Error = "Missing or empty field: $Field"
            }
        }
    }

    if ([string]$Data.schema_version -ne "2") {
        return [PSCustomObject]@{
            Status = "ERROR"
            Metadata = $null
            Error = "Unsupported schema version."
        }
    }

    if ($Data.service -notin @("backend", "frontend")) {
        return [PSCustomObject]@{
            Status = "ERROR"
            Metadata = $null
            Error = "Invalid service name."
        }
    }

    $ParsedPid = 0

    if (-not [int]::TryParse(
        [string]$Data.process_id,
        [ref]$ParsedPid
    ) -or $ParsedPid -le 0) {

        return [PSCustomObject]@{
            Status = "ERROR"
            Metadata = $null
            Error = "Invalid process ID."
        }
    }

    if (-not (Test-ProjectUtcTimestamp -Value ([string]$Data.created_at_utc))) {
        return [PSCustomObject]@{
            Status = "ERROR"
            Metadata = $null
            Error = "Invalid creation timestamp."
        }
    }

    return [PSCustomObject]@{
        Status = "FOUND"
        Metadata = $Data
        Error = $null
    }
}

function Get-ProjectProcessIdentity {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)]
        [System.Collections.IDictionary]$Metadata
    )

    $Required = @(
        "process_id",
        "created_at_utc",
        "executable_path",
        "project_root",
        "expected_argument"
    )

    foreach ($Field in $Required) {
        if (-not $Metadata.Contains($Field) -or
            [string]::IsNullOrWhiteSpace([string]$Metadata[$Field])) {

            return [PSCustomObject]@{
                Status = "ERROR"
                Process = $null
                Error = "Missing identity field: $Field"
            }
        }
    }

    $ProcessId = 0

    if (-not [int]::TryParse(
        [string]$Metadata.process_id,
        [ref]$ProcessId
    ) -or $ProcessId -le 0) {

        return [PSCustomObject]@{
            Status = "ERROR"
            Process = $null
            Error = "Invalid process ID."
        }
    }

    try {
        $Info = Get-CimInstance `
            -ClassName Win32_Process `
            -Filter "ProcessId = $ProcessId" `
            -ErrorAction Stop
    }
    catch {
        return [PSCustomObject]@{
            Status = "ERROR"
            Process = $null
            Error = "CIM query failed: $($_.Exception.Message)"
        }
    }

    if ($null -eq $Info) {
        return [PSCustomObject]@{
            Status = "NOT_FOUND"
            Process = $null
            Error = $null
        }
    }

    if ([string]::IsNullOrWhiteSpace([string]$Info.ExecutablePath) -or
        [string]::IsNullOrWhiteSpace([string]$Info.CommandLine) -or
        $null -eq $Info.CreationDate) {

        return [PSCustomObject]@{
            Status = "ERROR"
            Process = $Info
            Error = "CIM returned incomplete process metadata."
        }
    }

    if ($Info.ExecutablePath -ine [string]$Metadata.executable_path) {
        return [PSCustomObject]@{
            Status = "ERROR"
            Process = $Info
            Error = "Executable path mismatch."
        }
    }

    $CommandLine = [string]$Info.CommandLine

    if ([string]::IsNullOrWhiteSpace([string]$Metadata.command_line)) {
        return [PSCustomObject]@{
            Status = "ERROR"
            Process = $Info
            Error = "Stored command line is missing."
        }
    }

    if (-not [string]::Equals(
        $CommandLine.Trim(),
        ([string]$Metadata.command_line).Trim(),
        [StringComparison]::OrdinalIgnoreCase
    )) {
        return [PSCustomObject]@{
            Status = "ERROR"
            Process = $Info
            Error = "Command-line identity mismatch."
        }
    }

    if ($CommandLine.IndexOf(
        [string]$Metadata.expected_argument,
        [StringComparison]::OrdinalIgnoreCase
    ) -lt 0) {
        return [PSCustomObject]@{
            Status = "ERROR"
            Process = $Info
            Error = "Expected command-line argument not found."
        }
    }

    if ($CommandLine.IndexOf(
        [string]$Metadata.project_root,
        [StringComparison]::OrdinalIgnoreCase
    ) -lt 0) {
        return [PSCustomObject]@{
            Status = "ERROR"
            Process = $Info
            Error = "Project root not found in command line."
        }
    }

    try {
        $ActualDate = ([datetime]$Info.CreationDate).ToUniversalTime()
        $ExpectedDate = ([datetime]$Metadata.created_at_utc).ToUniversalTime()
    }
    catch {
        return [PSCustomObject]@{
            Status = "ERROR"
            Process = $Info
            Error = "Creation timestamp conversion failed."
        }
    }

    if ($ActualDate.Ticks -ne $ExpectedDate.Ticks) {
        return [PSCustomObject]@{
            Status = "ERROR"
            Process = $Info
            Error = "Process creation timestamp mismatch."
        }
    }

    return [PSCustomObject]@{
        Status = "FOUND"
        Process = $Info
        Error = $null
    }
}
