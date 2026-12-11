# 从 zip 里按条目流式提取（大文件友好，避免一次读进内存）
param(
  [Parameter(Mandatory = $true)][string]$Zip,
  [Parameter(Mandatory = $true)][string]$Entry,
  [Parameter(Mandatory = $true)][string]$Out
)
Add-Type -AssemblyName System.IO.Compression.FileSystem
$z = [System.IO.Compression.ZipFile]::OpenRead($Zip)
try {
  $e = $z.GetEntry($Entry)
  if (-not $e) { throw "条目不存在: $Entry" }
  $in = $e.Open()
  $outDir = Split-Path $Out -Parent
  if ($outDir -and -not (Test-Path $outDir)) { New-Item -ItemType Directory -Force -Path $outDir | Out-Null }
  $fs = [System.IO.File]::Create($Out)
  try {
    $buf = New-Object byte[] (8MB)
    $total = 0
    while (($n = $in.Read($buf, 0, $buf.Length)) -gt 0) {
      $fs.Write($buf, 0, $n)
      $total += $n
    }
    "提取完成: $Entry -> $Out  ($([math]::Round($total/1MB,1)) MB)"
  } finally {
    $fs.Close(); $in.Close()
  }
} finally {
  $z.Dispose()
}
