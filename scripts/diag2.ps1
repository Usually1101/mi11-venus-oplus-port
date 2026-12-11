$ExpectedSerial = '29d65004'
# 一次性诊断：recovery 里检查 /data 状态 + 拉崩溃日志 + 重写 adb_keys
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$pt   = Join-Path $root 'tools\platform-tools'
$fb   = Join-Path $pt 'fastboot.exe'
$adb  = Join-Path $pt 'adb.exe'
$log  = Join-Path $root 'build\diag2.log'
$dump = Join-Path $root 'build\crash2'
$pub  = Join-Path $env:USERPROFILE '.android\adbkey.pub'

function Say($m) {
    $t = (Get-Date).ToString('HH:mm:ss')
    Write-Output "[$t] $m"
    Add-Content $log "[$t] $m" -Encoding UTF8
}
function Sh($cmd) {
    (& $adb shell $cmd 2>&1) | ForEach-Object { Say $_ }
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
$key = (Get-Content $pub -Raw).Trim()

Say 'wait fastboot (40 min)'
$ok = $false
for ($i = 0; $i -lt 480; $i++) {
    if ((& $fb devices 2>&1) -match 'fastboot') { $ok = $true; break }
    Start-Sleep -Seconds 5
}
if (-not $ok) { Say 'no fastboot'; exit 1 }

Say 'to recovery mode'
& $fb flash vendor_boot (Join-Path $root 'vendor_boot_stock.img') 2>&1 | Select-Object -Last 1 | ForEach-Object { Say $_ }
& $fb erase misc 2>&1 | Out-Null
& $fb set_active a 2>&1 | Out-Null
& $fb reboot 2>&1 | Out-Null

Say 'waiting recovery adb'
for ($i = 0; $i -lt 90; $i++) {
    if ((& $adb devices 2>&1) -match '\t(recovery|device)$') { Say 'adb up'; break }
    Start-Sleep -Seconds 10
}

Say '=== mount /data ==='
Sh "mkdir -p /mnt/data; mount -t f2fs /dev/block/by-name/userdata /mnt/data 2>&1; mount | grep mnt/data"
Say '=== does our adb_keys survive? ==='
Sh "ls -l /mnt/data/misc/adb/ 2>&1; wc -c /mnt/data/misc/adb/adb_keys 2>&1"
Say '=== /data top level ==='
Sh "ls -la /mnt/data 2>&1 | head -25"
Say '=== tombstones / dropbox / anr ==='
Sh "ls -l /mnt/data/tombstones 2>&1 | tail -8; echo ---; ls -t /mnt/data/system/dropbox 2>&1 | head -8; echo ---; ls -l /mnt/data/anr 2>&1 | tail -5"
Say '=== pstore ==='
Sh "ls -la /sys/fs/pstore 2>&1 | head -10"
Say '=== metadata (fbe keys) ==='
Sh "mkdir -p /mnt/meta; mount -t ext4 /dev/block/by-name/metadata /mnt/meta 2>&1; ls -la /mnt/meta 2>&1 | head -10; ls -la /mnt/meta/vold 2>&1 | head -10"

Say '=== pull crash dirs ==='
& $adb pull /mnt/data/tombstones $dump 2>&1 | Select-Object -Last 1 | ForEach-Object { Say $_ }
& $adb pull /mnt/data/system/dropbox $dump 2>&1 | Select-Object -Last 1 | ForEach-Object { Say $_ }

Say '=== rewrite adb_keys ==='
Sh "mkdir -p /mnt/data/misc/adb; printf '%s\n' '$key' > /mnt/data/misc/adb/adb_keys; chown system:shell /mnt/data/misc/adb/adb_keys; chmod 0640 /mnt/data/misc/adb/adb_keys; sync; ls -l /mnt/data/misc/adb/adb_keys"

Say '=== back to bootloader ==='
& $adb reboot bootloader 2>&1 | Out-Null
$ok2 = $false
for ($i = 0; $i -lt 60; $i++) {
    if ((& $fb devices 2>&1) -match 'fastboot') { $ok2 = $true; break }
    Start-Sleep -Seconds 5
}
if ($ok2) {
    Say 'restore vb_force and boot'
    & $fb flash vendor_boot (Join-Path $root 'build\vb_force\vendor_boot_force.img') 2>&1 | Select-Object -Last 1 | ForEach-Object { Say $_ }
    & $fb erase misc 2>&1 | Out-Null
    & $fb set_active a 2>&1 | Out-Null
    & $fb reboot 2>&1 | Out-Null
    Say 'waiting adb (12 min)'
    for ($i = 0; $i -lt 72; $i++) {
        if ((& $adb devices 2>&1) -match '\tdevice$') { Say 'ADB AUTHORIZED'; break }
        Start-Sleep -Seconds 10
    }
}
Say 'diag2 done'
