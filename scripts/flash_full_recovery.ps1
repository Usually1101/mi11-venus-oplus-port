# Full recovery flash: boot chain + super + wipe (ASCII only)
# Usage: .\scripts\flash_full_recovery.ps1 [-Super .\build\super_v0.57.img] [-NoWipe]
param(
    [string]$Super = '.\build\super_v0.57.img',
    [string]$Serial = '29d65004',
    [int]$WaitSeconds = 900,
    [switch]$NoWipe
)
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$pt = Join-Path $root 'tools\platform-tools'
$fb = Join-Path $pt 'fastboot.exe'
$adb = Join-Path $pt 'adb.exe'
$log = Join-Path $root 'build\flash_full.log'
Set-Content $log '' -Encoding UTF8

function Say($m) {
    $t = (Get-Date).ToString('HH:mm:ss')
    $line = "[$t] $m"
    Write-Output $line
    Add-Content $log $line -Encoding UTF8
}

$images = @(
    @{ part = 'boot';           file = (Join-Path $root 'build\boot_adb\boot_dbg.img') },
    @{ part = 'vendor_boot';    file = (Join-Path $root 'build\vb_force\vendor_boot_force.img') },
    @{ part = 'vbmeta';         file = (Join-Path $root 'overlay\v04\vbmeta.img') },
    @{ part = 'vbmeta_system';  file = (Join-Path $root 'overlay\v04\vbmeta_system.img') }
)

foreach ($i in $images) {
    if (-not (Test-Path $i.file)) { Say ("missing: " + $i.file); exit 1 }
}
$superPath = (Resolve-Path $Super).Path
Say ("super: {0} ({1:N2} GB)" -f $superPath, ((Get-Item $superPath).Length / 1GB))

Say 'waiting for fastboot'
$ok = $false
$deadline = (Get-Date).AddSeconds($WaitSeconds)
while ((Get-Date) -lt $deadline) {
    $out = (& $fb devices 2>&1) -join ' '
    if ($out -match ('(?m)^' + [regex]::Escape($Serial) + '\s+fastboot')) { $ok = $true; break }
    Start-Sleep -Seconds 3
}
if (-not $ok) { Say 'device not in fastboot'; (& $fb devices 2>&1) | ForEach-Object { Say "  $_" }; exit 2 }
Say "device $Serial ready"

Say '== wipe =='
if (-not $NoWipe) {
    foreach ($p in @('userdata', 'metadata', 'misc')) {
        $o = (& $fb -s $Serial erase $p 2>&1) -join ' '
        Say ("erase {0}: {1}" -f $p, $o.Trim())
    }
}

Say '== flash boot chain =='
foreach ($i in $images) {
    Say ("flash " + $i.part)
    & $fb -s $Serial flash $i.part $i.file 2>&1 | ForEach-Object { if ($_ -match '\S') { Say $_ } }
    if ($LASTEXITCODE -ne 0) { Say ("FAILED: " + $i.part); exit 3 }
}

Say '== flash super =='
& $fb -s $Serial flash super $superPath 2>&1 | ForEach-Object { if ($_ -match '\S') { Say $_ } }
if ($LASTEXITCODE -ne 0) { Say 'FAILED: super'; exit 4 }

Say '== set slot a =='
(& $fb -s $Serial set_active a 2>&1) | ForEach-Object { Say $_ }

Say '== reboot =='
(& $fb -s $Serial reboot 2>&1) | ForEach-Object { Say $_ }

Say 'waiting for adb (10 min)'
$deadline = (Get-Date).AddSeconds(600)
while ((Get-Date) -lt $deadline) {
    if ((((& $adb devices 2>&1) -join ' ')) -match '\tdevice') { Say 'adb connected'; break }
    Start-Sleep -Seconds 5
}
Start-Sleep -Seconds 45
Say ('boot_completed = ' + ((& $adb shell getprop sys.boot_completed 2>&1) -join '').Trim())
Say ('systemui = ' + ((& $adb shell pidof com.android.systemui 2>&1) -join '').Trim())
Say 'DONE'
