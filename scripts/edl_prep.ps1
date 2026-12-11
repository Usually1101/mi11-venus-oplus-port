# EDL 准备：等 9008 -> 加载 programmer -> 打印 GPT（用于定位 cust）
$ErrorActionPreference = 'Continue'
$Bin    = 'C:\Program Files\UotanToolbox\Bin'
$Work   = 'D:\Xiaomi11\edlwork'
$Loader = 'D:\Xiaomi11\mi-noauth_888.elf'
$Log    = Join-Path $Work 'cust_edl.log'
$PgtOut = Join-Path $Work 'printgpt_cust.log'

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
Say 'waiting for 9008 (up to 40 min) - hold Vol+ and Vol- then plug USB'
$port = $null
$end = (Get-Date).AddMinutes(40)
while ((Get-Date) -lt $end) {
    $port = Get-9008Port
    if ($port) { break }
    Start-Sleep -Milliseconds 400
}
if (-not $port) { Say 'no 9008 device'; exit 1 }
Say "device on $port"

Start-Sleep -Seconds 1
$out = & "$Bin\QSaharaServer.exe" -p "\\.\$port" -s "13:$Loader" -v 2 -t 40 2>&1
($out | Out-String) | Add-Content -Path $Log -Encoding UTF8
if (($out | Out-String) -notmatch 'SUCCESS') { Say 'sahara loader FAILED'; exit 2 }
Say 'loader up'

Say 'printing GPT'
& "$Bin\fh_loader.exe" --port="\\.\$port" --printgpt --noprompt --memoryname=ufs --loglevel=1 2>&1 |
    ForEach-Object { $_.ToString() } | Set-Content -Path $PgtOut -Encoding UTF8
Say "gpt dumped: $PgtOut"
Select-String -Path $PgtOut -Pattern 'cust' -Context 1,3 | Select-Object -First 3 | ForEach-Object {
    Say ('  ' + $_.Line.Trim())
}
Say 'edl_prep done (device stays in firehose; do not unplug)'
