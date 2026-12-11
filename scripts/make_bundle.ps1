# 组装一个可直接刷机的镜像包目录（小米11 venus）
# 用法:
#   .\make_bundle.ps1 -Version v0.1
#   .\make_bundle.ps1 -Version v0.2 -SuperPath D:\...\super_v02.img
# 特点：同盘优先硬链接，不重复占空间；输出 out\<Name>\ + 刷机脚本 + 一键线刷.bat
param(
  [Parameter(Mandatory = $true)][string]$Version,
  [string]$Name = "",
  [string]$Source = "D:\Xiaomi11\flash06",
  [string]$OutRoot = "D:\Xiaomi11\mi11-work\out",
  [string]$ExtraImages = "",   # 追加镜像来源（donor），同名文件优先
  [string]$SuperPath = ""      # 单独指定 super.img（重打包产物）
)

$ErrorActionPreference = 'Stop'
if (-not $Name) { $Name = "mi11-venus-$Version" }
$dest = Join-Path $OutRoot $Name
$imgDir = Join-Path $dest 'images'
New-Item -ItemType Directory -Force -Path $imgDir | Out-Null

# 分区 -> 源文件名
$map = [ordered]@{
  'xbl'           = 'xbl.elf'
  'xbl_config'    = 'xbl_config.elf'
  'abl'           = 'abl.elf'
  'imagefv'       = 'imagefv.elf'
  'aop'           = 'aop.mbn'
  'bluetooth'     = 'BTFM.bin'
  'cpucp'         = 'cpucp.elf'
  'devcfg'        = 'devcfg.mbn'
  'dsp'           = 'dspso.bin'
  'featenabler'   = 'featenabler.mbn'
  'hyp'           = 'hypvm.mbn'
  'keymaster'     = 'km41.mbn'
  'modem'         = 'NON-HLOS.bin'
  'qupfw'         = 'qupv3fw.elf'
  'shrm'          = 'shrm.elf'
  'tz'            = 'tz.mbn'
  'uefisecapp'    = 'uefi_sec.mbn'
  'dtbo'          = 'dtbo.img'
  'dtb'           = 'dtb.img'
  'vendor_boot'   = 'vendor_boot.img'
  'boot'          = 'boot.img'
  'vbmeta'        = 'vbmeta.img'
  'vbmeta_system' = 'vbmeta_system.img'
  'cust'          = 'cust.img'
  'super'         = 'super.img'
}

function Link-Or-Copy([string]$from, [string]$to) {
  if (Test-Path $to) { Remove-Item $to -Force }
  try {
    $null = New-Item -ItemType HardLink -Path $to -Target $from -ErrorAction Stop
  } catch {
    Copy-Item $from $to -Force
  }
}

$made = @()
$missing = @()
foreach ($part in $map.Keys) {
  $file = $map[$part]
  $cands = @()
  if ($ExtraImages) { $cands += (Join-Path $ExtraImages $file) }
  $cands += (Join-Path $Source $file)
  $src = $cands | Where-Object { Test-Path $_ } | Select-Object -First 1
  if (-not $src) { $missing += $part; continue }
  if ((Get-Item $src).Length -eq 0) { $missing += "$part(0字节)"; continue }
  $dst = Join-Path $imgDir ($part + '.img')
  Link-Or-Copy $src $dst
  $made += [pscustomobject]@{
    Partition = $part; File = $file
    MiB = [math]::Round((Get-Item $dst).Length / 1MB, 1)
  }
}

if ($SuperPath) {
  if (-not (Test-Path $SuperPath)) { throw "找不到 super: $SuperPath" }
  Link-Or-Copy $SuperPath (Join-Path $imgDir 'super.img')
  $made = @($made | Where-Object { $_.Partition -ne 'super' })
  $made += [pscustomobject]@{
    Partition = 'super'; File = (Split-Path $SuperPath -Leaf)
    MiB = [math]::Round((Get-Item $SuperPath).Length / 1MB, 1)
  }
  Write-Output "super 使用重打包产物: $SuperPath"
}

