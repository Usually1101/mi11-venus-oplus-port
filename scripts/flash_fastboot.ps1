# 小米11 (venus) fastboot 刷机脚本
# 顺序对齐已验证过的"一键线刷.bat"：set_active a -> 双槽逐个刷固件 -> erase super -> flash super -> set_active a
#
# 用法:
#   .\flash_fastboot.ps1                  # 刷 boot 链 + super（不动 xbl/abl/tz 等底层）
#   .\flash_fastboot.ps1 -IncludeFirmware # 连底层固件一起刷（断电会变砖，EDL 可救）
#   .\flash_fastboot.ps1 -SuperOnly       # 只刷 super
#   .\flash_fastboot.ps1 -Wipe            # 额外 erase userdata + metadata（双清）
param(
  [string]$ImagesDir = (Join-Path $PSScriptRoot 'images'),
  [switch]$IncludeFirmware,
  [switch]$IncludeVbmeta,
  [switch]$SuperOnly,
  [switch]$Wipe,
  [switch]$Yes
)

$ErrorActionPreference = 'Stop'
$script:fail = 0

function Find-Tool([string]$name) {
  $cands = @(
    (Join-Path $PSScriptRoot $name),
    (Join-Path $PSScriptRoot "..\tools\platform-tools\$name"),
    (Join-Path $PSScriptRoot "..\..\tools\platform-tools\$name"),
    "D:\Xiaomi11\mi11-work\tools\platform-tools\$name"
  )
  foreach ($c in $cands) { if (Test-Path $c) { return (Resolve-Path $c).Path } }
  $cmd = Get-Command $name -ErrorAction SilentlyContinue
  if ($cmd) { return $cmd.Source }
  throw "找不到 $name（应放在 tools\platform-tools\）"
}

$fastboot = Find-Tool 'fastboot.exe'
Write-Host "fastboot: $fastboot"

function FB([string[]]$Arguments) {
  # fastboot 把进度信息写到 stderr，必须临时放宽才能不中断
  $prev = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  & $fastboot @Arguments
  $code = $LASTEXITCODE
  $ErrorActionPreference = $prev
  if ($code -ne 0) {
    Write-Host "  !! fastboot $($Arguments -join ' ') 失败 (exit $code)" -ForegroundColor Red
    $script:fail++
    return $false
  }
  return $true
}

function Flash-Pair([string]$Part, [string]$File) {
  if (-not (Test-Path $File)) { Write-Host "跳过 $Part（无镜像）" -ForegroundColor DarkYellow; return }
  $mb = [math]::Round((Get-Item $File).Length / 1MB, 1)
  Write-Host ("-> {0}_a/_b  {1} MiB" -f $Part, $mb)
  FB @('flash', "${Part}_a", $File) | Out-Null
  FB @('flash', "${Part}_b", $File) | Out-Null
}

if (-not (Test-Path $ImagesDir)) { throw "镜像目录不存在: $ImagesDir" }

Write-Host "`n# --- 设备守卫 ---
$ExpectedSerial = '29d65004'
$devs = @(& $fastboot devices 2>&1 | Where-Object { $_ -match '\s+fastboot$' })
if ($devs.Count -eq 0) { Write-Host '没有 fastboot 设备'; exit 1 }
$serial = ($devs[0] -split '\s+')[0]
if ($serial -ne $ExpectedSerial) {
    Write-Host "设备序列号不匹配：期望 $ExpectedSerial，实际 $serial —— 拒绝刷机"
    exit 2
}
Write-Host "设备守卫通过: $serial"
# --- 守卫结束 ---
检查设备..." -ForegroundColor Cyan
$prevEap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
$devs = & $fastboot devices 2>&1 | Where-Object { $_ -match '\S' }
$ErrorActionPreference = $prevEap
if (-not $devs) { throw "没检测到 fastboot 设备：关机后按住 音量- + 电源 进入 fastboot" }
Write-Host ($devs -join "`n")

$prevEap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
$product = (& $fastboot getvar product 2>&1 | Select-String '^product:') -replace '^product:\s*', ''
$ErrorActionPreference = $prevEap
Write-Host "机型: $product"
if ($product -and $product -notmatch 'venus') {
  Write-Warning "这不是 venus（小米11）！刷错机型会变砖。"
  if (-not $Yes) { $a = Read-Host "仍要继续请输入 GO"; if ($a -ne 'GO') { exit 1 } }
}

