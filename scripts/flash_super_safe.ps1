# Safe super flash: strict serial binding + image integrity check
# Usage: .\scripts\flash_super_safe.ps1 -Image .\build\super_v0.52.img [-Serial 29d65004] [-Reboot]
param(
    [Parameter(Mandatory = $true)][string]$Image,
    [string]$Serial = '29d65004',
    [switch]$Reboot
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$fb = Join-Path $root 'tools\platform-tools\fastboot.exe'
$adb = Join-Path $root 'tools\platform-tools\adb.exe'

if (-not (Test-Path $Image)) { throw "image not found: $Image" }
$img = (Resolve-Path $Image).Path
$size = (Get-Item $img).Length
Write-Host ("image: {0}  ({1:N2} GB)" -f $img, ($size / 1GB))

Write-Host '== check image structure =='
if ($size -gt 4096) {
    $hdr = New-Object byte[] 28
    $fs = [System.IO.File]::OpenRead($img)
    try { $null = $fs.Read($hdr, 0, 28) } finally { $fs.Close() }
    $magic = [BitConverter]::ToUInt32($hdr, 0)
    if ($magic -eq 3978755898) {
        $blkSz = [BitConverter]::ToUInt32($hdr, 12)
        $totalBlks = [BitConverter]::ToUInt32($hdr, 16)
        $totalChunks = [BitConverter]::ToUInt32($hdr, 20)
        Write-Host ("  sparse: blk={0} totalBlks={1} chunks={2}" -f $blkSz, $totalBlks, $totalChunks)
        $fs = [System.IO.File]::OpenRead($img)
        try {
            $buf = New-Object byte[] 12
            $pos = 28L
            $written = 0L
            for ($i = 0; $i -lt $totalChunks; $i++) {
                $fs.Position = $pos
                $n = $fs.Read($buf, 0, 12)
                if ($n -lt 12) { throw "chunk header truncated at index $i" }
                $csz = [BitConverter]::ToUInt32($buf, 8)
                $cblk = [BitConverter]::ToUInt32($buf, 4)
                if ($csz -lt 12) { throw "bad chunk size $csz at index $i" }
                $pos += $csz
                $written += $cblk
            }
            if ($pos -ne $size) { throw "chunk sum $pos != file size $size (truncated image)" }
            if ($written -ne $totalBlks) { throw "block sum $written != header $totalBlks" }
            Write-Host '  sparse structure OK'
        } finally { $fs.Close() }
    } else {
        Write-Host '  raw (non-sparse) image'
    }
}

Write-Host '== locate target device =='
$target = $null
for ($i = 0; $i -lt 20; $i++) {
    $out = & $fb devices 2>&1
    $target = $out | Where-Object { $_ -match ('^' + [regex]::Escape($Serial) + '\s+fastboot') }
    if ($target) { break }
    Start-Sleep -Seconds 3
}
if (-not $target) {
    Write-Host ("fastboot device {0} not found. Connected:" -f $Serial) -ForegroundColor Red
    & $fb devices 2>&1 | ForEach-Object { Write-Host "   $_" }
    throw 'target device not in fastboot'
}
Write-Host ("  locked device: {0}" -f $Serial)

Write-Host '== flash super =='
& $fb -s $Serial flash super $img
if ($LASTEXITCODE -ne 0) { throw 'flash failed' }
& $fb -s $Serial set_active a
if ($Reboot) {
    Write-Host '== reboot =='
    & $fb -s $Serial reboot
    Write-Host 'waiting for adb...'
    for ($i = 0; $i -lt 180; $i++) {
        if (((& $adb devices 2>&1) -join ' ') -match '\tdevice$') { Write-Host 'adb connected'; break }
        Start-Sleep -Seconds 5
    }
}
Write-Host 'done' -ForegroundColor Green
