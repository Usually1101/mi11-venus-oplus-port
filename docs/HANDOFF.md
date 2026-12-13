# 小米11 (venus) ColorOS 移植 — 交接文档

更新时间：2026-12-04 20:10

## 一句话结论

**移植系统已经能完整启动（`sys.boot_completed=1`）**：内核 → first-stage → 挂载 super →
init → zygote/surfaceflinger → system_server → 包管理器扫描完成（218 个包）→ adb 可连。
现在唯一的大卡点是 **SystemUI/Launcher 起不来**，根因是 OPPO 的色彩模式特性
（`oplus-services.jar` 里的 `OplusFeatureColorMode`）在 venus 上调用
`ColorDisplayService.setColorModeInternal(0)` 抛 `Invalid colorMode: 0`，
把 system_server 拖进重启循环。

## 达成这一版的完整配方（v0.27，可直接复现）

| 项 | 内容 |
|---|---|
| super 布局 | **5 分区标准 liblp**：system / system_ext / product / vendor / odm（参考镜像 `flash06\super.img` = MiaoMiaoROM OS4.0.31 的完整 super） |
| system | donor（一加 9 Pro OOS14）system + `/my_product` + `my_heytap` 的 6 个应用并入 `/system/{app,priv-app}` + `ModuleMetadata` stub |
| vendor / odm | **venus 原厂** |
| boot.img | venus 原厂 + ramdisk 注入 `/adb_keys` + `prop.default` 改 debuggable |
| vendor_boot.img | venus 原厂 + `androidboot.selinux=permissive` + `androidboot.force_normal_boot=1` |
| build.prop | `ro.debuggable=1` / `ro.adb.secure=0` / `persist.sys.usb.config=adb` |

### 三个必修的坑（每一个都会让系统起不来）

1. **`There must be exactly one installer`**
   → 把 `my_heytap/non_overlay/priv-app/GooglePackageInstaller` 并入 `/system/priv-app`
2. **`Required services extension package is missing`**
   → `framework-res.apk` 的 `config_servicesExtensionPackage`（值 `android.ext.services`）用
   [`tools/arsc_patch_inplace.py`](tools/arsc_patch_inplace.py) **原地**改成 `com.android.shell`。
   必须原地改（`resources.arsc` 保持 **stored**、CRC 重算）；重打包 APK 会让 framework 加载失败。
3. **`Call to getInstalledModules before metadata loaded`**
   → 需要 `com.android.modulemetadata` 包。自建（已验证）：aapt2 编译链接最小 APK
   （`<meta-data android:name="android.content.pm.MODULE_METADATA" android:resource="@xml/module_metadata"/>`），
   用 **apksigner** 签名（Android 14 只认 v2/v3，自写 v1 会被拒），放进 `/system/app/ModuleMetadata/`。

### 两个环境事实（很重要）

- **`/data` 里持久化的 USB 配置会被崩溃写坏** → adb 完全消失。每次失败重启后要
  `fastboot erase userdata` + `erase metadata`，否则会误判成新问题。
- **`slot-unbootable:a: yes`**：连续启动失败后 bootloader 会把槽位标不可引导，之后每次都掉 fastboot。
  用 `fastboot erase misc` + `fastboot set_active a` 复位（`getvar all` 里确认 `slot-retry-count` 回到 7）。

## 下一步（唯一剩下的关卡）

1. **首选**：让 `ColorDisplayService` 拿到非空色彩模式列表 —— 需要补
   `vendor.pixelworks.hardware.display.IIris` HAL（OPPO 显示协处理器接口，venus 没有）。
   写个 stub HAL 返回默认模式，或让 SurfaceFlinger 上报至少一种标准色彩模式。
2. **次选**：给 `oplus-services.jar` 的 `OplusFeatureColorMode.updateColorMode1` 打补丁
   （方法开头 `return-void`），需要 baksmali/smali（本地下载被 403 拦，需换源）。

### 2026-12-04 追加验证：为什么资源补丁走不通

用 `tools/arsc_strings.py` 解析 donor 的 `framework-res.apk` 得到：

```
config_availableColorModes            type=array  config#28   -- 数组项数 = 0（空数组！）
config_defaultDisplayDefaultColorMode type=integer            = 0
```

结论：

- OOS 的 `config_availableColorModes` **是空数组**，其设计依赖 SurfaceFlinger/HWC
  上报可用色彩模式；venus 的显示链路报不出来 → `ColorDisplayService.isColorModeAvailable(0)`
  必然 false → `setColorModeInternal(0)` 必然抛 `Invalid colorMode: 0`。
  这不是"数组值不对"，改数值没用。
- 想给空数组加一项必须**插入字节并重排整个 arsc 的偏移**，原地补丁不可行
  （`tools/arsc_patch_array.py` 对空数组会写坏下一个条目，已作废、产物已删）。
- 所以只剩两条真正可行的路：**补显示 HAL（让 SF 有模式）**
  或 **dex 补丁干掉 OPPO 这个特性**。
3. 直接从 system 去掉 SetupWizard（它的崩溃栈需要 `MANAGE_USERS`）。

## 诊断能力（本次会话建立，非常有用）


## 第 16~20 轮的关键进展（全书最重要的部分）

### 决定性的配置：venus 原厂 vendor + donor system

| 配置 | 结果 |
|---|---|
| donor vendor（一加 9 Pro）+ donor system（v0.7~v0.9） | 卡第一屏，从未真正启动 |
| **venus 原厂 vendor/odm + donor system/system_ext/product** | **进第二屏（开机动画），服务全部起来** |

### 必须加 `androidboot.force_normal_boot=1`

bootloader 在系统连续失败后会**改用 recovery 模式启动**，此时
`init: First stage mount skipped (recovery mode)`，super 完全不挂载 —— 之前所有"卡 logo"
其实是这个原因，不是移植包的问题。用 `tools\patch_bootcmd.py` 往 vendor_boot cmdline 追加。

### 拿到系统侧 adb 的方法（关键）

在 **`boot.img` 的 ramdisk** 里：注入 `/adb_keys`（`~/.android/adbkey.pub`），并把 `prop.default`
改成 `ro.secure=0`、`ro.adb.secure=0`、`ro.debuggable=1`、`ro.build.type=userdebug`。
工具：[`tools\aboot_ramdisk.py`](tools\aboot_ramdisk.py)、[`tools\patch_ramdisk.py`](tools\patch_ramdisk.py)。

**不要往 `system/etc/init/` 塞 rc 做 early 钩子**（first-stage 不解析）；
往 `/init.rc` 塞 `exec_background` 会把 init 卡死。

### system_server 崩溃链（逐层修复）

| 版本 | 崩溃原因 | 处理 |
|---|---|---|
| v0.15 | `There must be exactly one installer; found []` | OPPO 把安装器放在 `my_heytap`；把 `GooglePackageInstaller.apk` 放进 `/system/priv-app/GooglePackageInstaller` |
| v0.16 | 安装器错误消失，出现 `Required services extension package is missing, check config_servicesExtensionPackage` | **未解决** |
| v0.17 | 同上（但 `com.google.android.packageinstaller is system app` 已生效） | 待继续 |

### 合并 my_* 应用的正确姿势（踩过的坑）

1. **PMS 只扫固定路径**（`/system/app`、`/system/priv-app`、`/product/app`…），
   放成 `/my_heytap/...` **不会**被扫到
2. 正确做法：把 `my_heytap/non_overlay/{app,priv-app}/*` 的**内容**并进 `/system/{app,priv-app}`
3. `mkfs.erofs` 要求**每个路径（含目录本身）**都在 fs_config 里，否则
   `failed to find ... in canned fs_config`；`add_fs_entries.py` 只登记子项，目录要手动加
4. 写 fs_config / file_contexts **不能带 BOM**，否则 mkfs 报 `Ill-formed line:`

### 下一步（很明确）

1. 解出 `framework-res.apk` 里 `config_servicesExtensionPackage` 的值
   （apktool / androguard 解析 `build\framework-res.apk` 的 resources.arsc，已从机器上拉下来）
2. 去 `my_bigball`（1.4 GB，OPPO 大件应用）或 `my_stock` 找该包，并入 `/system/priv-app`
3. 循环"重建 system → repack super → 刷机 → `adb logcat | grep FATAL`"，一轮约 40 分钟

## 诊断能力（第 13~15 轮新增，重要）

### 怎么拿到 authorized adb

