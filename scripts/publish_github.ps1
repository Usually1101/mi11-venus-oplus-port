# 把移植工程推到 GitHub，并创建 v0.48 release（含 2 个分片资产）
# 前置：gh auth login（或 echo <token> | gh auth login --with-token）
param(
    [string]$Repo = 'mi11-venus-oplus-port',
    [switch]$Private,
    [string]$Tag = 'v0.48',
    [switch]$SkipRelease
)
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$repoDir = Join-Path $root 'repo'
$outDir = Join-Path $root 'out'

Write-Host '== 1. 检查 gh 登录 =='
$status = & gh auth status 2>&1 | Out-String
if ($status -notmatch 'Logged in') {
    Write-Host '尚未登录：请先运行 gh auth login' -ForegroundColor Red
    Write-Host $status
    exit 1
}
$user = (& gh api user --jq .login 2>&1 | Out-String).Trim()
Write-Host "已登录: $user"

Write-Host '== 2. 创建仓库（如已存在则跳过） =='
if ($Private) { $visibility = '--private' } else { $visibility = '--public' }
& gh repo view "$user/$Repo" 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    & gh repo create "$Repo" $visibility --description 'Xiaomi 11 (venus) port of OnePlus 9 Pro OxygenOS 14 - boots to full UI' 2>&1 | Out-String | Write-Host
} else {
    Write-Host "仓库已存在: $user/$Repo"
}

Write-Host '== 3. 推送代码 =='
Push-Location $repoDir
try {
    & git remote remove origin 2>&1 | Out-Null
    & git remote add origin "https://github.com/$user/$Repo.git" 2>&1 | Out-Null
    & git branch -M main 2>&1 | Out-Null
    & git push -u origin main --force 2>&1 | Out-String | Write-Host
} finally {
    Pop-Location
}

if ($SkipRelease) {
    Write-Host '== 跳过 release =='
    exit 0
}

Write-Host '== 4. 创建 release 并上传分片 =='
$p1 = Join-Path $outDir 'mi11-venus-v0.48-flashable.7z.part1'
$p2 = Join-Path $outDir 'mi11-venus-v0.48-flashable.7z.part2'
foreach ($p in @($p1, $p2)) {
    if (-not (Test-Path $p)) { Write-Host "缺少分片: $p" -ForegroundColor Red; exit 2 }
}

$notes = @'
小米 11 (venus) 移植 OnePlus 9 Pro OxygenOS 14 —— **已成功进入完整系统 UI**。

## 刷机包（2 个分片，合并后用 7-Zip 解压）

```
cat mi11-venus-v0.48-flashable.7z.part1 mi11-venus-v0.48-flashable.7z.part2 > mi11-venus-v0.48-flashable.7z
# Windows:
copy /b mi11-venus-v0.48-flashable.7z.part1+mi11-venus-v0.48-flashable.7z.part2 mi11-venus-v0.48-flashable.7z
```

解压后得到 38 个镜像，刷入：

```
fastboot flash super   images/super.img
fastboot flash boot    images/boot.img
fastboot flash vendor_boot images/vendor_boot.img
fastboot flash vbmeta  images/vbmeta.img
fastboot flash vbmeta_system images/vbmeta_system.img
fastboot erase userdata; fastboot erase metadata; fastboot erase misc
fastboot set_active a; fastboot reboot
```

## v0.48 状态

- ✅ 开机到桌面（`sys.boot_completed=1`）
- ✅ SystemUI / Launcher 正常
- ✅ 色彩模式崩溃已修复（结构保持型 dex 补丁）
- ⚠️ 约 10 分钟后自动重启（缺 QC IMS 依赖类）
- ⚠️ 插线不充电（缺 OPPO 充电 HAL）

详见仓库 docs/HANDOFF.md。
'@
& gh release create $Tag --title "v0.48 - boots to full system UI" --notes $notes $p1 $p2 2>&1 | Out-String | Write-Host
Write-Host '== 完成 =='
Write-Host "仓库: https://github.com/$user/$Repo"
Write-Host "Release: https://github.com/$user/$Repo/releases/tag/$Tag"
