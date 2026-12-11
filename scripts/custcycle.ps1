# 全自动：刷 v0.35 -> 启动写日志 -> 自动回 bootloader -> 切 recovery -> 读 cust 日志
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$pt   = Join-Path $root 'tools\platform-tools'
$fb   = Join-Path $pt 'fastboot.exe'
$adb  = Join-Path $pt 'adb.exe'
$log  = Join-Path $root 'build\custcycle.log'
$dump = Join-Path $root 'build\custdump'

function Say($m) {
    $t = (Get-Date).ToString('HH:mm:ss')
    Write-Output "[$t] $m"
    Add-Content $log "[$t] $m" -Encoding UTF8
}
function Sh($c) { (& $adb shell $c 2>&1) | ForEach-Object { Say $_ } }
function WaitFb($sec) {
    for ($i = 0; $i -lt ($sec / 5); $i++) {
        $d = @(& $fb devices 2>&1 | Where-Object { $_ -match '\s+fastboot$' })
        if ($d.Count -gt 0 -and (($d[0] -split '\s+')[0]) -eq '29d65004') { return $true }
        Start-Sleep -Seconds 5
    }
    return $false
}

Set-Content $log '' -Encoding UTF8
New-Item -ItemType Directory -Force -Path $dump | Out-Null

Say 'step0: if in recovery, reboot to bootloader'
& $adb reboot bootloader 2>&1 | Out-Null
if (-not (WaitFb 180)) { Say 'no fastboot'; exit 1 }
Say 'fastboot ok'

Say 'step1: flash v0.35'
& $fb flash boot (Join-Path $root 'build\boot_adb\boot_dbg.img') 2>&1 | Select-Object -Last 1 | ForEach-Object { Say $_ }
& $fb flash vendor_boot (Join-Path $root 'build\vb_force\vendor_boot_force.img') 2>&1 | Select-Object -Last 1 | ForEach-Object { Say $_ }
& $fb flash super (Join-Path $root 'build\super_v0.35.img') 2>&1 | Select-Object -Last 2 | ForEach-Object { Say $_ }
& $fb erase misc 2>&1 | Out-Null
& $fb set_active a 2>&1 | Out-Null
& $fb reboot 2>&1 | Out-Null

Say 'step2: let it boot and write logs (auto reboots to bootloader after ~100s)'
if (-not (WaitFb 600)) { Say 'device did not come back to fastboot'; exit 2 }
Say 'device is back in fastboot'

Say 'step3: switch to recovery to read cust'
& $fb flash vendor_boot (Join-Path $root 'vendor_boot_stock.img') 2>&1 | Select-Object -Last 1 | ForEach-Object { Say $_ }
& $fb erase misc 2>&1 | Out-Null
& $fb set_active a 2>&1 | Out-Null
& $fb reboot 2>&1 | Out-Null
for ($i = 0; $i -lt 120; $i++) {
    if ((& $adb devices 2>&1) -match '\t(recovery|device)$') { Say 'recovery adb up'; break }
    Start-Sleep -Seconds 5
}

Say '=== mount cust ==='
Sh "mkdir -p /cust; mount -t ext4 -o ro /dev/block/by-name/cust /cust 2>&1; mount | grep cust"
Say '=== cust 日志文件 ==='
Sh "ls -la /cust/*.txt 2>&1"
Say '=== logcat FATAL 摘要 ==='
Sh "grep -aE 'FATAL|Fatal signal|died' /cust/logcat.txt 2>/dev/null | tail -25"
Say '=== logcat 尾部 60 行 ==='
Sh "tail -60 /cust/logcat.txt 2>/dev/null"
Say '=== kmsg 尾部 40 行 ==='
Sh "tail -40 /cust/kmsg.txt 2>/dev/null"
Say '=== pull ==='
& $adb pull /cust $dump 2>&1 | Select-Object -Last 1 | ForEach-Object { Say $_ }
Say 'custcycle done'
