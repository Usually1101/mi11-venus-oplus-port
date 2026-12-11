# 全 EDL 循环：reset -> 启动记录日志 -> 自动回 bootloader -> fastboot oem edl -> 读 cust
$ErrorActionPreference = 'Continue'
$Bin  = 'C:\Program Files\UotanToolbox\Bin'
$Work = 'D:\Xiaomi11\edlwork'
$Pt   = 'D:\Xiaomi11\mi11-work\tools\platform-tools'
$fb   = Join-Path $Pt 'fastboot.exe'
$adb  = Join-Path $Pt 'adb.exe'
$Log  = Join-Path $Work 'edl_cycle.log'

function Say($m) {
    $l = "[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $m
    Write-Output $l
    Add-Content -Path $Log -Value $l -Encoding UTF8
}
function Get-9008Port {
    $d = Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue |
         Where-Object { $_.InstanceId -like 'USB\VID_05C6&PID_9008*' }
    foreach ($x in $d) { if ($x.FriendlyName -match '\((COM\d+)\)') { return $Matches[1] } }
    return $null
}

Set-Content -Path $Log -Value '' -Encoding UTF8

Say 'step1: reset device from firehose'
& "$Bin\fh_loader.exe" --port="\\.\COM8" --sendxml="power_reset.xml" --search_path="$Work" --noprompt --memoryname=ufs --loglevel=1 2>&1 |
    Select-Object -Last 3 | ForEach-Object { Say $_ }

Say 'step2: wait for boot + logging window (7 min)'
Start-Sleep -Seconds 420

Say 'step3: wait for fastboot (device reboots itself to bootloader after ~6 min)'
$ok = $false
for ($i = 0; $i -lt 120; $i++) {
    $d = @(& $fb devices 2>&1 | Where-Object { $_ -match '\s+fastboot$' })
    if ($d.Count -gt 0 -and (($d[0] -split '\s+')[0]) -eq '29d65004') { $ok = $true; break }
    Start-Sleep -Seconds 5
}
if (-not $ok) { Say 'device did not reach fastboot'; exit 1 }
Say 'in fastboot'

Say 'step4: fastboot oem edl'
& $fb oem edl 2>&1 | Select-Object -Last 2 | ForEach-Object { Say $_ }
$port = $null
for ($i = 0; $i -lt 120; $i++) { $port = Get-9008Port; if ($port) { break }; Start-Sleep -Seconds 2 }
if (-not $port) { Say 'no 9008 after oem edl'; exit 2 }
Say "9008 on $port"

Say 'step5: load programmer'
Start-Sleep -Seconds 1
$out = & "$Bin\QSaharaServer.exe" -p "\\.\$port" -s "13:D:\Xiaomi11\mi-noauth_888.elf" -v 2 -t 40 2>&1
if (($out | Out-String) -notmatch 'SUCCESS') { Say 'sahara failed'; exit 3 }
Say 'loader up'

Say 'step6: read cust (1 GiB, 4 chunks)'
& "$Bin\fh_loader.exe" --port="\\.\$port" --sendxml="read_cust.xml" --search_path="$Work" --mainoutputdir="$Work" --noprompt --zlpawarehost=1 --memoryname=ufs --loglevel=1 2>&1 |
    Select-Object -Last 3 | ForEach-Object { Say $_ }

Say 'step7: extract logs'
$py = 'C:\Python314\python.exe'
& $py -c @"
import glob
markers = (b'late-custlog start', b'init-custlog start', b'=== ')
best = None
for fn in sorted(glob.glob(r'$Work\cust_part*.bin')):
    d = open(fn,'rb').read()
    for m in markers:
        i = d.find(m)
        if i >= 0:
            print(fn, m.decode(), 'at', i)
            if best is None or 'late' in m.decode():
                best = (fn, i)
if best:
    fn, i = best
    d = open(fn,'rb').read()
    seg = d[i:i+8000000].decode('utf-8','replace')
    lines = [l for l in seg.split('\n') if l.strip() and sum(1 for c in l if 32 <= ord(c) < 127) > len(l)*0.7]
    open(r'$Work\custlog2.txt','w',encoding='utf-8').write('\n'.join(lines))
    print('exported', len(lines), 'lines to custlog2.txt')
"@
Say 'cycle done'
