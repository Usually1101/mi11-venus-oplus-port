# 从官方 OTA 的 payload.bin 生成 donor 目录（拿到底包后一条命令）
# 用法:
#   .\donor_from_ota.ps1 -Payload D:\path\payload.bin -Name cos15
# 产物: donor\<Name>\{system,system_ext,product}.img（有 vendor/odm 也一并提）
# 之后: ..\scripts\build_rom.ps1 -Version v0.5 -Donor <donor\<Name>> -SkipUnpack
param(
  [Parameter(Mandatory = $true)][string]$Payload,
  [Parameter(Mandatory = $true)][string]$Name,
  [string]$Root = 'D:\Xiaomi11\mi11-work',
  [string]$Python = 'C:\Python314\python.exe',
  [switch]$IncludeVendor
)

$ErrorActionPreference = 'Stop'
if (-not (Test-Path $Python)) { $Python = 'python' }
$dump = Join-Path $Root 'tools\payload_dump.py'
$out = Join-Path $Root "donor\$Name"
New-Item -ItemType Directory -Force -Path $out | Out-Null

$env:PYTHONIOENCODING = 'utf-8'

Write-Host "== 1/3 列出 payload 内容" -ForegroundColor Cyan
& $Python $dump list $Payload
if ($LASTEXITCODE -ne 0) { throw "解析 payload 失败" }

$wanted = @('system', 'system_ext', 'product')
if ($IncludeVendor) { $wanted += @('vendor', 'odm') }

Write-Host "`n== 2/3 提取分区: $($wanted -join ', ')" -ForegroundColor Cyan
& $Python $dump extract $Payload $out @wanted
if ($LASTEXITCODE -ne 0) { throw "提取失败" }

Write-Host "`n== 3/3 结果" -ForegroundColor Cyan
Get-ChildItem $out -File | Select-Object Name, @{ n = 'GiB'; e = { [math]::Round($_.Length / 1GB, 2) } } |
  Format-Table -AutoSize

$missing = $wanted | Where-Object { -not (Test-Path (Join-Path $out "$_.img")) }
if ($missing) { Write-Warning "payload 里没有: $($missing -join ', ')" }

Write-Host "`n下一步:" -ForegroundColor Green
Write-Host "  cd $Root\scripts"
Write-Host "  .\build_rom.ps1 -Version v0.5 -Donor $out -SkipUnpack"
