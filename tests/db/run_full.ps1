param(
  [string]$Container = 'pd-pg-test',
  [string]$Db = 'pd_final'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$logDir = Join-Path $PSScriptRoot 'logs'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null

if (-not ((docker ps --format '{{.Names}}') -contains $Container)) {
  throw "container $Container is not running; start it with tests/db/run_all.ps1 -Recreate"
}

function Invoke-Psql {
  param([string]$File, [string]$LogName)
  $log = Join-Path $logDir $LogName
  $previous = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  docker exec -e PGPASSWORD=postgres $Container psql -q -v ON_ERROR_STOP=1 -U postgres -d $Db -f "/work/$File" 2>&1 | Out-File -FilePath $log -Encoding utf8
  $code = $LASTEXITCODE
  $ErrorActionPreference = $previous
  if ($code -ne 0) {
    Get-Content -LiteralPath $log | Select-Object -Last 50
    throw "SQL failed: $File"
  }
  $res = Select-String -LiteralPath $log -Pattern 'RESULT:'
  if ($res) { Write-Output "$File -> $($res.Line.Trim())" } else { Write-Output "$File -> ok" }
}

$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
docker exec -e PGPASSWORD=postgres $Container dropdb -U postgres --if-exists $Db 2>&1 | Out-Null
docker exec -e PGPASSWORD=postgres $Container createdb -U postgres $Db 2>&1 | Out-Null
$createdbCode = $LASTEXITCODE
$ErrorActionPreference = $prevEap
if ($createdbCode -ne 0) { throw "cannot create database $Db" }

foreach ($file in @(
  'tests/db/00_stub_supabase.sql',
  'architecture/01_schema.sql',
  'architecture/02_versioning.sql',
  'architecture/03_fixes.sql',
  'architecture/04_fixes.sql'
)) {
  Invoke-Psql -File $file -LogName ("bootstrap_" + [IO.Path]::GetFileName($file) + '.log')
}

foreach ($file in @(
  'tests/db/80_fixes4.sql',
  'tests/db/40_constraints.sql',
  'tests/db/50_rls.sql',
  'tests/db/61_catalog_claims.sql',
  'tests/db/71_scale.sql'
)) {
  Invoke-Psql -File $file -LogName ([IO.Path]::GetFileName($file) + '.log')
}

Write-Output "database=$Db ready; logs=$logDir"
