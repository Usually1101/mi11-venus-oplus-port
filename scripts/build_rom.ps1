# 一次构建一个可刷版本：解包(可跳过) -> 叠加 donor 分区 -> 重打包 super -> 组装刷机包
# 用法:
#   .\build_rom.ps1 -Version v0.2                     # 只重打包 stock（验证 lpmake 产物能被设备接受）
#   .\build_rom.ps1 -Version v0.3 -Donor D:\...\donor # 叠加 ColorOS 分区
param(
  [Parameter(Mandatory = $true)][string]$Version,
  [string]$Donor = "",
  [string]$Parts = 'D:\Xiaomi11\mi11-work\build\parts',
  [string]$Ref   = 'D:\Xiaomi11\flash06\super.img',
  [string]$Build = 'D:\Xiaomi11\mi11-work\build',
  [switch]$SkipUnpack,
  [switch]$NoPackage,
  [switch]$AllowVendorSwap,
  [string]$Python = 'C:\Python314\python.exe'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$repack = Join-Path $root 'tools\repack_super.py'
if (-not (Test-Path $Python)) { $Python = 'python' }

# donor 文件名 -> venus 逻辑分区名
$donorMap = [ordered]@{
  'system.img'     = 'system_a'
  'system_ext.img' = 'system_ext_a'
  'product.img'    = 'product_a'
  'odm.img'        = 'odm_a'
  'vendor.img'     = 'vendor_a'
  'mi_ext.img'     = 'mi_ext_a'
}
# 默认不允许 donor 覆盖这几项（要换必须显式 -AllowVendorSwap）
$protected = @('vendor_a', 'odm_a')

if (-not $SkipUnpack) {
  $have = Get-ChildItem $Parts -File -ErrorAction SilentlyContinue
  if (-not $have -or $have.Count -lt 6) {
    Write-Host "== 解包 stock super" -ForegroundColor Cyan
    & (Join-Path $PSScriptRoot 'unpack_stock.ps1') -Super $Ref -Parts $Parts
  } else {
    Write-Host "== 复用已解包分区: $Parts ($($have.Count) 个)" -ForegroundColor DarkGray
  }
}

if ($Donor) {
  if (-not (Test-Path $Donor)) { throw "donor 目录不存在: $Donor" }
  Write-Host "== 叠加 donor: $Donor" -ForegroundColor Cyan
  foreach ($src in $donorMap.Keys) {
    $p = Join-Path $Donor $src
    if (-not (Test-Path $p)) { continue }
    $destName = $donorMap[$src] + '.img'
    if ($protected -contains $donorMap[$src] -and -not $AllowVendorSwap) {
      Write-Warning "跳过 $src（$($donorMap[$src]) 默认保留 venus 原厂，需 -AllowVendorSwap 才换）"
      continue
    }
    $dest = Join-Path $Parts $destName
    if (Test-Path $dest) { Remove-Item $dest -Force }
    try {
      $null = New-Item -ItemType HardLink -Path $dest -Target $p -ErrorAction Stop
    } catch {
      Copy-Item $p $dest -Force
    }
    Write-Host ("   {0} -> {1}  ({2:N1} MiB)" -f $src, $destName, ((Get-Item $p).Length / 1MB))
  }
}

$superOut = Join-Path $Build ("super_" + $Version + ".img")
Write-Host "== 重打包 super -> $superOut" -ForegroundColor Cyan
& $Python $repack --ref $Ref --parts $Parts --out $superOut
if ($LASTEXITCODE -ne 0) { throw "重打包失败" }

if ($NoPackage) { Write-Host "跳过打包"; return }

Write-Host "== 组装刷机包" -ForegroundColor Cyan
& (Join-Path $PSScriptRoot 'make_bundle.ps1') -Version $Version -SuperPath $superOut -ExtraImages (Join-Path $root 'overlay\vbmeta')
