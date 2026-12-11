# 只读诊断：检查 /data /metadata 是否被格式化、第一阶段的报错
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$pt   = Join-Path $root 'tools\platform-tools'
$fb   = Join-Path $pt 'fastboot.exe'
$adb  = Join-Path $pt 'adb.exe'
$log  = Join-Path $root 'build\datadiag.log'

function Say($m) {
    $t = (Get-Date).ToString('HH:mm:ss')
    Write-Output "[$t] $m"
    Add-Content $log "[$t] $m" -Encoding UTF8
}
function Sh($c) { (& $adb shell $c 2>&1) | ForEach-Object { Say $_ } }

Set-Content $log '' -Encoding UTF8
Say 'wait target fastboot (40 min)'
$ok = $false
for ($i = 0; $i -lt 480; $i++) {
    $d = @(& $fb devices 2>&1 | Where-Object { $_ -match '\s+fastboot$' })
    if ($d.Count -gt 0 -and (($d[0] -split '\s+')[0]) -eq '29d65004') { $ok = $true; break }
    Start-Sleep -Seconds 5
}
if (-not $ok) { Say 'no target device'; exit 1 }
Say 'target detected'

Say 'switch to recovery'
& $fb flash vendor_boot (Join-Path $root 'vendor_boot_stock.img') 2>&1 | Select-Object -Last 1 | ForEach-Object { Say $_ }
& $fb erase misc 2>&1 | Out-Null
& $fb set_active a 2>&1 | Out-Null
& $fb reboot 2>&1 | Out-Null
for ($i = 0; $i -lt 120; $i++) {
    if ((& $adb devices 2>&1) -match '\t(recovery|device)$') { Say 'recovery adb up'; break }
    Start-Sleep -Seconds 5
}

Say '=== id / whoami ==='
Sh "id"
Say '=== blkid 关键分区 ==='
Sh "blkid /dev/block/by-name/userdata /dev/block/by-name/metadata 2>&1"
Say '=== userdata 前 4KB 的 magic ==='
Sh "dd if=/dev/block/by-name/userdata bs=1024 count=4 2>/dev/null | od -A d -t x1 | head -4"
Say '=== 尝试只读挂载 ==='
Sh "mkdir -p /mnt/d2; mount -t f2fs -o ro /dev/block/by-name/userdata /mnt/d2 2>&1; mount | grep d2"
Say '=== metadata 挂载与内容 ==='
Sh "mkdir -p /mnt/m2; mount -t ext4 -o ro /dev/block/by-name/metadata /mnt/m2 2>&1; ls -la /mnt/m2 2>&1 | head -12"
Say '=== 当前挂载表 ==='
Sh "mount | grep -E 'system|vendor|data|meta' | head -12"
Say '=== dmesg 里的 f2fs / data / vold 相关 ==='
Sh "dmesg | grep -iE 'f2fs|userdata|vold|metadata|dm-' | tail -30"
Say '=== 第一阶段日志（如有） ==='
Sh "ls -l /dev/kmsg 2>&1; dmesg | tail -15"
Say 'datadiag done'
