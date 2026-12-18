$ErrorActionPreference = "Stop"
Start-Service -Name vmcompute -ErrorAction Stop
$status = (Get-Service -Name vmcompute).Status.ToString()
Set-Content -LiteralPath "F:\TradingProjects\ChartAnalyzer\runtime\vmcompute-status.txt" -Value $status -Encoding ASCII
