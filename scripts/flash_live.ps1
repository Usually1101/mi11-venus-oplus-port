# Flash super with live progress logging (ASCII only)
param(
    [Parameter(Mandatory = $true)][string]$Image,
    [string]$Serial = '29d65004',
    [int]$WaitSeconds = 900,
    [switch]$NoReboot
)
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$pt = Join-Path $root 'tools\platform-tools'
$fb = Join-Path $pt 'fastboot.exe'
$adb = Join-Path $pt 'adb.exe'
$log = Join-Path $root 'build\flash_live.log'
Set-Content $log '' -Encoding UTF8

function Say($m) {
    $t = (Get-Date).ToString('HH:mm:ss')
    $line = "[$t] $m"
    Write-Output $line
    Add-Content $log $line -Encoding UTF8
}

if (-not (Test-Path $Image)) { Say "image not found: $Image"; exit 1 }
$img = (Resolve-Path $Image).Path
Say ("image: {0} ({1:N2} GB)" -f $img, ((Get-Item $img).Length / 1GB))

Say 'waiting for fastboot'
$ok = $false
$deadline = (Get-Date).AddSeconds($WaitSeconds)
while ((Get-Date) -lt $deadline) {
    $out = (& $fb devices 2>&1) -join ' '
    if ($out -match ('(?m)^' + [regex]::Escape($Serial) + '\s+fastboot')) { $ok = $true; break }
    Start-Sleep -Seconds 3
}
if (-not $ok) {
    Say 'target device not in fastboot'
    (& $fb devices 2>&1) | ForEach-Object { Say "  $_" }
    exit 2
}
Say "device $Serial in fastboot"

# 先擦除 super 头，避免残留旧数据影响判断
Say 'flashing super (live)'
& $fb -s $Serial flash super $img 2>&1 | ForEach-Object {
    if ($_ -match '\S') { Say $_ }
}
$rc = $LASTEXITCODE
Say "flash exit code: $rc"
if ($rc -ne 0) { Say 'FLASH FAILED'; exit 3 }

Say 'set active slot a'
& $fb -s $Serial set_active a 2>&1 | ForEach-Object { if ($_ -match '\S') { Say $_ } }

if (-not $NoReboot) {
    Say 'reboot'
    & $fb -s $Serial reboot 2>&1 | ForEach-Object { if ($_ -match '\S') { Say $_ } }
    Say 'waiting for adb'
    $deadline = (Get-Date).AddSeconds(600)
    while ((Get-Date) -lt $deadline) {
        if ((((& $adb devices 2>&1) -join ' ')) -match '\tdevice') { Say 'adb connected'; break }
        Start-Sleep -Seconds 5
    }
}
Say 'DONE'
