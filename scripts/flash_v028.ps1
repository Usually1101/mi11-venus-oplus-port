# Flash v0.28 and auto-verify. Phone must be in fastboot.
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$pt   = Join-Path $root 'tools\platform-tools'
$fb   = Join-Path $pt 'fastboot.exe'
$adb  = Join-Path $pt 'adb.exe'
$img  = Join-Path $root 'out\mi11-venus-v0.28\images'
$log  = Join-Path $root 'build\flash_v028.log'

function Say($m) {
    $t = (Get-Date).ToString('HH:mm:ss')
    Write-Output "[$t] $m"
    Add-Content $log "[$t] $m" -Encoding UTF8
}

Set-Content $log '' -Encoding UTF8
Say 'v0.28 flash start'

$ok = $false
for ($i = 0; $i -lt 60; $i++) {
    if ((& $fb devices 2>&1) -match 'fastboot') { $ok = $true; break }
    Start-Sleep -Seconds 5
}
if (-not $ok) { Say 'no fastboot device'; exit 1 }

Say 'flashing images'
& (Join-Path $root 'scripts\flash_fastboot.ps1') -ImagesDir $img -Yes -IncludeVbmeta 2>&1 |
    ForEach-Object { $_.ToString() } | Add-Content $log -Encoding UTF8

Say 'wiping userdata/metadata and clearing slot flags'
& $fb erase userdata 2>&1 | Out-Null
& $fb erase metadata 2>&1 | Out-Null
& $fb erase misc 2>&1 | Out-Null
& $fb set_active a 2>&1 | Out-Null
& $fb reboot 2>&1 | Out-Null

Say 'waiting for adb (up to 20 min)'
for ($i = 0; $i -lt 120; $i++) {
    if ((& $adb devices 2>&1) -match '\tdevice$') { Say 'adb connected'; break }
    Start-Sleep -Seconds 10
}

Start-Sleep -Seconds 120
Say '=== verify ==='
Say ('boot_completed = ' + ((& $adb shell getprop sys.boot_completed 2>&1) -join ' ').Trim())
Say ('system_server  = ' + ((& $adb shell pidof system_server 2>&1) -join ' ').Trim())
Say ('SystemUI       = ' + ((& $adb shell pidof com.android.systemui 2>&1) -join ' ').Trim())
Say ('bootanim       = ' + ((& $adb shell getprop init.svc.bootanim 2>&1) -join ' ').Trim())

$cm = ((& $adb shell "logcat -d 2>/dev/null | grep -c 'Invalid colorMode'" 2>&1) -join ' ').Trim()
Say "color_mode_crashes = $cm"
$im = ((& $adb shell "logcat -d 2>/dev/null | grep -cE 'There must be exactly one installer|getInstalledModules before metadata'" 2>&1) -join ' ').Trim()
Say "installer_metadata_crashes = $im"

Say 'recent system_server FATALs:'
(& $adb shell "logcat -d 2>/dev/null | grep -A3 'FATAL EXCEPTION IN SYSTEM PROCESS' | head -8" 2>&1) |
    ForEach-Object { $_.ToString() } | Add-Content $log -Encoding UTF8

& $adb shell "screencap -p /data/local/tmp/v28.png" 2>&1 | Out-Null
& $adb pull /data/local/tmp/v28.png (Join-Path $root 'build\v28.png') 2>&1 | Out-Null
Say 'done (screenshot: build\v28.png)'