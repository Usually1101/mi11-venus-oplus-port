$ExpectedSerial = '29d65004'
# 通过 recovery 把主机 adb 公钥写进 /data/misc/adb/adb_keys，再切回正常启动
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$pt   = Join-Path $root 'tools\platform-tools'
$fb   = Join-Path $pt 'fastboot.exe'
$adb  = Join-Path $pt 'adb.exe'
$log  = Join-Path $root 'build\adbkey_fix.log'
$pub  = Join-Path $env:USERPROFILE '.android\adbkey.pub'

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

if (-not (Test-Path $pub)) { Say "no adb pubkey at $pub"; exit 1 }
$key = (Get-Content $pub -Raw).Trim()
Say "host pubkey: $($key.Substring(0, [Math]::Min(40, $key.Length)))..."

Say 'wait fastboot (45 min)'
$ok = $false
for ($i = 0; $i -lt 540; $i++) {
    if ((& $fb devices 2>&1) -match 'fastboot') { $ok = $true; break }
    Start-Sleep -Seconds 5
}
if (-not $ok) { Say 'no fastboot'; exit 1 }

Say 'step1: stock vendor_boot -> recovery mode'
& $fb flash vendor_boot (Join-Path $root 'vendor_boot_stock.img') 2>&1 | Select-Object -Last 1 | ForEach-Object { Say $_ }
& $fb set_active a 2>&1 | Out-Null
& $fb reboot 2>&1 | Out-Null

Say 'waiting recovery adb (15 min)'
for ($i = 0; $i -lt 90; $i++) {
    if ((& $adb devices 2>&1) -match '\t(recovery|device)$') { Say 'recovery adb up'; break }
    Start-Sleep -Seconds 10
}

Say 'mounting /data and writing adb_keys'
(& $adb shell "mkdir -p /mnt/data; mount -t f2fs /dev/block/by-name/userdata /mnt/data 2>/dev/null; mkdir -p /mnt/data/misc/adb; echo '$key' > /mnt/data/misc/adb/adb_keys; chown system:shell /mnt/data/misc/adb/adb_keys 2>/dev/null; chmod 0640 /mnt/data/misc/adb/adb_keys; ls -lZ /mnt/data/misc/adb/ 2>&1" 2>&1) |
    ForEach-Object { Say $_ }

Say 'back to bootloader'
& $adb reboot bootloader 2>&1 | Out-Null
$ok2 = $false
for ($i = 0; $i -lt 90; $i++) {
    if ((& $fb devices 2>&1) -match 'fastboot') { $ok2 = $true; break }
    Start-Sleep -Seconds 5
}
if (-not $ok2) { Say 'no fastboot after recovery'; exit 2 }

Say 'step2: restore force_normal_boot vendor_boot and boot'
& $fb flash vendor_boot (Join-Path $root 'build\vb_force\vendor_boot_force.img') 2>&1 | Select-Object -Last 1 | ForEach-Object { Say $_ }
& $fb erase misc 2>&1 | Out-Null
& $fb set_active a 2>&1 | Out-Null
& $fb reboot 2>&1 | Out-Null

Say 'waiting adb (15 min)'
for ($i = 0; $i -lt 90; $i++) {
    if ((& $adb devices 2>&1) -match '\tdevice$') { Say 'ADB AUTHORIZED'; break }
    Start-Sleep -Seconds 10
}
Start-Sleep -Seconds 60
Say ('boot_completed = ' + ((& $adb shell getprop sys.boot_completed 2>&1) -join ' ').Trim())
Say ('system_server  = ' + ((& $adb shell pidof system_server 2>&1) -join ' ').Trim())
Say ('SystemUI       = ' + ((& $adb shell pidof com.android.systemui 2>&1) -join ' ').Trim())
Say 'done'
