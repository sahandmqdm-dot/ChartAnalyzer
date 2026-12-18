$ErrorActionPreference='Stop'
$Root='F:\TradingProjects\ChartAnalyzer'
$Main=Join-Path $Root 'frontend\src\main.tsx'
$Css=Join-Path $Root 'frontend\src\styles.css'
$ts=Get-Date -Format 'yyyyMMdd-HHmmss'
Copy-Item $Css "$Css.backup-layout-$ts"
$raw=Get-Content $Css -Raw
# The dashboard grid currently has min-width constraints and breakpoints that collapse it to two columns at 1320px.
# Replace only the appended dashboard section with a viewport-aware, intentionally wide terminal layout.
$marker='/* Dashboard structure: three-column working terminal */'
$idx=$raw.IndexOf($marker)
if($idx -lt 0){throw 'Dashboard CSS marker missing; aborting'}
$raw=$raw.Substring(0,$idx)
$raw += @'
/* Dashboard layout v2: viewport-scaled terminal proportions */
.dashboard-grid{
 display:grid;
 grid-template-columns:minmax(0,22fr) minmax(0,53fr) minmax(0,25fr);
 gap:clamp(10px,1.15vw,18px);
 align-items:start;
 margin-top:2px;
 width:100%;
}
.dashboard-column{display:flex;flex-direction:column;gap:clamp(10px,1.15vw,18px);min-width:0}
.dashboard-column>.panel{margin:0;min-width:0;width:100%;padding:clamp(12px,1.2vw,20px)}
.dashboard-column .stats-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin:12px 0}
.dashboard-column .stats-grid>div{padding:clamp(9px,.9vw,14px)}
.dashboard-column .stats-grid strong{font-size:clamp(13px,1.05vw,19px);overflow-wrap:anywhere}
.dashboard-column .stats-grid small{font-size:clamp(10px,.72vw,12px)}
.dashboard-column .section-heading{align-items:flex-start;gap:8px;flex-wrap:wrap}
.dashboard-column .section-heading h2{font-size:clamp(16px,1.3vw,22px)}
.dashboard-column .controls{align-items:end}
.dashboard-column .controls button{white-space:normal;min-height:38px}
.dashboard-column .table-wrap{max-width:100%;overflow:auto}
.dashboard-center{min-width:0}
.dashboard-center .chart-panel{padding:clamp(14px,1.45vw,24px)}
.dashboard-center .chart-wrap{width:100%;min-width:0}
.dashboard-center .chart-wrap svg{width:100%;min-height:clamp(280px,30vw,520px)}
.dashboard-left,.dashboard-right{min-width:0}
.dashboard-left .stats-grid strong,.dashboard-right .stats-grid strong{font-size:clamp(13px,1.05vw,19px)}
.shell{max-width:none;width:100%;padding-inline:clamp(14px,2vw,36px)}
@media(max-width:1500px){
 .dashboard-grid{grid-template-columns:minmax(0,21fr) minmax(0,51fr) minmax(0,28fr);gap:12px}
 .dashboard-column>.panel{padding:14px}
 .dashboard-center .chart-wrap svg{min-height:300px}
}
@media(max-width:1100px){
 .dashboard-grid{grid-template-columns:minmax(0,1fr) minmax(0,1.65fr)}
 .dashboard-right{grid-column:1/-1;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));align-items:start}
 .dashboard-right>.panel{margin:0}
}
@media(max-width:850px){
 .dashboard-grid{grid-template-columns:1fr}
 .dashboard-column,.dashboard-right{display:flex;grid-column:auto}
 .dashboard-center .chart-wrap svg{min-height:260px}
}
@media(max-width:600px){
 .dashboard-grid{gap:12px}
 .dashboard-column{gap:12px}
 .dashboard-column .panel{padding:14px}
 .dashboard-column .stats-grid{grid-template-columns:repeat(2,minmax(0,1fr))}
}
'@
Set-Content -Path $Css -Value $raw -Encoding utf8
Write-Host 'CSS dashboard layout v2 written.'
Write-Host '--- shell/grid dimensions CSS checks ---'
Select-String -Path $Css -Pattern 'dashboard-grid|shell\{|dashboard-center .chart-wrap svg|@media\(max-width:1100px\)' | Select-Object -Last 20
