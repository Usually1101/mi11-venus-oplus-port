# 读 /cache 里的日志（v0.33 的 cachelog 服务写进去的）
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$pt   = Join-Path $root 'tools\platform-tools'
$fb   = Join-Path $pt 'fastboot.exe'
$adb  = Join-Path $pt 'adb.exe'
$log  = Join-Path $root 'build\readcache.log'
$dump = Join-Path $root 'build\cachedump'

function Say($m) {
    $t = (Get-Date).ToString('HH:mm:ss')
    Write-Output "[$t] $m"
    Add-Content $log "[$t] $m" -Encoding UTF8
}
function Sh($c) { (& $adb shell $c 2>&1) | ForEach-Object { Say $_ } }

Set-Content $log '' -Encoding UTF8
New-Item -ItemType Directory -Force -Path $dump | Out-Null

Say 'wait target fastboot (45 min)'
$ok = $false
for ($i = 0; $i -lt 540; $i++) {
    $d = @(& $fb devices 2>&1 | Where-Object { $_ -match '\s+fastboot$' })
    if ($d.Count -gt 0) {
        if ((($d[0] -split '\s+')[0]) -eq '29d65004') { $ok = $true; break }
        else { Say "skip foreign device: $($d[0])" }
    }
    Start-Sleep -Seconds 5
}
if (-not $ok) { Say 'no target device'; exit 1 }
Say 'target in fastboot'

Say 'switch to recovery'
& $fb flash vendor_boot (Join-Path $root 'vendor_boot_stock.img') 2>&1 | Select-Object -Last 1 | ForEach-Object { Say $_ }
& $fb erase misc 2>&1 | Out-Null
& $fb set_active a 2>&1 | Out-Null
& $fb reboot 2>&1 | Out-Null
for ($i = 0; $i -lt 120; $i++) {
    if ((& $adb devices 2>&1) -match '\t(recovery|device)$') { Say 'recovery adb up'; break }
    Start-Sleep -Seconds 5
}

Say '=== mount cache ==='
Sh "mkdir -p /mnt/ca; mount -t ext4 -o ro /dev/block/by-name/cache /mnt/ca 2>&1; mount | grep mnt/ca"
Say '=== ls cache ==='
Sh "ls -la /mnt/ca 2>&1 | head -20"
Say '=== kmsg.txt 尾部 ==='
Sh "tail -60 /mnt/ca/kmsg.txt 2>&1"
Say '=== logcat.txt 大小 ==='
Sh "wc -c /mnt/ca/logcat.txt /mnt/ca/logcat.txt.* 2>/dev/null"
Say '=== logcat FATAL / error 摘要 ==='
Sh "grep -aE 'FATAL|Fatal signal|system_server.*died|Zygote.*died' /mnt/ca/logcat.txt 2>/dev/null | tail -30"
Say '=== logcat 尾部 ==='
Sh "tail -80 /mnt/ca/logcat.txt 2>/dev/null"

Say '=== pull ==='
& $adb pull /mnt/ca $dump 2>&1 | Select-Object -Last 1 | ForEach-Object { Say $_ }
Say 'readcache done'
