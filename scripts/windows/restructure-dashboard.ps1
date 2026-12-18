$ErrorActionPreference='Stop'
$p='F:\TradingProjects\ChartAnalyzer\frontend\src\main.tsx'
Copy-Item $p ($p+'.backup-grid-'+(Get-Date -Format yyyyMMdd-HHmmss))
$lines=Get-Content $p
function FindLine([string]$needle,[int]$from=0){ for($i=$from;$i -lt $lines.Count;$i++){ if($lines[$i].Trim() -eq $needle.Trim()){ return $i } }; throw "Not found: $needle" }
$intro=FindLine '      </section>' (FindLine '      <section className="intro">')
$controls=FindLine '      <section className="panel">' ($intro+1)
$chart=FindLine '      <section className="panel chart-panel">' ($controls+1)
$overview=FindLine '      <section className="panel">' ($chart+1)
$history=FindLine '      <section className="panel">' ($overview+1)
$analysis=FindLine '      <section className="panel">' ($history+1)
$structure=FindLine '      <section className="panel">' ($analysis+1)
$risk=FindLine '      <section className="panel">' ($structure+1)
$tape=FindLine '      <section className="panel">' ($risk+1)
$heatmap=FindLine '      <section className="panel">' ($tape+1)
$blocks=@{}
$blocks.controls=$lines[($controls)..($chart-1)]
$blocks.chart=$lines[($chart)..($overview-1)]
$blocks.overview=$lines[($overview)..($history-1)]
$blocks.history=$lines[($history)..($analysis-1)]
$blocks.analysis=$lines[($analysis)..($structure-1)]
$blocks.structure=$lines[($structure)..($risk-1)]
$blocks.risk=$lines[($risk)..($tape-1)]
$blocks.tape=$lines[($tape)..($heatmap-1)]
$insert=@()
$insert+='      <div className="dashboard-grid">'
$insert+='        <div className="dashboard-column dashboard-left">'
$insert+=$blocks.overview
$insert+=$blocks.structure
$insert+='        </div>'
$insert+='        <div className="dashboard-column dashboard-center">'
$insert+=$blocks.controls
$insert+=$blocks.chart
$insert+=$blocks.history
$insert+=$blocks.analysis
$insert+='        </div>'
$insert+='        <div className="dashboard-column dashboard-right">'
$insert+=$blocks.risk
$insert+=$blocks.tape
$insert+='        </div>'
$insert+='      </div>'
$rebuilt=@()
$rebuilt+=$lines[0..($controls-1)]
$rebuilt+=$insert
$rebuilt+=$lines[$heatmap..($lines.Count-1)]
Set-Content $p $rebuilt -Encoding utf8
Write-Output "Grid JSX inserted; panel group boundaries: $controls/$chart/$overview/$history/$analysis/$structure/$risk/$tape/$heatmap"
Select-String -Path $p -Pattern 'dashboard-grid|dashboard-column|OBSERVED LIQUIDATION HEATMAP|STRATEGY RESEARCH'