venus 的 **recovery 环境在 `boot.img` 的 ramdisk 里**（不是 vendor_boot）：
`system/bin/adbd`、`init`、`init.recovery.qcom.rc`、`libadbd_auth.so` 都在那（894 个 cpio 条目）。

把主机公钥 `~/.android/adbkey.pub` 注入 ramdisk 根目录的 `adb_keys`，adbd 会直接信任：
`adb devices` 显示 `recovery`（已授权），`adb shell` 可读 dmesg。

### 三个新工具

| 工具 | 作用 |
|---|---|
| `aboot_ramdisk.py` | 手写解析 bootimg/vendor_boot v3 头部（boot: header 1580、kernel@4096、ramdisk 紧随；vendor_boot: header 2112、ramdisk@2112、dtb@align）。`info`/`list`/`inject`，重建时只改 ramdisk_size、**dtb 原样保留**（magiskboot 会丢 dtb，不能用） |
| `patch_ramdisk.py` | `--replace <cpio路径> <本地文件>` / `--add`，用于改 ramdisk 里的 init.rc、塞脚本 |
| `patch_bootcmd.py` | 原地改 cmdline（permissive、force_normal_boot） |

### 已确认的启动链路事实

1. 正常启动失败几次后，bootloader 会**改用 recovery 模式**启动，此时 first-stage
   直接 `First stage mount skipped (recovery mode)`，super 完全不挂载 —— 这不是移植包的错
2. 需要让 bootloader 走正常启动：清 slot 失败计数，或在 vendor_boot cmdline 加
   `androidboot.force_normal_boot=1`
3. ramdisk 里 `/system/etc/init/` 下的 rc **在 first-stage 不会被解析**（那是第二阶段），
   要挂钩子必须改 `system/etc/init/hw/init.rc`（first-stage 用的那份，6986 字节）
4. 内核有 ramoops 预留（addr=b0000000 size=4MB）但 `record_size=0` → pstore 不可用，
   `/proc/last_kmsg` 也没有，所以只能自己写盘

## 已经做成的事（可复用资产）

### 1. 自研工具（`tools/`）

| 工具 | 作用 | 验证情况 |
|---|---|---|
| `lpunpack.py` | 解/查 venus 的非标准 super（几何块在 8192、字段 +40、描述符 +80、10.2 头、extent 绝对偏移）；支持稀疏镜像原地读 | 解出的 odm_a 能被 extract.erofs 展开成真实 erofs |
| `repack_super.py` | 按原厂 layout 用 lpmake 重建 super，自动算组大小、回读校验 | 64MiB 测试 super 全量 SHA256 一致；v0.2/v0.7/v0.8/v0.9 均通过 |
| `verify_super.py` | 分区头尾抽样比对 | 每版都用 |
| `patch_cos_for_venus.py` | 给 ColorOS 的 compatibility_matrix 打 optional、改机型属性 | COS16 上跑通（265 个 HAL 标 optional） |
| `add_fs_entries.py` | 合并子树后补 fs_config / file_contexts | v0.8/v0.9 必需，否则 mkfs.erofs 拒绝打包 |
| `patch_bootcmd.py` | 原地改 boot/vendor_boot 的 cmdline（固定字段） | permissive 注入已验证 |
| `payload_dump.py` | OTA payload 提取，不依赖 protobuf | 合成 payload 自测通过 |
| `fetch_ranges.py` | 多线程分段下载 + 断点续传 | 单连接 1.5MB/s → 20MB/s |
| `split_zip.py` | 把 `.partN` 当单个可 seek 文件喂给 zipfile | 省掉 6.35GB 合并写盘 |
| `vintf_check.py` | system 要求 vs vendor 提供 的 HAL 差异 | COS16 × venus：缺 215 个 HAL 名称 |

### 2. 流水线脚本（`scripts/`）

`make_bundle.ps1`（出包，硬链接不占空间 + 生成一键线刷.bat）、`flash_fastboot.ps1`（刷机，
顺序对齐已验证的官方 bat）、`verify_bundle.ps1`、`unpack_stock.ps1`、`build_rom.ps1`、
`port_from_ota.ps1`、`donor_from_ota.ps1`、`extract_zip_entry.ps1`。

### 3. 出过的包（`out/`）

| 包 | 内容 | 状态 |
|---|---|---|
| v0.1 | stock OS2.0.6.0 原样 | 可正常开机（恢复用） |
| v0.7 | 一加 9 Pro OOS14 的 system/vendor/odm/system_ext + my_product 顶替 product | 能刷、卡 logo |
| v0.8 | v0.7 + `/my_product` 合并进 system + 默认开 adb | 能刷、卡 logo |
| v0.9 | v0.8 + system 里放 `/adb_keys` | 能刷、卡 logo，adb 仍 unauthorized |

### 4. 底包（`incoming/`、`donor/`）

- `incoming/LE2121_ota.zip.part0..7`：**一加 9 Pro (LE2121) 官方 OFP 工厂包**，6.35GB，
  SM8350 / Android 14 / SDK 34，`IMAGES/` 里是各分区镜像（`tools/split_zip.py` 可直接读）
- `donor/oneplus9pro/`：system / vendor / odm / product / system_ext 的 sparse 原镜像
- `donor/venus/`：venus 原厂 vendor_a / odm_a / mi_ext_a

## 卡在哪

### 现象

刷入 v0.7/v0.8/v0.9 后：**卡在开机第一屏（小米 logo）** → 一段时间后自动回落 recovery。
adb 在开机约 8~10 分钟后出现，但始终 `unauthorized`（v0.9 已在 system 里放 `/adb_keys`）。

### 判断

| 阶段 | 结论 |
|---|---|
| bootloader / vbmeta | ✅ 过（否则黑屏或进 fastboot） |
| 内核 + first-stage init（vendor_boot ramdisk） | ✅ 过（有 logo、adbd 能起） |
| 挂载 super / switch_root | ✅ 大概率过 |
| **system 的 init.rc 早期** | ❌ 挂 |
| 重启次数保护 | 触发 → 回落 recovery |

adbd 是 **recovery（boot ramdisk）里的**，不是 system 里的 —— 所以 system 中放的 `/adb_keys` 无效。

### 为什么现在定位不了

- Android 用户版 adb 默认关；我们改了 system 的 build.prop 但 system 没跑起来
- recovery 的 adb 需要授权，屏幕上没有对话框
- 想改 vendor_boot ramdisk 塞 `/adb_keys`，但 magiskboot 重打包 vendor_boot 会丢 dtb
  （RAMDISK_SZ 1810643→563864、DTB_SZ 4223378→0），不能刷
- 没有 UART，pstore 也读不到

## 下一步该做什么（按性价比排序）

### A. 先拿到日志（最关键）

1. **正确重建 vendor_boot**：解析 v3 头（razor 结构），单独 gzip 解 vendor ramdisk → cpio 加
   `/adb_keys`(0644 root:root) → 重新 gzip → 按原 offset 拼回，只改 `vendor_ramdisk_size`，
   dtb 原样保留；然后刷入 + 进 recovery → `adb devices` 应直接 device →
   `adb shell cat /sys/fs/pstore/console-ramoops` 拿上一次内核日志
2. 或者用 **`unpack_bootimg` / `mkbootimg`（AOSP 版）** 处理 vendor_boot，比 magiskboot 可靠

### B. 二分定位（不需要日志也能缩小范围）

| 实验 | 目的 |
|---|---|
| stock system + **donor vendor/odm** | vendor 换过来能不能起 → 判断 vendor 侧是否有问题 |
| **donor system** + stock vendor/odm | system 换过来能不能起 → 判断 system 侧依赖 |

两版都是 `repack_super.py` 换一个分区的事，出包 30 分钟。

### C. 如果拿到日志后的常见修法

- `init: cannot execve /system/bin/init` → system 镜像布局/挂载点不对
- `Failed to mount /metadata` / `/data` → fstab 或加密问题（双清过，可能性低）
- `wait_for_prop` 超时 / `HAL xxx not found` → 缺 HAL，回到 VINTF 分析
- `zygote: ... can't load library` → VNDK 不匹配（A14 vendor vs A16 system 那套）

## 关于 ColorOS 15 本身

- **SM8350 没有官方 ColorOS 15**：一加 9/9 Pro 止步 OOS14，Find X3 Pro 止步 COS14，
  realme GT 不在 realme UI 6.0（A15）名单
- 要真 COS15，只有两条路：
  1. **A15 系统 + venus A14 vendor**（社区 Fiime 的做法）：需写 AIDL HAL shim，工作量以周计
  2. **同 SoC 换全套**：拿不到 A15 的 SM8350 donor，走不通