if (-not $Yes) {
  $mode = if ($SuperOnly) { '只刷 super' } elseif ($IncludeFirmware) { '固件 + boot + super' } else { 'boot 链 + super' }
  Write-Host "`n目标设备将执行: $mode$(if ($Wipe) { ' + 双清' })" -ForegroundColor Yellow
  if ((Read-Host "确认请输入 FLASH") -ne 'FLASH') { Write-Host '已取消'; exit 1 }
}

Write-Host "`n设置活动槽位 A..." -ForegroundColor Cyan
FB @('set_active', 'a') | Out-Null

if ($IncludeFirmware -and -not $SuperOnly) {
  Write-Host "`n[1/3] 底层固件（期间断电会变砖）" -ForegroundColor Cyan
  foreach ($p in 'xbl', 'xbl_config', 'abl', 'imagefv', 'aop', 'bluetooth', 'cpucp', 'devcfg',
                 'dsp', 'featenabler', 'hyp', 'keymaster', 'modem', 'qupfw', 'shrm', 'tz', 'uefisecapp') {
    Flash-Pair $p (Join-Path $ImagesDir "$p.img")
  }
}

if (-not $SuperOnly) {
  Write-Host "`n[2/3] boot 链" -ForegroundColor Cyan
  foreach ($p in 'dtbo', 'vendor_boot', 'boot') {
    Flash-Pair $p (Join-Path $ImagesDir "$p.img")
  }
}

if ($IncludeVbmeta) {
  Write-Host "`n[+] vbmeta（关闭 verity/verification）" -ForegroundColor Cyan
  foreach ($p in 'vbmeta', 'vbmeta_system') {
    $f = Join-Path $ImagesDir "$p.img"
    if (Test-Path $f) { FB @('--disable-verity', '--disable-verification', 'flash', "${p}_a", $f) | Out-Null
                        FB @('--disable-verity', '--disable-verification', 'flash', "${p}_b", $f) | Out-Null }
  }
}

$cust = Join-Path $ImagesDir 'cust.img'
if ($cust -and (Test-Path $cust) -and -not $SuperOnly) {
  Write-Host "`n[+] cust" -ForegroundColor Cyan
  FB @('flash', 'cust', $cust) | Out-Null
}

$super = Join-Path $ImagesDir 'super.img'
if (Test-Path $super) {
  $GB = [math]::Round((Get-Item $super).Length / 1GB, 2)
  Write-Host "`n[3/3] super（$GB GiB）" -ForegroundColor Cyan
  $fsm = [System.IO.File]::OpenRead($super)
  $magic = New-Object byte[] 4
  [void]$fsm.Read($magic, 0, 4)
  $fsm.Close()
  $isSparse = ($magic[0] -eq 0x3A -and $magic[1] -eq 0xFF -and $magic[2] -eq 0x26 -and $magic[3] -eq 0xED)
  if ($isSparse) {
    Write-Host "  已确认是 sparse 镜像，直接刷"
  } else {
    $img2simg = Find-Tool 'img2simg.exe'
    Write-Host "  raw 镜像，转 sparse 以减少传输量..."
    & $img2simg $super (Join-Path $ImagesDir 'super.sparse.img')
    if ($LASTEXITCODE -ne 0) { Write-Warning "转换失败，直接刷 raw"; }
    else { $super = Join-Path $ImagesDir 'super.sparse.img' }
  }
  Write-Host "  擦除 super..."
  FB @('erase', 'super') | Out-Null
  Write-Host "  写入 super（5-20 分钟，勿拔线）..."
  FB @('flash', 'super', $super) | Out-Null
} else {
  Write-Host "`n没有 super.img，跳过" -ForegroundColor DarkYellow
}

if ($Wipe) {
  Write-Host "`n[+] 双清" -ForegroundColor Cyan
  FB @('erase', 'userdata') | Out-Null
  FB @('erase', 'metadata') | Out-Null
}

Write-Host "`n清除 FRP 并切回 A 槽重启..." -ForegroundColor Cyan
FB @('erase', 'frp') | Out-Null
FB @('set_active', 'a') | Out-Null
FB @('reboot') | Out-Null

if ($script:fail -gt 0) {
  Write-Warning "共 $($script:fail) 步失败，把红字发我，先别继续操作。"
  exit 1
}
Write-Host "`n完成。首次开机 5-15 分钟，黑屏/亮 logo 都正常。" -ForegroundColor Green
