# 校验包内镜像完整性（不碰手机）
param(
  [string]$ImagesDir = (Join-Path $PSScriptRoot 'images'),
  [switch]$Write
)

$ErrorActionPreference = 'Stop'
$manifest = Join-Path (Split-Path $ImagesDir -Parent) 'manifest.sha256'

function Get-Hashes {
  if (-not (Test-Path $ImagesDir)) { throw "镜像目录不存在: $ImagesDir" }
  Get-ChildItem $ImagesDir -File | Sort-Object Name | ForEach-Object {
    $h = (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower()
    [pscustomobject]@{ Name = $_.Name; SizeMB = [math]::Round($_.Length / 1MB, 1); SHA256 = $h }
  }
}

$current = Get-Hashes
if ($Write) {
  $current | ForEach-Object { "{0}  {1}" -f $_.SHA256, $_.Name } | Set-Content $manifest -Encoding ASCII
  Write-Host "已写入清单: $manifest"
}

$current | Format-Table -AutoSize

# 与同目录 flash06 源文件对比（如果源还在）
$srcDirs = @('D:\Xiaomi11\flash06')
$map = @{
  'xbl.img' = 'xbl.elf'; 'xbl_config.img' = 'xbl_config.elf'; 'abl.img' = 'abl.elf'
  'imagefv.img' = 'imagefv.elf'; 'aop.img' = 'aop.mbn'; 'bluetooth.img' = 'BTFM.bin'
  'cpucp.img' = 'cpucp.elf'; 'devcfg.img' = 'devcfg.mbn'; 'dsp.img' = 'dspso.bin'
  'featenabler.img' = 'featenabler.mbn'; 'hyp.img' = 'hyp.mbn'; 'keymaster.img' = 'keymaster.mbn'
  'modem.img' = 'modem.img'; 'qupfw.img' = 'qupfw.elf'; 'shrm.img' = 'shrm.elf'; 'tz.img' = 'tz.mbn'
  'uefisecapp.img' = 'uefisecapp.mbn'; 'dtbo.img' = 'dtbo.img'; 'dtb.img' = 'dtb.img'
  'boot.img' = 'boot.img'; 'vendor_boot.img' = 'vendor_boot.img'; 'super.img' = 'super.img'
  'cust.img' = 'cust.img'
}

$bad = 0
foreach ($row in $current) {
  if (-not $map.ContainsKey($row.Name)) { continue }
  $srcName = $map[$row.Name]
  foreach ($d in $srcDirs) {
    $p = Join-Path $d $srcName
    if (Test-Path $p) {
      $sh = (Get-FileHash $p -Algorithm SHA256).Hash.ToLower()
      if ($sh -ne $row.SHA256) { Write-Warning "$($row.Name) 与 $p 不一致！"; $bad++ }
      break
    }
  }
}
if ($bad -eq 0) { Write-Host "`n全部镜像与源文件一致。" -ForegroundColor Green } else { Write-Warning "有 $bad 个镜像不一致" }
