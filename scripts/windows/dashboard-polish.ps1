$ErrorActionPreference='Stop'
$p='F:\TradingProjects\ChartAnalyzer\frontend\src\main.tsx'
$c=Get-Content $p -Raw
$rep=[char]0xFFFD
$c=$c.Replace('Loading'+$rep+'??','Loading...')
$c=$c.Replace('Loading'+$rep+'?','Loading...')
$c=$c.Replace('Analyzing'+$rep+'??','Analyzing...')
$c=$c.Replace('Please wait'+$rep+'??','Please wait...')
$c=$c.Replace('candles '+$rep+' provider','candles Â· provider')
$c=$c.Replace('Read-only '+$rep+' No trading','Read-only Â· No trading')
$c=$c.Replace('Read-only '+$rep+' Futures','Read-only Â· Futures')
$c=$c.Replace('A'+$rep+' ','Â· ')
$c=$c.Replace('Historical '+$rep+' Read-only','Historical Â· Read-only')
$c=$c.Replace('Rule-based '+$rep+' Not a trade signal','Rule-based Â· Not a trade signal')
$c=$c.Replace('Closed Mark Price candles '+$rep+' Rule-based','Closed Mark Price candles Â· Rule-based')
$c=$c.Replace('Estimate only '+$rep+' No orders','Estimate only Â· No orders')
$c=$c.Replace('Historical events '+$rep+' Not predictive','Historical events Â· Not predictive')
$c=$c.Replace('Descriptive '+$rep+' Not a forecast','Descriptive Â· Not a forecast')
$c=$c.Replace('Long-only '+$rep+' Historical data','Long-only Â· Historical data')
$c=$c.Replace('ChartAnalyzer Next '+$rep+' Local quantitative research MVP '+$rep+' Market data','ChartAnalyzer Next Â· Local quantitative research MVP Â· Market data')
Set-Content $p $c -Encoding utf8
$css='F:\TradingProjects\ChartAnalyzer\frontend\src\styles.css'
$grid=@'
/* Dashboard structure: three-column working terminal */
.dashboard-grid{display:grid;grid-template-columns:minmax(245px,.82fr) minmax(430px,1.42fr) minmax(280px,.92fr);gap:16px;align-items:start;margin-top:2px}
.dashboard-column{display:flex;flex-direction:column;gap:16px;min-width:0}
.dashboard-column>.panel{margin:0;min-width:0}
.dashboard-center .chart-panel{order:0}
.dashboard-center .controls{align-items:flex-end}
.dashboard-column .stats-grid{grid-template-columns:repeat(2,minmax(0,1fr))}
.dashboard-column .section-heading{align-items:flex-start}
.dashboard-column .controls button{white-space:normal;min-height:38px}
.dashboard-column .table-wrap{max-width:100%;overflow:auto}
.dashboard-left .stats-grid strong,.dashboard-right .stats-grid strong{font-size:clamp(13px,1vw,18px)}
@media(max-width:1320px){.dashboard-grid{grid-template-columns:minmax(240px,.85fr) minmax(400px,1.25fr)}.dashboard-right{grid-column:1/-1;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));align-items:start}.dashboard-right>.panel{margin:0}}
@media(max-width:980px){.dashboard-grid{grid-template-columns:1fr}.dashboard-column,.dashboard-right{display:flex;grid-column:auto}.dashboard-center .chart-panel .chart-wrap svg{min-height:260px}}
@media(max-width:600px){.dashboard-grid{gap:12px}.dashboard-column{gap:12px}.dashboard-column .stats-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.dashboard-column .panel{padding:14px}}
'@
Add-Content $css $grid -Encoding utf8
Write-Output 'Text cleanup and 3-column CSS applied.'
