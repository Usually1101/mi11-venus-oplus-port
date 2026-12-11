# 刷 v0.44（含 mi_ext 分区）并验证应用是否能启动
# 前提：手机已充电、在 fastboot
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$pt   = Join-Path $root 'tools\platform-tools'
$fb   = Join-Path $pt 'fastboot.exe'
$adb  = Join-Path $pt 'adb.exe'
$log  = Join-Path $root 'build\v044_run.log'

function Say($m) {
    $t = (Get-Date).ToString('HH:mm:ss')
    Write-Output "[$t] $m"
    Add-Content $log "[$t] $m" -Encoding UTF8
}
Set-Content $log '' -Encoding UTF8

Say 'waiting for target fastboot (40 min)'
$ok = $false
for ($i = 0; $i -lt 480; $i++) {
    $d = @(& $fb devices 2>&1 | Where-Object { $_ -match '\s+fastboot$' })
    if ($d.Count -gt 0 -and (($d[0] -split '\s+')[0]) -eq '29d65004') { $ok = $true; break }
    Start-Sleep -Seconds 5
}
if (-not $ok) { Say 'no target device'; exit 1 }

Say 'flashing super v0.44 (6 partitions, includes mi_ext_a)'
& $fb flash super (Join-Path $root 'build\super_v0.44.img') 2>&1 | Select-Object -Last 2 | ForEach-Object { Say $_ }
& $fb erase misc 2>&1 | Out-Null
& $fb set_active a 2>&1 | Out-Null
& $fb reboot 2>&1 | Out-Null

Say 'waiting for adb (20 min)'
for ($i = 0; $i -lt 240; $i++) {
    if (((& $adb devices 2>&1) -join ' ') -match '\tdevice$') { Say 'adb up'; break }
    Start-Sleep -Seconds 5
}

Say '=== 关键验证 ==='
(& $adb shell "mount | grep mi_ext" 2>&1) | ForEach-Object { Say $_ }
Say ('boot_completed = ' + ((& $adb shell getprop sys.boot_completed 2>&1) -join ' ').Trim())
Say ('systemui      = ' + ((& $adb shell pidof com.android.systemui 2>&1) -join ' ').Trim())
Say ('settings      = ' + ((& $adb shell pidof com.android.settings 2>&1) -join ' ').Trim())
Say '--- 启动 settings 测试 ---'
(& $adb shell "am start -n com.android.settings/.Settings" 2>&1) | ForEach-Object { Say $_ }
Start-Sleep -Seconds 12
Say ('settings after = ' + ((& $adb shell pidof com.android.settings 2>&1) -join ' ').Trim())
Say '--- 最近 attach / abort ---'
(& $adb shell "logcat -d 2>/dev/null | grep -E 'failed to attach|Abort message|dalvik-cache ownership' | tail -8" 2>&1) | ForEach-Object { Say $_ }
Say 'done'
