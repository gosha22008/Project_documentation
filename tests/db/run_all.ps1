param(
  [switch]$Recreate,
  [switch]$Stop,
  [string]$Container = 'pd-pg-test',
  [int]$Port = 55432
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)

if ($Stop) {
  docker rm -f $Container 2>$null | Out-Null
  Write-Output "container $Container removed"
  exit 0
}

$exists = (docker ps -a --format '{{.Names}}') -contains $Container
if ($exists -and $Recreate) {
  docker rm -f $Container | Out-Null
  $exists = $false
}

if (-not $exists) {
  docker run -d --name $Container `
    -e POSTGRES_PASSWORD=postgres `
    -e POSTGRES_DB=pdtest `
    -p "${Port}:5432" `
    --mount "type=bind,source=$root,target=/work" `
    pgvector/pgvector:pg16 | Out-Null
}

$ready = $false
for ($i = 0; $i -lt 60; $i++) {
  docker exec $Container pg_isready -U postgres -d pdtest 2>$null | Out-Null
  if ($LASTEXITCODE -eq 0) { $ready = $true; break }
  Start-Sleep -Seconds 1
}
if (-not $ready) { throw 'postgres did not become ready' }

function Invoke-Sql {
  param([string]$RelativePath)
  Write-Output "=== $RelativePath ==="
  docker exec -e PGPASSWORD=postgres $Container psql -v ON_ERROR_STOP=1 -q -U postgres -d pdtest -f "/work/$RelativePath"
  if ($LASTEXITCODE -ne 0) { throw "SQL failed: $RelativePath" }
}

$hasSchema = docker exec -e PGPASSWORD=postgres $Container psql -tA -U postgres -d pdtest -c "select to_regclass('public.projects') is not null" 2>$null
if ($hasSchema.Trim() -eq 'f') {
  Invoke-Sql 'tests/db/00_stub_supabase.sql'
  Invoke-Sql 'architecture/01_schema.sql'
  Invoke-Sql 'architecture/02_versioning.sql'
  Invoke-Sql 'architecture/03_fixes.sql'
  Invoke-Sql 'architecture/04_fixes.sql'
  Invoke-Sql 'tests/db/10_smoke.sql'
  Invoke-Sql 'tests/db/80_fixes4.sql'
  Invoke-Sql 'tests/db/20_versioning_assert.sql'
} else {
  Write-Output 'schema already present, skipping bootstrap'
}

Write-Output '=== container ready ==='
docker ps --filter "name=$Container" --format '{{.Names}} {{.Status}} {{.Ports}}'
