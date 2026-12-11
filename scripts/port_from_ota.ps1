# 从官方 OTA（payload.bin）一路出到可刷包
# 用法:
#   .\port_from_ota.ps1 -Ota D:\...\incoming\LE2121_ota.zip -Version v0.6
param(
  [Parameter(Mandatory = $true)][string]$Ota,
  [Parameter(Mandatory = $true)][string]$Version,
  [string]$Name = 'oneplus9pro',
  [string]$Root = 'D:\Xiaomi11\mi11-work',
  [string]$Ref = 'D:\Xiaomi11\flash06\super.img',
  [switch]$SkipExtract,
  [switch]$NoPackage
)

$ErrorActionPreference = 'Stop'
$Python = 'C:\Python314\python.exe'
if (-not (Test-Path $Python)) { $Python = 'python' }
$env:PYTHONIOENCODING = 'utf-8'

$build = Join-Path $Root 'build'
$donor = Join-Path $Root "donor\$Name"
$parts = Join-Path $Root "build\parts_$Name"
$superOut = Join-Path $build "super_$Version.img"
New-Item -ItemType Directory -Force -Path $build, $donor, $parts | Out-Null

# 分区名映射：payload 里的名字 -> venus 逻辑分区
$map = [ordered]@{
  'system'     = 'system_a'
  'system_ext' = 'system_ext_a'
  'product'    = 'product_a'
  'vendor'     = 'vendor_a'
  'odm'        = 'odm_a'
}

if (-not $SkipExtract) {
  $payload = Join-Path $build 'payload.bin'
  if (-not (Test-Path $payload)) {
    Write-Host "== 1/5 从 OTA 提取 payload.bin" -ForegroundColor Cyan
    & $Python (Join-Path $Root 'tools\unzip_entry.py') $Ota $build 'payload.bin'
    if ($LASTEXITCODE -ne 0) { throw "payload.bin 提取失败" }
  }

  Write-Host "`n== 2/5 payload 内容" -ForegroundColor Cyan
  & $Python (Join-Path $Root 'tools\payload_dump.py') list $payload

  Write-Host "`n== 3/5 提取分区" -ForegroundColor Cyan
  & $Python (Join-Path $Root 'tools\payload_dump.py') extract $payload $donor @($map.Keys)
  if ($LASTEXITCODE -ne 0) { throw "分区提取失败" }
}

Write-Host "`n== 4/5 组装 parts 目录" -ForegroundColor Cyan
foreach ($src in $map.Keys) {
  $from = Join-Path $donor "$src.img"
  if (-not (Test-Path $from)) { Write-Warning "缺 $src.img，跳过"; continue }
  $to = Join-Path $parts ($map[$src] + '.img')
  if (Test-Path $to) { Remove-Item $to -Force }
  try { $null = New-Item -ItemType HardLink -Path $to -Target $from -ErrorAction Stop }
  catch { Copy-Item $from $to -Force }
  Write-Host ("   {0,-12} -> {1,-14} {2:N0} MiB" -f "$src.img", ($map[$src] + '.img'), ((Get-Item $to).Length/1MB))
}
# mi_ext 用 venus 原厂（OOS 没有这个分区）
$mi = Join-Path $Root 'donor\venus\mi_ext_a.img'
if (Test-Path $mi) {
  $to = Join-Path $parts 'mi_ext_a.img'
  if (Test-Path $to) { Remove-Item $to -Force }
  Copy-Item $mi $to -Force
  Write-Host "   mi_ext 用 venus 原厂"
} else {
  Write-Warning "缺 venus 的 mi_ext_a.img（会由 repack 跳过）"
}

Write-Host "`n== 5/5 重打包 super" -ForegroundColor Cyan
& $Python (Join-Path $Root 'tools\repack_super.py') --ref $Ref --parts $parts --out $superOut
if ($LASTEXITCODE -ne 0) { throw "重打包失败" }

if ($NoPackage) { Write-Host "跳过打包"; return }

Write-Host "`n== 组装刷机包" -ForegroundColor Cyan
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
& (Join-Path $Root 'scripts\make_bundle.ps1') -Version $Version -SuperPath $superOut `
    -ExtraImages (Join-Path $Root 'overlay\v04')
