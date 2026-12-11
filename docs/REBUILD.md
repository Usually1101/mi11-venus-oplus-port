# 重建 v0.27（能启动到 boot_completed=1 的那一版）

> 2026-12-04 清理时删掉了构建中间产物和成品镜像，这份文档记录从零重建的完整步骤。
> 需要的原始素材有两处本地没有，需重新下载（见「素材」）。

## 素材

| 素材 | 大小 | 来源 | 本地是否存在 |
|---|---|---|---|
| 一加 9 Pro LE2121 OFP（含 `IMAGES/my_product.img`、`IMAGES/my_heytap/…`） | 6.35 GB | `https://gauss-componentotamanual.allawnofs.com/dfs/25/02/24/925436760aad447dbf7ab855cc466e19.zip` | ❌ 已删 |
| stock super（5 分区标准 liblp，用于 repack 参考布局） | 8.5 GB | `D:\Xiaomi11\flash06\super.img`（MiaoMiaoROM OS4.0.31 解出） | ✅ |
| donor 分区镜像 | ~3.4 GB | `mi11-work\donor\oneplus9pro\{system,vendor,odm,system_ext}.img` | ✅ |
| venus 原厂 vendor/odm | 1.4 GB | `mi11-work\donor\venus\{vendor_a,odm_a}.img` | ✅ |
| boot.img / vendor_boot.img（venus 原厂） | 288 MB | `D:\Xiaomi11\flash06\` | ✅ |
| 打好的 framework-res（已改 `config_servicesExtensionPackage`） | 34 MB | `mi11-work\build\framework-res-fixed.apk` | ✅ |
| ModuleMetadata stub（aapt2+apksigner 签名） | 4 KB | `mi11-work\build\ModuleMetadata.apk` | ✅ |

OFP 用 `tools\split_zip.py` + `tools\fetch_ranges.py` 分段下载/读取（见 `incoming\` 的历史用法）。

## 步骤

### 1. 解出 donor 树

```powershell
# donor 镜像是 sparse，extract.erofs 可直接读
mkdir C:\Temp\sys
tools\mk\extract.erofs.exe -i donor\oneplus9pro\system.img -x -o C:\Temp\sys
```

### 2. 合并 my_product 与 my_heytap 应用

```powershell
# my_product：从 OFP 取 IMAGES/my_product.img → simg2img → extract.erofs
# 然后把内容整体拷进 C:\Temp\sys\<image_root>\my_product\
# my_heytap：取 IMAGES/my_heytap/my_heytap.29365331.img，解出后把这些目录
#   非覆盖式拷进 C:\Temp\sys\<image_root>\system\{app,priv-app}\
#     GoogleExtShared  GooglePrintRecommendationService
#     GoogleFeedback  GooglePackageInstaller
#     GoogleServicesFramework  SetupWizard
# 这样 PMS 才能扫到（PMS 只扫 /system/{app,priv-app} 等固定路径）
```

### 3. 应用三个补丁

```powershell
# (a) 安装器：由步骤 2 的 GooglePackageInstaller 提供
# (b) framework-res：直接用现成的
copy build\framework-res-fixed.apk C:\Temp\sys\<root>\system\framework\framework-res.apk
# (c) ModuleMetadata stub
mkdir C:\Temp\sys\<root>\system\app\ModuleMetadata
copy build\ModuleMetadata.apk C:\Temp\sys\<root>\system\app\ModuleMetadata\
```

**每个新增路径都要登记**（含目录本身），否则 `mkfs.erofs` 报
`failed to find ... in canned fs_config`：

```powershell
python tools\add_fs_entries.py C:\Temp\sys\<root> C:\Temp\sys\config system/app/ModuleMetadata
# 目录本身手动补一行： system/<rel>/ModuleMetadata 0 0 0755
# 注意 fs_config / file_contexts 不能带 BOM
```

### 4. 重建 system 镜像

```powershell
tools\mk\mkfs.erofs.exe -zlz4hc -T 0 -U 6db3eab5-cb0b-4a1f-9b1f-82b9f622c6ab `
  --mount-point=/system `
  --fs-config-file=C:\Temp\sys\config\system_fs_config `
  --file-contexts=C:\Temp\sys\config\system_file_contexts `
  build\system.img C:\Temp\sys\<root>
```

### 5. 重打包 super（5 分区：system/system_ext/product/vendor/odm）

```powershell
# parts 目录里放 system_a / system_ext_a / product_a / vendor_a / odm_a
python tools\repack_super.py --ref D:\Xiaomi11\flash06\super.img `
  --parts C:\Temp\parts --out build\super.img
```

### 6. boot / vendor_boot

```powershell
# boot: 注入 adb_keys + 改 prop.default 为 debuggable
python tools\patch_ramdisk.py flash06\boot.img --out build\boot.img `
  --replace prop.default tools\keys\prop.default `
  --add adb_keys %USERPROFILE%\.android\adbkey.pub 100644
# vendor_boot: permissive + force_normal_boot
python tools\patch_bootcmd.py flash06\vendor_boot.img --add "androidboot.force_normal_boot=1" --out build\vendor_boot.img
```

### 7. 刷入

```powershell
fastboot flash boot build\boot.img
fastboot flash vendor_boot build\vendor_boot.img
fastboot flash super build\super.img
fastboot erase userdata; fastboot erase metadata     # 必须，否则 /data 里的 USB 配置会让 adb 消失
fastboot erase misc; fastboot set_active a           # 清 slot-unbootable 标记
fastboot reboot
```

## 验证

```powershell
adb shell getprop sys.boot_completed      # 期望 1
adb shell pidof system_server
adb shell "logcat -d | grep -A4 'FATAL EXCEPTION IN SYSTEM PROCESS'"
```

## 已知剩余问题

启动完成后 SystemUI/Launcher 起不来，system_server 反复崩在：

```
FATAL EXCEPTION IN SYSTEM PROCESS: Color mode handler
IllegalArgumentException: Invalid colorMode: 0
  at OplusFeatureColorMode.updateColorMode1 (oplus-services.jar)
```

原因：venus 缺 `vendor.pixelworks.hardware.display.IIris` HAL → SurfaceFlinger 无色彩模式列表。
两条修法（详见 HANDOFF.md）：补 stub HAL，或用 baksmali/smali 给 `OplusFeatureColorMode` 打补丁。