Copy-Item (Join-Path $PSScriptRoot 'flash_fastboot.ps1') (Join-Path $dest 'flash_fastboot.ps1') -Force
Copy-Item (Join-Path $PSScriptRoot 'verify_bundle.ps1')  (Join-Path $dest 'verify_bundle.ps1') -Force

# ---- 一键线刷.bat（GBK 编码）----
$parts = $made | Where-Object { $_.Partition -notin @('super', 'cust', 'dtb') } |
                 Select-Object -ExpandProperty Partition
$batTpl = @'
@echo off
chcp 936 >nul
setlocal enabledelayedexpansion
title 小米11 (venus) 线刷 - __NAME__
cd /d "%~dp0"
color 3f
echo ============================================================
echo        小米11 (venus) 线刷  __NAME__
echo ============================================================
echo  1. BL 必须已解锁，电量 50%% 以上
echo  2. 全程不要拔线、不要操作手机
echo  3. super 写入 5-20 分钟，窗口卡住是正常的
echo  4. 首次开机 5-15 分钟，黑屏或亮 logo 都正常
echo ============================================================
echo.

set FB=fastboot.exe
if not exist "%FB%" set FB=..\..\tools\platform-tools\fastboot.exe
if not exist "%FB%" (
  echo [错误] 找不到 fastboot.exe，请放到本目录或 tools\platform-tools\
  pause & exit /b 1
)

echo 检查设备...
"%FB%" getvar product 2>&1 | findstr /c:"venus" >nul
if errorlevel 1 (
  echo [警告] 未检测到 venus 或设备不在 fastboot
  set /p go=仍要继续? [y/N]:
  if /i not "!go!"=="y" ( pause & exit /b 1 )
)

echo.
echo  1. 保留数据刷入
echo  2. 双清刷入
set /p mode=选择 [默认 1]:
if "!mode!"=="" set mode=1
echo.
echo 开始刷机，请勿断电...
"%FB%" set_active a

for %%P in (__PARTS__) do (
  if exist "images\%%P.img" (
    echo   - %%P_a / %%P_b
    "%FB%" flash %%P_a "images\%%P.img"
    "%FB%" flash %%P_b "images\%%P.img"
  )
)

if exist "images\cust.img" "%FB%" flash cust "images\cust.img"

echo   - 擦除 super
"%FB%" erase super
echo   - 写入 super（请耐心等待）
"%FB%" flash super "images\super.img"

if "!mode!"=="2" (
  echo   - 双清
  "%FB%" erase userdata
  "%FB%" erase metadata
)

"%FB%" erase frp
"%FB%" set_active a
"%FB%" reboot
echo.
echo ============================================================
echo  刷机完成。首次开机 5-15 分钟。
echo  无信号先重启一次；反复卡米进 TWRP 格式化 Data。
echo ============================================================
pause
'@
$bat = $batTpl.Replace('__NAME__', $Name).Replace('__PARTS__', ($parts -join ' '))
[System.IO.File]::WriteAllText((Join-Path $dest '一键线刷.bat'), $bat, [System.Text.Encoding]::GetEncoding(936))

$readme = @"
$Name
=================================================
生成时间: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')
镜像源  : $Source
镜像数量: $($made.Count)   合计: $([math]::Round(($made | Measure-Object MiB -Sum).Sum / 1024, 2)) GiB

刷机（BL 已解锁，进 fastboot）:
  powershell -ExecutionPolicy Bypass -File .\flash_fastboot.ps1
  或双击  一键线刷.bat

只校验不动手机:
  powershell -ExecutionPolicy Bypass -File .\verify_bundle.ps1

缺失/跳过: $($missing -join ', ')
"@
Set-Content -Path (Join-Path $dest 'README.txt') -Value $readme -Encoding UTF8

$made | Sort-Object MiB -Descending | Format-Table -AutoSize
Write-Output ""
Write-Output "输出目录: $dest"
Write-Output "合计: $([math]::Round(($made | Measure-Object MiB -Sum).Sum / 1024, 2)) GiB"
if ($missing) { Write-Warning "缺失: $($missing -join ', ')" }
