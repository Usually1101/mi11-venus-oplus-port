$ExpectedSerial = '29d65004'
# v0.29b 诊断流程：刷入带 klog 钩子的包 -> 等失败 -> 切 recovery -> 读 cust 日志
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$pt   = Join-Path $root 'tools\platform-tools'
$fb   = Join-Path $pt 'fastboot.exe'
$adb  = Join-Path $pt 'adb.exe'
$img  = Join-Path $root 'out\mi11-venus-v0.29\images'
$log  = Join-Path $root 'build\diag_v029.log'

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

Say 'diag start: waiting for fastboot (up to 30 min)'

$ok = $false
for ($i = 0; $i -lt 360; $i++) {
    if ((& $fb devices 2>&1) -match 'fastboot') { $ok = $true; break }
    Start-Sleep -Seconds 5
}
if (-not $ok) { Say 'no fastboot device, abort'; exit 1 }
Say 'fastboot detected, flashing v0.29b'

& (Join-Path $root 'scripts\flash_fastboot.ps1') -ImagesDir $img -Yes -IncludeVbmeta 2>&1 |
    ForEach-Object { $_.ToString() } | Add-Content $log -Encoding UTF8

Say 'wiping userdata/metadata/misc'
& $fb erase userdata 2>&1 | Out-Null
& $fb erase metadata 2>&1 | Out-Null
& $fb erase misc 2>&1 | Out-Null
& $fb set_active a 2>&1 | Out-Null
& $fb reboot 2>&1 | Out-Null

Say 'letting it boot and write klog into cust (6 min)'
Start-Sleep -Seconds 360

Say 'waiting for fastboot to come back (bootloader fallback, up to 15 min)'
$back = $false
for ($i = 0; $i -lt 180; $i++) {
    if ((& $fb devices 2>&1) -match 'fastboot') { $back = $true; break }
    Start-Sleep -Seconds 5
}
if (-not $back) {
    Say 'device did not return to fastboot automatically; manual step needed'
    exit 2
}

Say 'switching to recovery mode (stock vendor_boot, keep our boot with adb_keys)'
& $fb flash vendor_boot (Join-Path $root 'vendor_boot_stock.img') 2>&1 | Select-Object -Last 1 | ForEach-Object { Say $_ }
& $fb erase misc 2>&1 | Out-Null
& $fb set_active a 2>&1 | Out-Null
& $fb reboot 2>&1 | Out-Null

Say 'waiting for recovery adb (up to 15 min)'
for ($i = 0; $i -lt 90; $i++) {
    if ((& $adb devices 2>&1) -match '\t(recovery|device)$') { Say 'adb up'; break }
    Start-Sleep -Seconds 10
}

Start-Sleep -Seconds 10
Say '=== cust contents ==='
(& $adb shell "mkdir -p /mnt/cust; mount -t ext4 -o rw /dev/block/by-name/cust /mnt/cust 2>/dev/null; ls -l /mnt/cust/ | head -5" 2>&1) |
    ForEach-Object { Say $_ }
Say '=== klog tail ==='
(& $adb shell "wc -l /mnt/cust/klog.txt 2>/dev/null; tail -60 /mnt/cust/klog.txt 2>/dev/null" 2>&1) |
    ForEach-Object { $_.ToString() } | Add-Content $log -Encoding UTF8
Say 'diag done'
