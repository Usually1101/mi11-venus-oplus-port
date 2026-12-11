# recovery 取证：oops(panic) + dmesg + 最近一次启动的残留信息
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$pt   = Join-Path $root 'tools\platform-tools'
$adb  = Join-Path $pt 'adb.exe'
$dump = Join-Path $root 'build\rec'
$log  = Join-Path $root 'build\rec_run.log'

function Say($m) {
    $t = (Get-Date).ToString('HH:mm:ss')
    Write-Output "[$t] $m"
    Add-Content $log "[$t] $m" -Encoding UTF8
}

Set-Content $log '' -Encoding UTF8
New-Item -ItemType Directory -Force -Path $dump | Out-Null
Remove-Item "$dump\*" -Force -ErrorAction SilentlyContinue

Say 'waiting for adb (recovery), up to 15 min'
$ok = $false
for ($i = 0; $i -lt 180; $i++) {
    $a = (& $adb devices 2>&1) -join ' '
    if ($a -match '\t(recovery|device)$') { $ok = $true; break }
    Start-Sleep -Seconds 5
}
if (-not $ok) { Say 'no adb'; exit 1 }
Say ('adb: ' + ((& $adb devices -l 2>&1) -join ' '))

Say '=== oops (kernel panic log) ==='
$oops = (& $adb shell "dd if=/dev/block/by-name/oops bs=4096 2>/dev/null | strings -n 6 | head -400" 2>&1)
$oops | Set-Content (Join-Path $dump 'oops_strings.txt') -Encoding UTF8
$oops | Select-Object -First 60 | ForEach-Object { Say $_ }

Say '=== dmesg tail ==='
$dm = (& $adb shell "dmesg 2>/dev/null | tail -80" 2>&1)
$dm | Set-Content (Join-Path $dump 'dmesg.txt') -Encoding UTF8
$dm | Select-Object -Last 25 | ForEach-Object { Say $_ }

Say '=== 挂载与最后状态 ==='
(& $adb shell "mount | grep -E ' /data | /system | /vendor ' 2>&1; getprop ro.boot.slot_suffix; getprop sys.boot_completed" 2>&1) | ForEach-Object { Say $_ }

Say 'done'
