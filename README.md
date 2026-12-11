# mi11-venus-oplus-port

小米 11（venus / SM8350）移植 OnePlus 9 Pro（LE2121）OxygenOS 14 的移植工程 ——
**已成功开机进入完整系统 UI**（见下图），目前仍有"运行约 10 分钟后重启"的稳定性问题。

![桌面截图](img/v0.48-desktop.png)

> 截图来自 v0.48：设备名 `M2011K2C`、Android 14、系统 UI 完整渲染。

## 当前状态

| 项目 | 状态 |
|---|---|
| 开机到桌面 | ✅ 成功（`sys.boot_completed=1`） |
| SystemUI / Launcher | ✅ 正常启动 |
| 应用启动 | ✅ 正常（修复了 setgroups EINVAL） |
| 色彩模式崩溃 | ✅ 已修复（NOP 版 dex 补丁） |
| 稳定性 | ⚠️ 约 10 分钟后自动重启 |
| 充电 | ⚠️ 插线不充电（充电 HAL 缺失） |
| IMS / 电话 | ⚠️ `org.codeaurora.ims` 缺 QC IMS 类 |

## 移植结构

```
super (6 个逻辑分区)
├── system       donor OnePlus 9 Pro (OOS14) + 9 处修复
├── system_ext   donor 原样
├── product      donor my_product（497 MB）
├── vendor       venus 原厂（SM8350 同平台）
├── odm          venus 原厂
└── mi_ext       新建的空目录骨架（8 MB，让 overlayfs 能挂载）
```

## 关键修复（每一步都有日志证据）

1. **my_product 合并 + 真实 GooglePackageInstaller**
   → 解决 `There must be exactly one installer; found []`
2. **framework-res 补丁**：`config_servicesExtensionPackage` → `com.android.shell`
   → 解决 `Required services extension package is missing`
3. **`android.ext.services` stub APK**（aapt2 + apksigner 签名）
   → 同样解决上面的检查（当 arsc 补丁不生效时的兜底）
4. **`ModuleMetadata` stub APK**
   → 解决 `Call to getInstalledModules before metadata loaded`
5. **vendor 移除 `mimd-service`**
   → 否则 init 卡在 `on boot` 之前，zygote 永不启动
   （`process with updatable components 'mimd-service' exited 4 times before boot completed`）
6. **`platform.xml` 删除 6 个无效 gid 映射**（`loop_radio`、`reserved_disk`、
   `security_log_writer`、`system_ucenter`、`vendor_launcher`、`vendor_saures`）
   → 否则 `dumpsys package` 里出现 `gids=[..., -1, ...]`，
   zygote 对应用执行 `setgroups` 返回 EINVAL → **所有应用进程启动即 SIGABRT**
7. **`oplus-services.jar` NOP 版色彩模式补丁**
   （`updateColorMode1`/`updateColorMode2` 方法体填 NOP + 末尾 `return-void`，
   **保持指令数量不变**，只重算 adler32/SHA-1）
   → 解决 `Invalid colorMode: 0` 炸掉 system_server
   > ⚠️ 注意：不能改 `insns_size`/`tries_size`，否则 dex 结构损坏 →
   > 扩展类加载失败 → `PowerManagerService` 构造 NPE。
   > 正确性可用 `dex2oat64 --compiler-filter=verify` 验证（rc=0）
8. **super 增加 `mi_ext` 分区**（空目录骨架）
   → 否则 vendor 的 11 个 overlayfs 全部 `failed to resolve`，
   app 的 mount namespace 不完整
9. **system 内 adb 授权钩子**
   → 开机后把主机公钥写入 `/data/misc/adb/adb_keys` 并重启 adbd，
   解决移植包 adb 一直 `unauthorized` 的问题

## 刷机

```powershell
# 手机进入 fastboot（音量- + 电源）
.\scripts\flash_fastboot.ps1 -ImagesDir out\mi11-venus-v0.48\images -Yes -IncludeVbmeta
fastboot erase userdata
fastboot erase metadata
fastboot erase misc
fastboot set_active a
fastboot reboot
```

首次开机需要 5-10 分钟（dexopt）。

## 工具

| 工具 | 用途 |
|---|---|
| `tools/lpunpack.py` | 读写 venus 非标准 liblp super（含 sparse 就地读） |
| `tools/repack_super.py` | 按参考布局重打包 super |
| `tools/dex_patch_return.py` | 最小 DEX 补丁器（改方法体 + 重算校验和） |
| `tools/arsc_patch_inplace.py` | 原地 patch `resources.arsc` 字符串（保持 stored） |
| `tools/aboot_ramdisk.py` / `patch_bootcmd.py` | boot/vendor_boot ramdisk 与 cmdline 编辑 |
| `tools/fetch_ofp_entries.py` | 用 HTTP Range 只抓 OFP 里的指定分区 |
| `scripts/edl_cycle.ps1` | EDL 全自动：刷 super → 抓日志 → 读 cust |

## 文档

- [`docs/HANDOFF.md`](docs/HANDOFF.md) —— 完整的排查过程与结论（推荐先看）
- [`docs/REBUILD.md`](docs/REBUILD.md) —— 从零重建步骤
- [`docs/STATUS.md`](docs/STATUS.md) —— 里程碑记录

## 已知问题 / 下一步

1. **约 10 分钟后重启**：`org.codeaurora.ims` / `com.android.phone` 缺
   `org.codeaurora.ims.utils.QtiCarrierConfigHelper` 等 QC IMS 类
   → 需要 donor 的 `odm`（786 MB）或 `my_stock`（971 MB）里的 QC IMS jar
2. **充电 HAL 缺失**：OPPO 的 `vendor.oplus.hardware.charger` 不存在，
   插线不充电（关机由 bootloader 充电，安全）
3. 指纹 / 相机 / 传感器等尚未验证

## 免责声明

仅供学习研究。刷机有风险，变砖自负。
