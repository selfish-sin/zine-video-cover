$ErrorActionPreference = "Stop"

$demoDir  = Split-Path -Parent $MyInvocation.MyCommand.Path
$skillDir = Split-Path -Parent (Split-Path -Parent $demoDir)
$scripts  = Join-Path $skillDir "scripts"
$recipe   = Join-Path $demoDir "recipe.json"
$outDir   = Join-Path $demoDir "output"

# Use the real Bilibili screenshot assets bundled with the repo when present;
# audit_cover.py falls back to its synthetic skeleton otherwise.
$paibanAssets = Join-Path $skillDir "paiban-assistant\assets"
if (Test-Path $paibanAssets) { $env:ZINE_PAIBAN_ASSETS = $paibanAssets }

Write-Host "=== 1. Render covers (light/dark x 16x9/4x3) + export 6 RGBA layers ==="
python (Join-Path $scripts "compose_zine_cover.py") --recipe $recipe --out-dir $outDir --export-layers
if ($LASTEXITCODE -ne 0) { throw "compose_zine_cover.py failed ($LASTEXITCODE)" }

Write-Host "=== 2. Audit LIGHT (米白) + real Bilibili feed preview ==="
python (Join-Path $scripts "audit_cover.py") `
  --cover (Join-Path $outDir "封面_被允许的御宅_剪报拼贴_米白_16x9.png") `
  --cover-4x3 (Join-Path $outDir "封面_被允许的御宅_剪报拼贴_米白_4x3.png") `
  --recipe $recipe --aspect 16x9 `
  --out (Join-Path $outDir "audit_light_16x9.png") `
  --bili-out (Join-Path $outDir "preview_bili_feed_light.png")
if ($LASTEXITCODE -ne 0) { throw "audit_cover.py (light 16x9) failed ($LASTEXITCODE)" }

python (Join-Path $scripts "audit_cover.py") `
  --cover (Join-Path $outDir "封面_被允许的御宅_剪报拼贴_米白_4x3.png") `
  --recipe $recipe --aspect 4x3 `
  --out (Join-Path $outDir "audit_light_4x3.png")
if ($LASTEXITCODE -ne 0) { throw "audit_cover.py (light 4x3) failed ($LASTEXITCODE)" }

Write-Host "=== 3. Audit DARK (暗桌) + real Bilibili feed preview ==="
python (Join-Path $scripts "audit_cover.py") `
  --cover (Join-Path $outDir "封面_被允许的御宅_剪报拼贴_暗桌_16x9.png") `
  --cover-4x3 (Join-Path $outDir "封面_被允许的御宅_剪报拼贴_暗桌_4x3.png") `
  --recipe $recipe --aspect 16x9 `
  --out (Join-Path $outDir "audit_dark_16x9.png") `
  --bili-out (Join-Path $outDir "preview_bili_feed_dark.png")
if ($LASTEXITCODE -ne 0) { throw "audit_cover.py (dark 16x9) failed ($LASTEXITCODE)" }

Write-Host "=== DONE ==="
Write-Host "Outputs in: $outDir"