- 所以先做 A14 同代底座（本文档的内容）是唯一现实路径

## 常用命令备忘

```powershell
# 刷包（手机进 fastboot）
cd D:\Xiaomi11\mi11-work\scripts
.\flash_fastboot.ps1 -ImagesDir <包>\images -Yes -IncludeVbmeta

# 解 stock super
.\unpack_stock.ps1 -Super D:\Xiaomi11\flash06\super.img -Parts D:\...\build\parts

# 重打包 + 出包
python tools\repack_super.py --ref D:\Xiaomi11\flash06\super.img --parts <parts> --out build\super_x.img
.\make_bundle.ps1 -Version vX -SuperPath build\super_x.img -ExtraImages overlay\v04

# 读分片 zip
python tools\split_zip.py list incoming\LE2121_ota.zip

# EDL 兜底
cd D:\Xiaomi11\edlwork; powershell -ExecutionPolicy Bypass -File .\qfil_06.ps1
```

## 环境坑位备忘

- **D 盘持续大文件写入会掉到 0.4~3 MB/s**（SMR 特征），C 盘（SSD）100+ MB/s。
  所有解包、转换、重建都走 C 盘，只把最终产物写 D 盘
- PowerShell 5.1 读 UTF-8 脚本会乱码 → 脚本必须带 BOM；Python 写配置文件不要 BOM
- fastboot 把信息写 stderr，PowerShell `$ErrorActionPreference='Stop'` 会把成功当失败
- `[System.IO.File]::ReadAllBytes` 有 2GB 限制，大文件要 FileStream 读前 4 字节

### 2026-12-04 离线成果：dex 补丁已做好（待验证）

拿不到 baksmali/smali（Maven/GitHub 全 403），于是自己写了最小 DEX 补丁器
[`tools/dex_patch_return.py`](tools/dex_patch_return.py)：直接把方法的 code_item
`insns_size` 改成 1、指令改成 `0x000e`（return-void），并重算 DEX 的 SHA-1 与 adler32。

已对 donor 的 `oplus-services.jar` 应用，把三个入口全部改成空实现：

```
updateColorMode    insns 82  → 1 (0x000e)
updateColorMode1   insns 251 → 1 (0x000e)
updateColorMode2   insns 284 → 1 (0x000e)
```

产物：`build/oplus-services-patched.jar`（6.9 MB，classes.dex 已替换，
`testzip` 通过，DEX 校验和自检通过）。

**要验证它，需要重建 system 镜像**，而 system 树在 2026-12-04 的清理中被删掉了。
最小恢复路径（不必重下 6.35 GB 整包）：

1. 用 `tools/fetch_ranges.py` 只取 OFP 尾部的 EOCD + 中央目录，再按需抓
   `IMAGES/my_product.img`（≈496 MB）与 `IMAGES/my_heytap/…`（≈941 MB）的字节区间
2. 用 `tools/split_zip.py` 把分片当单个可 seek 文件读 → 解出这两个分区
3. 按 [`REBUILD.md`](REBUILD.md) 重建 system（额外把打好的 jar 覆盖到
   `<root>/system/framework/oplus-services.jar`）
4. repack super → 刷入 → `adb logcat` 验证 Color mode 崩溃是否消失

### 2026-12-04 深夜：v0.28 已构建完成（不依赖 OFP，待刷机验证）

OFP 主机实测只有 13 KB/s，重下不现实。于是改用**本地现有素材**重建，并补掉两个缺失：

| 缺失 | 解决办法 |
|---|---|
| `my_heytap` 里的 `GooglePackageInstaller` | 用 aapt2 现造一个包名 `com.google.android.packageinstaller` 的 stub（apksigner 签名） |
| `my_product`（496 MB） | 本轮**先不合并**，product 分区用 donor 的 5 MB 原生镜像；观察是否真的必需 |

v0.28 组成（5 分区标准布局，参考 `flash06\super.img`）：

```
system      766.5 MiB  donor system + 4 个补丁
system_ext 1097.4 MiB  donor 原样
product       5.0 MiB  donor 原样（未合并 my_product）
vendor     1374.1 MiB  venus 原厂
odm          17.0 MiB  venus 原厂
```

打进 system 的四个补丁：

1. `framework-res.apk` → `framework-res-fixed.apk`（`config_servicesExtensionPackage` 改成 `com.android.shell`）
2. `oplus-services.jar` → `oplus-services-patched.jar`（`updateColorMode/1/2` 三个方法全部 `return-void`，tries_size 清零）
3. `system/app/ModuleMetadata/ModuleMetadata.apk`（自己造的元数据包，apksigner 签名）
4. `system/priv-app/GooglePackageInstaller/GooglePackageInstaller.apk`（安装器 stub）

产物：`out\mi11-venus-v0.28\images`（38 个镜像，super 3.15 GB），
boot=debuggable（`build\boot_adb\boot_dbg.img`）、vendor_boot=permissive+force_normal_boot、
vbmeta 用 `overlay\v04` 的关闭 verity 版本。

刷机步骤：`scripts\flash_fastboot.ps1 -ImagesDir out\mi11-venus-v0.28\images -Yes -IncludeVbmeta`，
刷完务必 `fastboot erase userdata; fastboot erase metadata`。

验证要点（刷完 `adb logcat`）：

- `grep 'Color mode'` 应为空（dex 补丁生效）
- `grep 'There must be exactly one installer'` 应为空（stub 生效）
- `grep 'getInstalledModules before metadata loaded'` 应为空
- 关注 `init.svc.bootanim` 是否退出、`pidof com.android.systemui` 是否出现

#### v0.28 刷机前自检（已完成，全部通过）

| 检查项 | 结果 |
|---|---|
| `framework-res.apk` 里的 `config_servicesExtensionPackage` | `com.android.shell` ✓ |
| `oplus-services.jar` 三个 `updateColorMode*` | `tries=0, insns=1, op=0x000e` ✓ |
| ModuleMetadata stub 包名 | `com.android.modulemetadata` ✓ |
| 安装器 stub 包名 | `com.google.android.packageinstaller` ✓ |
| super 回读校验 | 5 分区 0 失败 ✓ |

另外两个风险评估结论：

- **安装器包名**：`services.jar` 里同时存在 `com.android.packageinstaller` 和
  `com.google.android.packageinstaller` 两个常量（OPPO 把列表写死在代码里，framework-res 没有该 array）。
  检查要求"恰好一个"，所以我们只放一个 stub（google 版）是对的；**不要两个都放**，否则会变成 found[2] 继续抛错。
- **缺 my_product**：整棵 system 树里只有 `init.environ.rc` 引用 `/my_product`（环境变量用途），
  不构成启动阻塞，所以 v0.28 用 donor 原生 5 MB product 是可行的。

#### v0.28 第一次刷机的教训：system 里必须再补 adb 三条属性

刷 v0.28 后 adb 显示 `unauthorized`（系统起来了、adbd 也在跑，就是不认主机）。
原因是这版用 **donor 原版 system/build.prop**，其中：

```
ro.build.type=user
ro.adb.secure=1
ro.debuggable=0
```

即使 boot ramdisk 里的 `prop.default` 已改成 `ro.adb.secure=0`，也不足以覆盖
（属性加载顺序/来源导致 system 的值生效）。

**正确做法：system 的 build.prop 里也要显式写入**：

```
ro.debuggable=1
ro.adb.secure=0
persist.sys.usb.config=adb
```

已重新构建并回读验证（三条都在镜像里）。

⚠️ 另注：一旦 adb 变成 `unauthorized`，连 `adb reboot bootloader` 都会被拒绝，
只能让用户手动进 fastboot，迭代成本会变高 —— 所以每次重建都要检查这三条。

#### v0.28 上机结果：无限重启（2026-12-05 00:00）

刷入成功（super 5 块全 OKAY），但系统**无限重启**，adb 始终不出现。对比 v0.27
（同配置但 **有 my_product 内容**）能到 `boot_completed=1`，最大嫌疑是：

> v0.28 的 product 分区只有 donor 原生的 **5 MB**，而 OOS 的 product 实际是
> `my_product` 的 497 MB 内容；framework 资源缺失导致 system_server 反复崩溃 →
> 触发重启保护。

次要嫌疑：为了修色彩模式把 `updateColorMode`（入口方法）也改成了 no-op，
可能让 ColorModeHandler 的状态机异常。

