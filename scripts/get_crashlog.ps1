$ExpectedSerial = '29d65004'
# 从 recovery 模式抓取失败启动的崩溃日志（tombstones / dropbox）
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$pt   = Join-Path $root 'tools\platform-tools'
$fb   = Join-Path $pt 'fastboot.exe'
$adb  = Join-Path $pt 'adb.exe'
$log  = Join-Path $root 'build\crashlog.log'
$dump = Join-Path $root 'build\crash'

function Say($m) {
    $t = (Get-Date).ToString('HH:mm:ss')
    Write-Output "[$t] $m"
    Add-Content $log "[$t] $m" -Encoding UTF8
}

Set-Content $log '' -Encoding UTF8
# --- 设备守卫 ---
$d = @(& $fb devices 2>&1 | Where-Object { $_ -match '\s+fastboot$' })
if ($d.Count -gt 0) {
    $s = ($d[0] -split '\s+')[0]
    if ($s -ne $ExpectedSerial) { Write-Output "序列号不匹配: $s (期望 $ExpectedSerial)"; exit 2 }
}
# --- 守卫结束 ---

New-Item -ItemType Directory -Force -Path $dump | Out-Null

Say 'waiting for fastboot (up to 30 min)'
$ok = $false
for ($i = 0; $i -lt 360; $i++) {
    if ((& $fb devices 2>&1) -match 'fastboot') { $ok = $true; break }
    Start-Sleep -Seconds 5
}
if (-not $ok) { Say 'no fastboot, abort'; exit 1 }

Say 'flashing stock vendor_boot (forces recovery mode), keeping our boot with adb_keys'
& $fb flash vendor_boot (Join-Path $root 'vendor_boot_stock.img') 2>&1 | Select-Object -Last 1 | ForEach-Object { Say $_ }
& $fb erase misc 2>&1 | Out-Null
& $fb set_active a 2>&1 | Out-Null
& $fb reboot 2>&1 | Out-Null

Say 'waiting for recovery adb (up to 20 min)'
for ($i = 0; $i -lt 120; $i++) {
    if ((& $adb devices 2>&1) -match '\t(recovery|device)$') { Say 'adb up'; break }
    Start-Sleep -Seconds 10
}

Start-Sleep -Seconds 5
Say '=== /data mount ==='
(& $adb shell "mkdir -p /mnt/data; mount -t f2fs /dev/block/by-name/userdata /mnt/data 2>/dev/null || mount -t ext4 /dev/block/by-name/userdata /mnt/data 2>/dev/null; ls /mnt/data 2>&1 | head -20" 2>&1) |
    ForEach-Object { Say $_ }

Say '=== tombstones ==='
(& $adb shell "ls -l /mnt/data/tombstones 2>&1 | tail -10" 2>&1) | ForEach-Object { Say $_ }

Say '=== dropbox ==='
(& $adb shell "ls -l /mnt/data/system/dropbox 2>&1 | tail -15" 2>&1) | ForEach-Object { Say $_ }

Say '=== pulling interesting files ==='
(& $adb shell "for f in /mnt/data/tombstones/tombstone_*; do echo \$f; done 2>/dev/null | tail -5" 2>&1) | ForEach-Object { Say $_ }
& $adb pull /mnt/data/tombstones $dump 2>&1 | Select-Object -Last 2 | ForEach-Object { Say $_ }
& $adb pull /mnt/data/system/dropbox $dump 2>&1 | Select-Object -Last 2 | ForEach-Object { Say $_ }

Say '=== newest dropbox entries ==='
(& $adb shell "ls -t /mnt/data/system/dropbox 2>/dev/null | head -5" 2>&1) | ForEach-Object { Say $_ }

Say 'crashlog done'
