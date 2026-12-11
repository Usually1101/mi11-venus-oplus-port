# 等待 fastboot -> 刷 v0.42 -> 等 adb 授权 -> 抓关键信息
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$pt   = Join-Path $root 'tools\platform-tools'
$fb   = Join-Path $pt 'fastboot.exe'
$adb  = Join-Path $pt 'adb.exe'
$log  = Join-Path $root 'build\v042_run.log'

function Say($m) {
    $t = (Get-Date).ToString('HH:mm:ss')
    Write-Output "[$t] $m"
    Add-Content $log "[$t] $m" -Encoding UTF8
}
function Adb($c) { (& $adb shell $c 2>&1) }

Set-Content $log '' -Encoding UTF8
Say 'waiting for fastboot (up to 60 min) - 需要手机进 fastboot'
$ok = $false
for ($i = 0; $i -lt 720; $i++) {
    $d = @(& $fb devices 2>&1 | Where-Object { $_ -match '\s+fastboot$' })
    if ($d.Count -gt 0) {
        $s = ($d[0] -split '\s+')[0]
        if ($s -eq '29d65004') { $ok = $true; break }
        else { Say "skip foreign device: $s"; Start-Sleep -Seconds 10; continue }
    }
    Start-Sleep -Seconds 5
}
if (-not $ok) { Say 'no target fastboot'; exit 1 }
Say 'target in fastboot, flashing super v0.42'

& $fb flash super (Join-Path $root 'build\super_v0.42.img') 2>&1 | Select-Object -Last 2 | ForEach-Object { Say $_ }
& $fb erase misc 2>&1 | Out-Null
& $fb set_active a 2>&1 | Out-Null
& $fb reboot 2>&1 | Out-Null

Say 'waiting for adb authorized (up to 20 min)'
$auth = $false
for ($i = 0; $i -lt 240; $i++) {
    $a = (& $adb devices 2>&1) -join ' '
    if ($a -match '\tdevice$') { $auth = $true; break }
    if ($a -match 'unauthorized') { if ($i % 12 -eq 0) { Say 'still unauthorized...' } }
    Start-Sleep -Seconds 5
}

if ($auth) {
    Say '=== ADB AUTHORIZED ==='
    Say ('boot_completed = ' + ((Adb 'getprop sys.boot_completed') -join ' ').Trim())
    Say ('bootanim       = ' + ((Adb 'getprop init.svc.bootanim') -join ' ').Trim())
    Say ('system_server  = ' + ((Adb 'pidof system_server') -join ' ').Trim())
    Say ('systemui       = ' + ((Adb 'pidof com.android.systemui') -join ' ').Trim())
    Say ('launcher       = ' + ((Adb 'pidof com.android.launcher3 || pidof com.oplus.launcher') -join ' ').Trim())
    Say '=== 最近 FATAL ==='
    (Adb "logcat -d 2>/dev/null | grep -A6 'FATAL EXCEPTION' | tail -40") | ForEach-Object { Say $_ }
    Say '=== 保存完整 logcat ==='
    & $adb logcat -d -v threadtime 2>&1 | Set-Content (Join-Path $root 'build\logcat_v042.txt') -Encoding UTF8
    Say 'saved build\logcat_v042.txt'
} else {
    Say 'adb never authorized'
}
Say 'done'