**结论：重建必须拿回 `IMAGES/my_product.img`（496 MB）**，它对 OOS 侧是必需的。

网络状况：该 OSS 主机单连接 195–643 KB/s 且会间歇挂死；8 并发会被直接挂住。
本机尝试了三种方式（urllib 分段、fetch_ranges、8×curl、单连接 zip 条目抓取）都未能稳定完成。
所以这一步需要外部帮助（换网络/VPN，或用下载工具把 OFP 拉到本地）。

手机已恢复：`flash06\super.img`（8.5 GB 官方 super）+ stock boot 链，已清 `slot-unbootable`。

#### 恢复手机到原厂（2026-12-05 00:35，已验证可用）

`D:\Xiaomi11\stock_v13\venus_images_V13.0.6.1.15.DEV_20220308.0000.00_12.0_cn\`
（从 `venus_images_V13...tgz` 解出，是这台机器的**原厂 HyperOS 13 / Android 12** fastboot 包）

抖音恢复命令（手机进 fastboot，把 platform-tools 加进 PATH）：

```powershell
cd D:\Xiaomi11\stock_v13\venus_images_V13.0.6.1.15.DEV_20220308.0000.00_12.0_cn
$env:Path = "D:\Xiaomi11\mi11-work\tools\platform-tools;$env:Path"
cmd /c flash_all_except_storage.bat
```

它会刷全部分区（含 bootloader、super、双槽 boot）、切 A 槽并重启，约 6-8 分钟。
验证：`Get-CimInstance Win32_PnPEntity | ? Name -match 'MTP'` 出现 **MTP USB 设备** 即表示
系统已启动（MIUI 默认关 adb，所以 adb 不出现是正常的）。

⚠️ 注意：MiaoMiaoROM（OS4.0.31）的 super 配原厂 bootloader 起不来（重启循环），
恢复请用上面的**原厂包**。

### 2026-12-05 深夜：v0.29–v0.32 的排查结论

**① mi_ext 不是阻塞项（重要）**

venus 的 first-stage fstab（在 vendor_boot 的 vendor ramdisk 里，
`first_stage_ramdisk/fstab.default`）确实列了 `mi_ext`，但实测**缺它也能启动** ——
刷回原版 vendor_boot 后系统能起来、adbd 也在跑。
不要为了 mi_ext 去改 super 布局。

⚠️ 但**不要用我们自建的方式重建 vendor_boot**：vendor ramdisk 前 1984 字节是填充/表，
我的重建版本（去 mi_ext）刷进去直接启动失败回落 fastboot。改动 vendor_boot 风险很高。

**② vendor_boot 的 ramdisk 读取方法（有用）**

`vendor_boot.img` 的 vendor ramdisk 从 `header_size` 开始，**前 1984 字节是零填充**，
其后才是 gzip(cpio)，再往后 page 对齐处是 dtb。解析方法：

```python
info = aboot_ramdisk.parse(path)
seg  = buf[info['ramdisk_off']: info['ramdisk_off']+info['ramdisk_size']]
raw  = zlib.decompressobj(16+zlib.MAX_WBITS).decompress(seg[1984:])
```

**③ build.prop 的 CRLF 是隐形杀手**

用 PowerShell `WriteAllLines` 追加属性会把整个文件变成 **CRLF**。
Android 的 property 解析器不剥 `\r`，导致 `ro.adb.secure=0`、`ro.debuggable=1`、
`persist.sys.usb.config=adb` **全部不生效** → adbd 一直要求授权（unauthorized）。

已修正为 LF（CR 0 / LF 283），但**修正后 adbd 仍然 unauthorized**，说明还有别的原因
（怀疑与 /data 的 FBE 状态有关：我们手动 `make_f2fs` 格式化的 /data 可能每次开机被重新格式化，
导致写入的 `/data/misc/adb/adb_keys` 丢失）。

**④ 现在的可靠恢复路径**

`D:\Xiaomi11\stock_v13\venus_images_V13.../flash_all_except_storage.bat`
（手机进 fastboot，把 platform-tools 加进 PATH）—— 已多次验证可恢复到可用系统。

### ⚠️ 2026-12-06 05:20 设备混淆事故（已加守卫）

排查过程中 USB 上换成了**另一台设备**（Phh-Treble GSI，serial `70S1W03067C8W`，
`VID_18D1`），而我在不知道的情况下继续跑了 recovery/诊断脚本。

- 那台设备本身**没有被写坏**（当前仍正常启动、adb 可连；23:21 那次 `flash vendor_boot`
  实际返回 Command failed，没有写入）
- 但我们的小米11（serial **`29d65004`**，`VID_2717`）被拔掉了

**因此所有刷机脚本已加设备序列号守卫**，不匹配就直接退出：

- `scripts/flash_fastboot.ps1`（核心刷机）
- `scripts/fix_adbkey.ps1` / `diag2.ps1` / `get_crashlog.ps1` / `diag_v029.ps1`

规则：**刷机前必须确认 `fastboot devices` 出来的序列号是 `29d65004`**。
排查时用 `adb devices -l` 看 `product:` 是否为 venus，不一致就停手。

### 2026-12-06 06:20 突破：`oops` 分区里有内核崩溃日志

小米11（venus）有一个 16 MB 的 **`oops`** 分区，保存每次 panic 的 `LAST KMSG`
和 `LAST LOGCAT`。读法（recovery，root adb）：

```sh
dd if=/dev/block/by-name/oops of=/tmp/oops.bin bs=1M
# 拉回来后按 `## Index:` 分记录，每条含 REASON / LOG TYPE
```

实测拿到的记录（Index 1858–1864）：

| Index | REASON | 说明 |
|---|---|---|
| 1858 | Kernel Panic | 重建 vendor_boot 的实验 |
| 1859 | Kernel Panic | 同上 |
| 1860–1864 | Long Press / Restart | 用户手动强制重启 |

panic 内容非常明确：

```
No filesystem could mount root, tried: ext3 ext2 ext4 vfat msdos fuseblk f2fs erofs
Kernel panic - not syncing: VFS: Unable to mount root fs on unknown-block(0,0)
handle_initrd -> initrd_load -> prepare_namespace
```

→ 说明重建的 vendor_boot 让内核拿不到 initramfs。**别再自己重建 vendor_boot**。

另注：设备**没有 `cache` 分区**（`/dev/block/by-name/cache` 不存在），所以日志钩子
不能写 `cache`；可用的是 **`cust`**（ext4，recovery 可挂载读写 ✓）。

**当前阻塞的推断**：v0.30–v0.34 都表现为 adbd 起了但 `on boot` 没跑（自定义 init 服务
从未执行、没有写日志），这符合「init 卡在 `on post-fs-data`（等 vold 初始化 /data）」。
下一步应该验证 vold/data 这条链路，而不是继续调 adb 属性。

### 2026-12-06 06:50 本轮收尾状态

**已保留的产物**

- 最新移植包：`out\mi11-venus-v0.35\images`（38 个镜像，super 4.12 GB）
  - system = donor OOS + my_product + 真实安装器 + framework 补丁(servicesExtension→shell)
    + ModuleMetadata stub + build.prop(LF, userdebug/adb.secure=0) + cust 日志钩子（`on init`）
- 原厂恢复包：`D:\Xiaomi11\stock_v13\...\flash_all_except_storage.bat`（已验证可恢复）

**当前设备状态**：v0.34 已刷入，卡在开机动画，**未连接电脑**（用户已停手休息）。

**下轮继续的两条线**

1. `out\mi11-venus-v0.35` 用来看 `on init` 阶段的 cust 日志能不能抓到（脚本
   `scripts\custcycle.ps1` 自动跑完整链条：刷 → 等 → 自动回 bootloader → 切 recovery → 读 cust）。
2. 如果日志显示 init 卡在 `post-fs-data`，重点查 **vold / FBE /data 初始化**：
   - 对照原厂 V13 的 `/vendor/etc/fstab.qcom` 与 donor system 的 vold 配置
   - 检查 `/metadata` 是否需要 vold 生成的 key 目录

**注意**：`oops` 分区是以后查 panic 的固定入口（用法见上一节）。

## 2026-12-11 v0.37–v0.42：重大突破（系统跑起来了，adb 可用）

### 一、卡点的真正链条（全部有日志证据）

1. **缺 mi_ext → vendor 的 overlayfs 全部挂载失败**
   `overlayfs: failed to resolve '/mnt/vendor/mi_ext/product/overlay/' : -2`
   （被 fs_mgr "Ignoring failure" 忽略，不致命，但 OPPO 叠加层全丢）
2. **`mimd-service` 无限崩溃** → `sys.init.updatable_crashing=1` →
   init 卡在 `on boot` 之前 → **zygote 永不启动**
   日志证据：`init: process with updatable components 'mimd-service' exited 4 times before boot completed`
   **修复：从 vendor 删掉 `etc/init/vendor.xiaomi.hardware.mimd@1.0-service.rc` 并重建 vendor 镜像**
3. 删掉 mimd 后 zygote + system_server 起来，但 system_server 崩溃：
   `Required services extension package is missing, check config_servicesExtensionPackage`
   **修复：framework-res 补丁（v0.30 基线时被误删）+ 造 `android.ext.services` stub APK**
4. 修完 PMS 后：`ActivityManager: System now ready`（AMS 就绪）
5. 但**所有应用进程启动即 SIGABRT**：
   `ActivityManager: Process ... failed to attach` → `Killing ... start timeout`

### 二、可用的调试通道（非常重要）

- **adb 已授权可用**（`adb devices` → `device`），并且 **`adb root` 可用**（ro.debuggable=1）
- 授权不是靠 build.prop（`ro.adb.secure` 实测仍是 1），而是靠 system 内钩子把
  `/system/etc/adb_pubkey` 写进 `/data/misc/adb/adb_keys`：
  见 `system/bin/cachelog.sh`（挂在 `on init`，等服务后用 `ctl.start adbd`）
- **日志落盘到 cust**：`/dev/cust/boot_<uptime>.kmsg` + `.logcat` + `.adbkey`
  （挂载点必须在 `/dev/` 下，挂 `/mnt` 会被 vold "Tearing down stale mount" 拆掉）
- **EDL 可直接读写分区**（不需要 fastboot/recovery）：
  - 进 EDL：`fastboot oem edl` 或 音量+/- 插线
  - 读 cust：`fh_loader --sendxml=read_cust.xml`（cust = LUN0, start=253952, 1 GiB）
  - 写 super：`fh_loader --sendxml=rawprogram_edl.xml`（super = LUN0, start=516096）
  - reset：`fh_loader --sendxml=D:\Xiaomi11\edlwork\power_reset.xml`

### 三、当前未解决的问题

**应用进程 abort（SIGABRT）**，且 `crash_dump64: failed to attach to thread: Operation not permitted`
导致拿不到 tombstone。已知：
- `cmd package compile -m verify -f com.android.settings` → **Success**（dex2oat/installd 正常）
- 手动 `app_process64 -version` 报 `Error changing dalvik-cache ownership: Operation not permitted`
  （但那是 `am` 这类设备端命令行工具，不是应用进程）
- 清空 `/data/dalvik-cache` 后问题依旧
- SELinux 已 permissive（`/sys/fs/selinux/enforce` = 0）

**下一轮建议**：想办法拿到应用进程的 abort message（例如临时把 `debuggerd` 的
`crash_dump` 路径换成 shell 脚本、或用 `logcat -b crash` + `art` 的 `-verbose`），
重点怀疑 app 进程的 mount namespace / apex 可见性（因为 mi_ext overlay 缺失）。

### 四、⚠️ 电池告警

`dumpsys battery` 显示 **电量 2%、电流 -141mA、充电器电压 0** ——
本移植包的 OPPO 充电 HAL（`vendor.oplus.hardware.charger.ICharger`）不存在，
**插着线也不充电**。继续试验前务必先刷回原厂或关机充电，否则可能刷机中途断电变砖。

## 2026-12-11 21:40 v0.44：给 super 加上 mi_ext 分区（待验证）

**思路纠正**：之前以为"加 mi_ext 必须有一个 6 分区的 ref 布局"——错。
我们的 super 本来就是 `lpmake` 产出（v0.27 能启动、v0.42 能跑到 system_server），
所以**只要给 lpmake 多传一个 `--partition` 参数**即可：

```
--partition=mi_ext_a:readonly:8388608:qti_dynamic_partitions_a
--image=mi_ext_a=C:\Temp\mi_ext_min.img
```

`donor\venus\mi_ext_a.img` 是 **0 字节空文件**（没有真实内容），所以做了一个
**只含目录骨架的最小 erofs**（31 个目录，10 KB）：

```
product/{overlay,app,priv-app,lib,lib64,framework,media,opcust,data-app,bin,etc/{sysconfig,permissions,precust_theme,preferred-apps,security},usr}
system/{app,priv-app,framework,etc/{sysconfig,permissions}}
system_ext/etc/permissions
```

理由：overlayfs 的 lowerdir 只要求**路径存在**，空目录即可让
`overlayfs: failed to resolve '/mnt/vendor/mi_ext/...'` 消失。

**产物**：`build\super_v0.44.img`（4.10 GB，6 个分区，已用 lpunpack 验证）

```
vendor_a 1336.4 | system_a 1266.9 | system_ext_a 1097.4
product_a 497.9 | odm_a 17.0 | mi_ext_a 8.0  ← 新增
```

**验证脚本**：`scripts\run_v044.ps1`
（等 fastboot → 刷 super → 等 adb → 打印 `mount | grep mi_ext`、
`boot_completed`、`systemui`、`settings` 启停结果、以及最近 `failed to attach`/`Abort message`）

### ⚠️ 必须先充电

`/sys/class/power_supply/battery/capacity` = **5%**，电流 -133mA，充电器电压 0
（OPPO 充电 HAL 在我们移植包里不存在 → 插线不充电）。
关机状态由 bootloader 负责充电，是安全的。**刷机前务必先关机充电 1 小时以上。**

### v0.44 离线校验（全部通过）

1. **分区表**：`lpunpack list` 确认 6 个分区，含 `mi_ext_a` (8.0 MiB)
2. **内容校验**：`verify_super.py` 对 5 个原有分区逐字节比对 5/5 通过
3. **mi_ext 可解出**：`lpunpack unpack super_v0.44.img out mi_ext_a` → 8192 字节 erofs
4. **骨架完整性**：把 fstab 里所有 `/mnt/vendor/mi_ext/...` 路径抽出来比对
   → **21 个必需路径全部存在，无缺失**
   （product/{overlay,app,priv-app,lib,lib64,framework,media,opcust,data-app,bin,usr,
   etc/{sysconfig,permissions,precust_theme,preferred-apps,security}},
   system/{app,priv-app,etc/sysconfig,etc/permissions}, system_ext/etc/permissions）
5. **erofs 可挂载**：从 super 解出的 mi_ext 再 `extract.erofs` → 32 个目录，抽查路径都在

结论：v0.44 **只差上机验证**。刷入前确认电量 > 30%。

## 2026-12-11 23:00 v0.44 上机结果 + 应用 abort 的真正原因

### mi_ext 分区生效

```
/dev/block/dm-5 on /mnt/vendor/mi_ext type erofs (ro,...)
overlay on /product/overlay type overlay (...,lowerdir=/mnt/vendor/mi_ext/product/overlay/:/product/overlay)
overlay on /product/app ... (共 11 个 overlay 全部挂载成功)
```

之前是 `overlayfs: failed to resolve '...mi_ext...' : -2` 全部失败，现在**全部成功** ✓

### 🎯 应用进程 abort 的真正原因（已定位）

用 `setprop wrap.com.android.settings logwrapper` 让 zygote 通过 wrapper 启动应用，
终于拿到了 abort 前的 fatal 日志：

```
F app_process64: jni_internal.cc:825] JNI FatalError called: (com.android.settings)
frameworks/base/core/jni/com_android_internal_os_Zygote.cpp:579:
setgroups failed: Invalid argument, gids.size=15
```

**zygote 给应用进程设置 15 个附加组时 `setgroups()` 返回 EINVAL**，
于是 `RuntimeAbort` → 所有应用进程启动即死 → 没有 SystemUI/Launcher → 卡开机动画。

已排除：
- `/proc/sys/kernel/ngroups_max` = 65536（15 远小于上限，所以不是数量问题）
- 无 user namespace（init 和 zygote 的 ns 列表里都没有 user）
- SELinux permissive（enforce=0）
- 内核无 YAMA、`CONFIG_MULTIUSER=y`
- `/linkerconfig/ld.config.txt` 存在（191 KB）
- dalvik-cache 清空无效

**下一步排查方向**：
1. 取到那 15 个 gid 的具体数值（进程存活时间太短，`/proc/<pid>/status` 抓不到；
   可考虑改 `Zygote.cpp` 的日志或从 `/system/etc/permissions/*.xml` 的
   `<permission ... group="...">` + `/vendor/etc/permissions` 反推）
2. 重点怀疑 OPPO 权限 XML 里映射出的**厂商专属 gid**（如 5xxxx 段）在这个
   venus 内核上不合法
3. 若定位到具体 gid，可考虑：删除对应权限 XML 的 group 映射，或直接
   patch `app_process64` 让 `setgroups` 失败不致命

### 调试手法（很有用，记下来）

```
adb root
adb shell setprop wrap.<package> logwrapper   # 让 zygote 经 logwrapper 启动该应用
adb shell am force-stop <package>; adb shell am start -n <package>/<activity>
adb logcat -d | grep -E 'FatalError|setgroups|app_process'
```

### 设备状态

电量低（刷完时约 5%，且移植包不充电），之后设备自行关机/离线。
**下次测试前务必先关机充电到 30% 以上。**

## 2026-12-11 23:30 🎉 v0.45：移植包成功进入桌面（用户确认"进桌面了"）

### 决定性修复：platform.xml 里的无效 gid 映射

应用进程 abort 的最终原因（用 `setprop wrap.<pkg> logwrapper` 抓到）：

```
com_android_internal_os_Zygote.cpp:579: setgroups failed: Invalid argument, gids.size=15
```

`dumpsys package com.android.settings` 显示系统共享 uid 的 gid 列表里有一个 **`-1`**：

```
sharedUser=SharedUserSetting{... android.uid.system/1000}
gids=[2001, -1, 1065, 3002, 3003, 3001, 3007, 2901, 1007, 3006, 3005, 3004]
```

`-1` 来自 `/system/etc/permissions/platform.xml` 里 **6 个 AOSP 新 gid 名**（donor 的
libcutils AID 表里没有）：`loop_radio`、`reserved_disk`、`security_log_writer`、
`system_ucenter`、`vendor_launcher`、`vendor_saures`。

**修复：删掉这 6 个 `<group gid="..."/>` 元素（保留权限本身）**，重建 system + super。

结果：**应用正常启动 → SystemUI/Launcher 起来 → 进入桌面** ✓
（原始文件备份在 `C:\Temp\platform.xml.orig`）

### 新问题：进桌面后数秒到数十秒会重启

现象：能看到桌面，然后自动重启（循环）。下一步排查方向：
1. recovery 下读 `oops` 分区（若是内核 panic 会写明原因）
2. 若是 system_server crash → `logcat -b crash` / `/data/tombstones`
3. 重点怀疑：OPPO 的某些后台服务在桌面起来后崩溃（我们已删 mimd，可能还有别的 updatable 服务）

### 里程碑

- ✅ 系统启动到桌面（ColorOS 15 的 UI 完整显示）
- ⏳ 稳定性（会自动重启）
- ⏳ 充电（OPPO 充电 HAL 缺失，插线不充）

## 2026-12-12 00:15 v0.46：色彩模式补丁生效，但出现新的 PowerManagerService 崩溃

### 已确认修复（日志证据）

- v0.45 进桌面后反复重启的根因是 **OplusFeatureColorMode 色彩模式崩溃**：
  ```
  *** FATAL EXCEPTION IN SYSTEM PROCESS: Color mode handler
  java.lang.IllegalArgumentException: Invalid colorMode: 0
      at ColorDisplayService.setColorModeInternal
      at OplusFeatureColorMode.updateColorMode1(OplusFeatureColorMode.java:287)
  ```
  （我在 v0.30 基线时把 `oplus-services.jar` 还原成原版，dex 补丁一直没打回去）
- v0.46 重新打入补丁（`updateColorMode1`/`updateColorMode2` → return-void，入口保留），
  上机后 `grep -c 'Invalid colorMode'` = **0** ✓ 色彩模式崩溃消失

### 新出现的崩溃（待查）

v0.46 每次启动 system_server 都在 **PowerManagerService 构造**时崩溃（24 次全相同）：

```
java.lang.RuntimeException: Failed to create service com.android.server.power.PowerManagerService
Caused by: java.lang.NullPointerException: Attempt to read from field
    'android.os.MessageQueue android.os.Looper.mQueue' on a null object reference
    at android.os.Handler.<init>
    at com.android.server.power.batterysaver.BatterySaverController$MyHandler.<init>
    at com.android.server.power.batterysaver.BatterySaverController.<init>
    at com.android.server.power.PowerManagerService.<init>
```

即 `PowerManagerService` 拿到了 **null Looper**。

**下一步（重要）**：v0.45（未打 dex 补丁）时 PowerManagerService 是正常的（能到 AMS ready、
进桌面），所以怀疑是**我重打包 `oplus-services.jar` 的方式**引入的问题：
- 原版 jar 里 `classes.dex` 可能要求 **stored(未压缩)** 或特定对齐
- 排查法：用 donor 原始 `oplus-services.jar` 重建一版（v0.47）对照；
  若 PM 恢复正常 → 说明是 jar 打包问题，改为"保留原压缩/对齐方式重打包"

### 已知仍缺（下一步素材）

`com.android.phone` / `org.codeaurora.ims` 崩溃：`QtiCarrierConfigHelper` 等 QC IMS 类缺失，
它们在 **`my_bigball` / `my_stock`** 富分区里（OFP 中分别为 1186 MB / 971 MB）。
OFP 下载在 00:00 左右很慢，未完成。

## 2026-12-12 00:45 ✅ v0.48：成功进入完整 UI（已截图取证）

### 关键修复：dex 补丁要"改指令不改结构"

- 之前的补丁把 `insns_size` 改成 1、`tries_size` 清零 → **dex 结构被破坏**
  （在设备上 `dex2oat64 --compiler-filter=verify` 返回 rc=1）
  → `oplus-services.jar` 里的 OPPO 扩展类加载失败 → **PowerManagerService 构造 NPE**
  （`Looper.mQueue` on null）→ system_server 立即崩
- 正确做法：**指令数量保持不变**，把方法体全部填 `NOP(0x0000)`，最后一条填
  `return-void(0x000E)`，再重算 adler32(offset 8) 和 SHA-1(offset 12)
  → `dex2oat --compiler-filter=verify` **rc=0** ✓ 结构合法
- 只补 `updateColorMode1` / `updateColorMode2`（真正调 `setColorModeExt` 的两个），
  **保留** `updateColorMode` 入口，避免破坏状态机

### v0.48 验证结果

```
boot_completed = 1
system_server  = 2857   （连续 7 分钟 pid 不变）
systemui       = 3910
Invalid colorMode 崩溃 = 0
PowerManagerService 崩溃 = 0
```

截图：`out\v0.48-desktop.png` —— **OxygenOS 14「关于设备」完整界面**，
设备名 M2011K2C、Android 14、电池 44%、状态栏/导航栏/卡片全部正常渲染。

### 剩余问题

1. **约 7 分钟后自动重启**（比之前"进桌面即重启"好很多）。日志显示
   `org.codeaurora.ims` / `com.android.phone` 因缺 QC IMS 类崩溃：
   `NoClassDefFoundError: org.codeaurora.ims.utils.QtiCarrierConfigHelper`
   → 需要 **my_bigball / my_stock** 富分区里的 QC IMS jar（OFP 中 1186MB / 971MB，
   夜间下载未完成）
2. 充电 HAL 缺失（插线不充电）

### 当前树内已包含的全部修复（v0.48 = 可开机包）

1. `my_product` 内容合并 + 真实 GooglePackageInstaller
2. `framework-res` 补丁（`config_servicesExtensionPackage` → `com.android.shell`）
3. `android.ext.services` stub APK
4. `ModuleMetadata` stub APK
5. vendor 移除 `mimd-service`（否则 init 卡在 on boot 前）
6. `platform.xml` 删除 6 个无效 gid 映射（loop_radio 等，否则 setgroups EINVAL → 应用全部 abort）
7. `oplus-services.jar` **NOP 版**色彩模式补丁（结构不变）
8. super 增加 `mi_ext_a` 分区（空目录骨架，使 11 个 overlay 成功挂载）
9. system 内 adb 授权钩子（`/dev/cust` 日志 + `/data/misc/adb/adb_keys` 自动写入）

## 2026-12-12 01:50 「亮屏就响」排查 + v0.49

现象：用户反馈"喇叭一亮屏就响"。

排查：
- `dumpsys audio` 所有 SoundPool 播放器均为 `state:idle` → **没有音频在播放**
  → 说明不是软件放音，而是音频通路/功放（cs35l41）被反复开关产生的爆音
- 发现 `com.oplus.audio.effectcenter`（`/product/app/AudioEffectCenter`）
  每 3 秒尝试创建不存在的音频特效：
  `AudioFlinger: createEffect() error -2 from getEffectDescriptor`
  `ec7178ec-e5e1-4432-a3f4-4657e6795210` 不在 audio_effects.xml 里
  → 每次尝试都会开关一次音效引擎，很可能是爆音源
- v0.49 从 product 分区删除 `AudioEffectCenter` 并重建 product/system/super

**结果：用户反馈仍会有爆音** → 说明不是它。

下一步方向：
1. `/vendor/etc/audio_effects.xml` 里同时挂了 `misoundfx`(小米) 和 `ozo_processing`(OPPO/OzO)，
   在 venus 音频 HAL 上混用可能引发通路重配 → 试着精简该配置
2. 怀疑 sound trigger（语音唤醒）在亮屏时打开音频通路：
   `sound_trigger_hw: stdev_open` / `cs35l41` 相关 dmesg
3. 排除法：把媒体音量调到 0 后观察是否还有爆音（区分软件放音 vs 功放上电）

## 2026-12-12 03:10 v0.50：干掉常驻热循环，系统终于稳定

### 根因：TeleService 是 persistent 应用，启动即崩 → AMS 无限重启 → 每秒几十次

`com.android.phone` = `/system_ext/priv-app/TeleService/TeleService.apk`，
它依赖 QC IMS 类（`org.codeaurora.ims.QtiImsExtListenerBaseImpl`）而缺失 →
`ClassNotFoundException` → 崩溃 → 因为是 persistent，AMS 立刻重启 → **热循环**。

后果：CPU 被占满，system_server 处于持续降级状态 —— 这就是"相机打不开、主页/多任务点不动"的真正原因。

**修复（v0.50）**：从 system_ext 删除 `priv-app/TeleService` 和 `priv-app/ims`
（重建 system_ext 1069 MB），super 重新打包。

### v0.50 验证结果

```
boot_completed = 1
systemui = 3915   launcher = 4348
phone 崩溃 = 0     ims 崩溃 = 0
system_server FATAL = 0
```

桌面完整可用（截图 `out/v0.50b.png`：壁纸、相机图标、状态栏 33%、三键导航）。

### 剩余问题与已定位的线索

1. **相机**：`com.oplus.camera` 崩溃
   `ClassNotFoundException: com.oplus.ocs.camera.configure.CameraConfigure`
   → 该类**确实在** `OplusCamera.apk` 的 `classes12.dex` 里（已本地验证），
     但运行时加载不到 → 多 dex/预编译 oat 的问题，待查
2. **亮屏啸叫**：亮屏瞬间内核打开 3 个 ADC + MIC BIAS + cs35l41 PCM，
   而音频策略层 `Inputs (0)`（没有框架客户端）→ **HAL 级的 AON/MMAP 采集**；
   禁用 `com.oplus.nhs`/`gesture`/`eyeprotect` 无效，仍待查
3. **约 10 分钟重启**：仍在

## 2026-12-12 03:20 v0.51：手势导航修复

### 根因

`framework-res.apk` 里：

```
integer/config_navBarInteractionMode = 0     ← 三键导航
```

OnePlus 原机靠 RRO overlay（`android.framework.res.rro.oneplus`）改成 2，
但该 overlay 在我们包上是 **immutable**（`cmd overlay enable` 报
`cannot enable immutable overlay packages in runtime`）。

### 修复：直接改 ARSC 里的整数值

新工具 `tools/arsc_patch_integer.py`：
- 解析 ResTable → 找到 `integer` 类型（type id 0x0e）的默认配置 chunk
- 偏移表在 `chunk + header_size`（不是 entriesStart），entry 数据在 `chunk + entriesStart + offset`
- 把 `0x010e00ba` 的 inline `Res_value.data` 从 0 改成 2
- resources.arsc 保持 **stored**（不压缩）

验证（aapt2）：
```
resource 0x010e00ba integer/config_navBarInteractionMode
  () 2
```

v0.51 上机后 `settings put secure navigation_mode 2` →
底部出现手势条，三键消失 ✓（截图 `out/v0.51-gesture.png`）

### GitHub

- 仓库：https://github.com/Usually1101/mi11-venus-oplus-port
- Release v0.48：https://github.com/Usually1101/mi11-venus-oplus-port/releases/tag/v0.48
  （2 个 1907 MB 分片，已公开）

## 2026-12-12 11:00 v0.54：相机框架补丁修好（工具 bug），相机开始出帧

### 重要：dex 补丁工具有个"静默失效"的 bug

`tools/dex_patch_nop.py` 里：

```python
def patch_dex(data, descriptor, method_name):
    buf = bytearray(data)     # ← 又复制了一份！
    ...改写 buf...
```

调用方传入的 bytearray 被复制，**改的是副本**，所以 jar 里一个字节都没变
（但脚本仍旧打印"已 NOP"，md5 也和原版一致 —— 一度被误判为生效）。

修复：`patch_dex(buf, ...)` 直接就地修改传入的 bytearray。
修好后校验：

```
原版 classes.dex 前 4 条指令: 0x0012 0x0439 0x0006 0x2070
补丁 classes.dex 前 4 条指令: 0x0000 0x0000 0x0000 0x0000
md5: 92dde98c... -> 09d2ad1f...
dex2oat --compiler-filter=verify: rc=0
```

### 相机问题链（完整）

1. `com.oplus.camera` 崩溃：`ClassNotFoundException: com.oplus.ocs.camera.configure.CameraConfigure`
   → 该类在 APK 的所有 dex 里**只有引用没有定义**（用 class_def 解析确认），
     属于 OPPO 的 "dex 容器"/OTA 下发模块，ROM 包里没有 → **OPPO 官方相机无法修复**，
     只能用第三方相机（已实测安装 Fossify Camera 可行）
2. 所有相机 App 黑屏：`IllegalArgumentException: Could not find tag for key
   'com.oplus.is.sdk.camera.package'` ← `OplusCameraManager.parseSessionParameters` 硬读
   OPPO 私有 HAL tag，venus HAL 没有 → 会话创建失败
   → v0.54 用 NOP 补丁跳过该方法（`oplus-framework.jar`）
3. `oplus-framework.jar` 是 boot classpath jar，类被 AOT 编进
   `boot-oplus-framework.{art,oat,vdex}` → 改 jar 不生效，必须**同时删除 boot image**
   （v0.53 起已删）
4. v0.54 结果：`Could not find tag` 错误 **0** 次、`Unable to configure camera` **0** 次、
   `dumpsys media.camera` 显示 **Frames produced: 635** → 相机管线已通

### 第三方 APK 安装被 PM 拒（重要经验）

现代 APK 直接 `pm install` 会报：

```
Failure [-124: Targeting R+ (version 30 and above) requires the resources.arsc
of installed APKs to be stored uncompressed and aligned on a 4-byte boundary]
```

即使 arsc 确实 stored + 4 字节对齐也会被拒（该 PM 的校验有 bug）。
**可行做法**：用 `tools/target_sdk_patch.py` 把 AndroidManifest 的
`targetSdkVersion` 改到 29（绕过 R+ 校验），然后：

```
zipalign -p -f 4 in.apk out.apk
apksigner sign --ks tools\keys\stub.jks --ks-pass pass:android --key-pass pass:android --ks-key-alias stub --out signed.apk out.apk
adb push signed.apk /data/local/tmp/x.apk && adb shell pm install -r /data/local/tmp/x.apk
```

注意 zipalign 必须带 `-p`（page-align .so），否则报
`INSTALL_FAILED_INVALID_APK: Failed to extract native libraries`。

### 新增工具/脚本

- `tools/dex_patch_nop.py` —— 保结构 NOP 补丁（修好 bug 后可用）
- `tools/find_class_def.py` —— 全树搜索某个类是否被"定义"（区分引用）
- `tools/target_sdk_patch.py` —— 改 APK targetSdkVersion（装老 SDK 绕过 PM bug）
- `tools/arsc_patch_integer.py` —— 改 ARSC 整数值（手势导航就是用它）
- `scripts/flash_super_safe.ps1` —— 序列号强绑定 + 稀疏镜像结构校验的刷机脚本
  （有小米 14 接入时的误刷风险，已用此脚本规避）

### 当前版本状态（v0.54）

- ✅ 开机进桌面、手势导航、状态栏/导航栏正常
- ✅ 相机管线打通（出帧、无会话错误）
- ⚠️ 拍照保存未验证成功（MediaStore/DCIM 里没有文件，待查）
- ⚠️ OPPO 官方相机不可用（缺 OCS 模块，用第三方相机替代）
- ⚠️ 音频滋滋声、充电 HAL、OPPO 私有 tag 依赖仍待处理

## 2026-12-12 11:50 ✅ 相机完全打通（预览 + 拍照）

### 结论

v0.54 + 第三方相机 App（Fossify Camera）实测：

- 预览实时画面 ✓
- 拍照成功：`/sdcard/DCIM/IMG_20250101_094342.jpg`，**1872×4160 JPEG，144 KB** ✓
- MediaStore 正确登记（`owner_package_name=org.fossify.camera`）✓
- 正常重启后依然有效（不依赖任何临时 `setprop`）✓

之前以为 `debug.sf.hw=1` 是关键 —— **是误判**：真正原因是那时补丁失效（工具 bug），
表面症状是预览黑屏；补丁修好 + 重启后，`debug.sf.hw=0` 也能正常预览。

### 相机问题完整链条（最终版）

1. OPPO 官方相机不可用：`ClassNotFoundException: ...CameraConfigure`
   → 该类在所有 dex 里只有引用没有定义（OPPO 的 OCS 模块是 OTA 下发，ROM 包里没有）
   → **只能用第三方相机**，OPPO 相机无解
2. 所有相机 App 建会话失败：
   `IllegalArgumentException: Could not find tag for key 'com.oplus.is.sdk.camera.package'`
   → `OplusCameraManager.parseSessionParameters` 硬读 OPPO 私有 HAL tag
   → NOP 掉该方法（`oplus-framework.jar`）
3. `oplus-framework.jar` 在 boot classpath，类被 AOT 编进
   `boot-oplus-framework.{art,oat,vdex}` → 必须同时删除 boot image，jar 改动才生效
4. 工具 bug：`dex_patch_nop.py` 里 `buf = bytearray(data)` 复制导致补丁不生效，
   修掉后（就地修改）才真正写入

### 安装第三方 App 的正确姿势（重要）

直接 `pm install` 会被 PM 的 arsc 校验拒绝（即使 arsc 合规）。可行流程：

```
python tools\target_sdk_patch.py in.apk step1.apk 29
zipalign -p -f 4 step1.apk step2.apk
apksigner sign --ks tools\keys\stub.jks --ks-pass pass:android --key-pass pass:android --ks-key-alias stub --out signed.apk step2.apk
adb install signed.apk
```

（`zipalign -p` 必须有，否则报 native libraries 提取失败）

### 当前已知问题

| 问题 | 状态 |
|---|---|
| 相机 | ✅ 已解决（第三方 App） |
| OPPO 官方相机 | ❌ 无法修复（缺 OCS 模块） |
| 音频滋滋声 | ⚠️ 待查（播放失真，疑似 amp/effect 链） |
| 充电 | ⚠️ 缺 OPPO 充电 HAL，插线不充 |
| 手势导航 | ✅ 已解决（ARSC 补丁） |
| 应用安装 | ✅ 有绕过方案 |
| 系统稳定性 | ✅ 多次整夜运行不重启 |

## 2026-12-13 12:15 ✅ v0.67：双清（全新数据）后首次成功启动

这是移植工程的关键转折：之前的包都依赖 /data 里的历史状态，一旦 wipe data 就永久卡开机。
v0.67 解决了**首次启动（first-boot）链路上的 5 个连环问题**，现在可以干净安装。

### 必读：为什么"清数据就卡开机"

PMS 在首次启动时要重新扫描全部系统包与 APEX，这套 OPPO 框架在这些检查上有 5 处会 fatal：

1. **APEX 全部解析失败**
   `IllegalStateException: Unable to parse: /system/apex/xxx.apex`
   `Caused by: PackageManagerException: Targeting R+ ... requires the resources.arsc ... stored uncompressed and aligned`
   → OPPO 在 `ParsingPackageUtils.parseBaseApk` 里的检查**逻辑写反**了
   （`if-eqz containsAllocatedTable` 时跳过报错），导致 arsc 正常的包反而被拒。
   **修复**：把该 `if-eqz`（38 0d 21 00）改成 `goto +0x21`（28 21 00 00）—— 无条件跳过

2. **appsearch.apex 不能删**
   删掉后 zygote 预加载 `android.app.ServiceRegistry` 失败 → `System zygote died`
   → 必须保留（`android.app.appsearch` 类在它的 framework jar 里）

3. **framework-res.apk 不能重签**
   我们改过 ARSC 后重打包丢了 v2 签名 → `No APK Signature Scheme v2 signature`
   用自签 key 重签 → `Signature mismatch on system package oplus for shared user android.uid.system`
   **修复**：改用 **donor 原始 framework-res.apk**（原厂签名），配置改动另想办法

4. **servicesExtension 检查**
   `Required services extension package is missing` → 原版 framework-res 里的配置指向不存在的包
   **修复**：patch `services.jar` 的该检查，直接返回 `"com.android.shell"`
   （dex 偏移处 `22 02 f8 25 1a 03 de 8d` → `1a 03 4f bc 11 03 00 00`）

5. **overlay 包重复**
   `Application package com.android.systemui.overlay.fingerprint.anim.cosmos already installed`
   原因：`/system/my_product/{overlay,product_overlay}` 与 product 分区重复
   **修复**：删除这两个目录（96 MB）

### 结论：哪些东西绝对不能动

- ❌ **vendor 不能整包重建**（erofs 重建会丢 init 依赖的元信息 → 卡第一屏）
- ❌ **framework-res.apk 不能改**（改了就没法保持原厂签名 → 共享 uid 签名冲突）
- ❌ **不能删 appsearch.apex**（zygote 依赖）
- ✅ 可以放心改的：`services.jar`（PMS 逻辑补丁）、`oplus-framework.jar`（相机 tag）、
  `oplus-services.jar`（色彩模式）、`/system/my_product/{overlay,product_overlay}`（删除）

### v0.67 实测

```
boot_completed = 1
system_server  = 2872
systemui       = 4703
崩溃           = 0
```

桌面正常（截图 `out/v0.67-home.png`）。**双清后首次启动约 3 分钟**。

### 新增工具

- `tools/patch_arsc_check.py` —— 跳过 OPPO 写反的 arsc 检查
- `scripts/flash_full_recovery.ps1` —— 完整恢复刷机（双清 + boot 链 + super）
- `scripts/flash_live.ps1` —— 带实时日志的刷机（能看清中断点）

### 回退项

- 手势导航退回三键（framework-res 恢复原版，`config_navBarInteractionMode=0`）
  → 下次用 **RRO overlay** 恢复，不改 framework-res

## 2026-12-13 14:40 ✅ v0.69：手势导航恢复 + 重要修正：充电其实是正常的

### 手势导航用 RRO overlay 恢复（不碰 framework-res）

- 构建 RRO：`targetPackage=android`、`isStatic=true`、`integer/config_navBarInteractionMode=2`
- 用 `aapt2 compile/link -I framework-res.apk` 构建，apksigner 签名（stub key）
- **关键**：这套 OPPO 系统**不扫描 `/system/overlay`**，必须放在 **`/product/overlay/`**
  （放 system 里 OMS 日志里连痕迹都没有）
- 实测：`cmd overlay list` 显示 `[x] com.mi11port.navbar.gestural`，`navigation_mode=2`，
  底部手势条恢复 ✓

### ⚠️ 重要修正：充电是正常的

之前记录"插线不充电"是**误判**：
- `dumpsys battery` 里 `Battery current: -474000` 是**负值**，但这是该 PMIC 的符号约定，
  **负数=充电中**
- 实测 `capacity`：26% → 28% / 3 分钟 ≈ **每小时 40%**，充电很快
- `Charger voltage: 0`（OPPO 电池服务报的）是因为 OPPO 充电 HAL 缺失，读不到数据，
  **不代表没充电**
- 底层状态正常：`input_suspend=0`、`restrict_chg=0`、`vbus_disable=0`
- `usb_real_type=USB`（SDP 500mA 档）但依然能充到这个速度

**结论：充电不是问题，不用修。**

### v0.69 状态

```
boot_completed = 1
systemui      = 4088
崩溃           = 0
overlay       = [x] com.mi11port.navbar.gestural
导航模式       = 2（手势）
已安装应用      = 216
充电           = 26% → 28% / 3 分钟
```