# 把 super.img 解成单分区镜像（支持稀疏镜像，自动转 raw 再解）
# 用法: .\unpack_stock.ps1 [-Super <路径>] [-Parts <输出目录>]
param(
  [string]$Super = 'D:\Xiaomi11\flash06\super.img',
  [string]$Parts = 'D:\Xiaomi11\mi11-work\build\parts',
  [string]$WorkDir = 'D:\Xiaomi11\mi11-work\build',
  [string]$Python = 'C:\Python314\python.exe'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$unpack = Join-Path $root 'tools\lpunpack.py'
$simg2img = Join-Path $root 'tools\mk\simg2img.exe'
if (-not (Test-Path $Python)) { $Python = 'python' }

if (-not (Test-Path $Super)) { throw "找不到 super: $Super" }
New-Item -ItemType Directory -Force -Path $Parts, $WorkDir | Out-Null

# 判断是否稀疏（魔数 3A FF 26 ED）
$fs = [System.IO.File]::OpenRead($Super)
$head = New-Object byte[] 4
[void]$fs.Read($head, 0, 4)
$fs.Close()
$isSparse = ($head[0] -eq 0x3A -and $head[1] -eq 0xFF -and $head[2] -eq 0x26 -and $head[3] -eq 0xED)

$src = $Super
if ($isSparse) {
  $raw = Join-Path $WorkDir 'super.raw'
  if (-not (Test-Path $raw) -or (Get-Item $raw).Length -eq 0) {
    Write-Host "稀疏镜像，转 raw: $raw"
    & $simg2img $Super $raw
    if ($LASTEXITCODE -ne 0) { throw "simg2img 失败" }
  } else {
    Write-Host "复用已有 raw: $raw"
  }
  $src = $raw
}

Write-Host "解析并解包 -> $Parts"
& $Python $unpack info $src
if ($LASTEXITCODE -ne 0) { throw "解析失败" }
& $Python $unpack unpack $src $Parts
if ($LASTEXITCODE -ne 0) { throw "解包失败" }

Get-ChildItem $Parts -File | Sort-Object Length -Descending |
  Select-Object Name, @{ n = 'MiB'; e = { [math]::Round($_.Length / 1MB, 1) } } |
  Format-Table -AutoSize
