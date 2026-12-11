# MI11 (venus) ColorOS 15 移植 — 进度与状态

更新时间：2026-12-04 20:10

> **重大里程碑（v0.27）**：移植系统**真正启动完成** —— `sys.boot_completed = 1`，
> system_server 稳定运行，218 个包注册成功，adb 可连。屏幕停在开机动画是因为
> **SystemUI/Launcher 尚未起来**，根因是一个具体的 OPPO 显示特性崩溃（见下）。
>
> 当前剩余卡点：`FATAL EXCEPTION IN SYSTEM PROCESS: Color mode handler` →
> `IllegalArgumentException: Invalid colorMode: 0` @ `OplusFeatureColorMode.updateColorMode1`
> （oplus-services.jar）。venus 缺 `vendor.pixelworks.hardware.display.IIris` HAL，
> 显示色彩模式列表为空，OPPO 的特性每次调用都抛异常并拖垮 system_server，导致重启循环。
> 另有 Google SetupWizard 因缺 MANAGE_USERS 崩溃（已用 `pm disable-user` 绕过）。
>
> 手机当前在 fastboot；`flash06\super.img` 是完整 stock super（8.5 GB），可随时恢复。

## 目标

把 ColorOS 15 移植到小米11（venus，SM8350）。ColorOS 闭源，做法是**换 system 侧、留 device 侧**，详见 [PORTPLAN.md](PORTPLAN.md)。

## 已验证的里程碑

### M1. 解析 venus 的 super（非标准 liblp）✅

venus 的 super 不是标准 liblp：几何块在 **8192**、几何字段在 **+40**、表描述符在 **+80**、
metadata 版本 **10.2 / 3 槽 ×64KB**，而分区 extent 又是**镜像绝对偏移**（不能再加那 8KB）。

[self-written `tools/lpunpack.py`](tools\lpunpack.py) 自动探测这些差异，稀疏镜像原地读取。
验证：解出的 `odm_a` 用 `extract.erofs` 展开，能看到 `/etc/build.prop`、`/bin/xiaomi.knock.algorithm-service` 等真实文件。

stock super 实测（只有 A 槽有内容）：

| 分区 | 大小 |
|---|---|
| product_a | 4284.5 MiB |
| vendor_a | 1374.1 MiB |
| system_a | 682.1 MiB |
| system_ext_a | 552.0 MiB |
| odm_a | 17.0 MiB |
| mi_ext_a | 0.1 MiB |

super 设备 8.50 GiB；A/B 两个组各声明 8.45 GiB（同刻只用一个组，属正常）。

### M2. 重打包闭环 ✅

[`tools/repack_super.py`](tools\repack_super.py) 按参考镜像的 layout 调 `lpmake` 重建 super：

- 用 64 MiB 的测试 super 做端到端验证：`lpmake` 输出 → 我们的解析器回读 → 解出的
  `odm_a` / `mi_ext_a` **SHA256 与输入完全一致**
- 输出结构与原厂完全同构（geometry@0x1000、metadata@0x3000/0x13000、10.2 头、`--virtual-ab`）
- 修掉了两个坑：A/B 组不能按"组总和 ≤ 设备"裁剪；组上限要夹到设备可用空间

### M3. donor OTA 提取工具 ✅

[`tools/payload_dump.py`](tools\payload_dump.py)：不依赖 protobuf 库，自己实现 wire-format 解析，
支持 `list` / `extract`，处理 REPLACE / REPLACE_BZ / REPLACE_XZ / ZERO。
自测（[`tools/_selftest_payload.py`](tools\_selftest_payload.py)）全部 PASS。

### M4. 打包/刷机流水线 ✅

| 脚本 | 作用 |
|---|---|
| [`scripts/make_bundle.ps1`](scripts\make_bundle.ps1) | 组装刷机包（硬链接，不额外占空间），生成 README + `一键线刷.bat` |
| [`scripts/flash_fastboot.ps1`](scripts\flash_fastboot.ps1) | 刷机，顺序对齐已验证的 `一键线刷.bat`，自动识别 sparse |
| [`scripts/verify_bundle.ps1`](scripts\verify_bundle.ps1) | SHA256 校验，不碰手机 |
| [`scripts/unpack_stock.ps1`](scripts\unpack_stock.ps1) | super → 单分区镜像（自动处理稀疏） |
| [`scripts/build_rom.ps1`](scripts\build_rom.ps1) | 一键：解包 → 叠加 donor → 重打包 → 出包 |

### M5. v0.1 骨架包 ✅

`out\mi11-venus-v0.1\`：25 个镜像 / 7.63 GiB，内容 = flash06 里的 OS2.0.6.0 原样（等于重刷现系统）。

## 参考样本：社区 Flyme 移植包

`D:\Xiaomi11\[venus]Flyme-10.5.0.0A-...zip` 是现成的 venus 移植成品，结构很有参考价值：

```
images/super.img.zst  4346 MB   ← system 侧全在 super 里
images/boot.img        192 MB   ← 小米内核
images/vendor_boot.img  96 MB
images/vendor_dlkm.img  30 MB   ← 它自定义内核的模块（venus 原厂没有这个分区）
images/dtbo.img, modem, dsp, xbl/abl/tz/...   ← 原厂固件
Windows刷入.bat
```

结论：**我们和它的包结构一致**（super + boot/vendor_boot/dtbo + 固件），不用 vendor_dlkm。

### M6. v0.2 stock 重打包包 ✅

`out\mi11-venus-v0.2\`：25 个镜像 / 7.63 GiB。与 v0.1 的唯一区别是 **super 由我们自己用 lpmake 重建**
（`build\super_v0.2.img`，6.70 GiB sparse），内容仍是 stock 的 6 个分区。

验证：

- 结构对比：与原厂同构（base 8192 / geometry fields@40 / desc@80 / 10.2 / 3 槽）
- 抽样逐字节：6 个分区的头尾各 4 MiB 与源镜像完全一致，`mi_ext_a` 全量一致
- 另有 64 MiB 测试 super 的**全量 SHA256 回读一致**作为方法学验证

这个包的作用：**验证 lpmake 产物能被 venus 的 bootloader 接受**。这一步过了，
后面换 ColorOS 分区才有意义；不过就是重刷现系统，风险低（EDL 兜底）。

### M7. v0.3 第一个真移植包（ColorOS 16 系统侧）✅ 构建完成

`out\mi11-venus-v0.3\`：25 个镜像 / **8.69 GiB**。super 7.76 GiB（逻辑 8.50 GiB）由我们重建，分区构成：

| 分区 | 来源 | 大小 |
|---|---|---|
| system_a | ColorOS 16（小米14 移植包的 system） | 5248.1 MiB |
| system_ext_a | ColorOS 16 | 904.9 MiB |
| product_a | ColorOS 16 | 438.1 MiB |
| vendor_a | **venus 原厂** | 1374.1 MiB |
| odm_a | **venus 原厂** | 17.0 MiB |
| mi_ext_a | **venus 原厂** | 0.1 MiB |

校验：6 个分区头尾各 4 MiB 与源镜像逐字节一致；super 结构与原厂同构。

**为什么不是 ColorOS 15**：手头没有 A15 的 ColorOS system 镜像（onfix/romleyuan 付费，tadiphone 无 A15），
只有这个 ColorOS 16 包可用。等拿到 COS15 donor，把 `donor\cos15\` 放好跑
`build_rom.ps1 -Version v0.4 -Donor donor\cos15` 即可，流程完全复用。

**已知必挂点**（这一版没打补丁，预期卡开机）：

1. donor 的 system 里带着 OPPO 的分区目录：`/my_bigball`、`/my_heytap`、`/my_product`、`/my_manifest`、
   `/my_carrier`、`/my_engineering` 等（"MiApps"式合并）。venus 没有这些分区，init/fstab 里去 mount
   这些 by-name 设备会失败 → 需要改 init/fstab 或做 bind-mount。
2. A16 system + A14 vendor（VNDK 36 vs 34）→ linker namespace / HAL 接口对不上。
3. ColorOS 的 init 会校验 `ro.oplus.*` / 机型属性。

### M8. erofs 改包能力（保留 SELinux 上下文）✅

改 system 的前提。流程用 MIO-KITCHEN 的 `extract.erofs` + `mkfs.erofs` 验证通过：

1. `extract.erofs -i odm_a.img -x -o out` → 得到文件树 + `config/{fs_config,file_contexts,fs_options}`
2. `mkfs.erofs -zlz4hc -T 0 -U <uuid> --mount-point=/odm_a --fs-config-file=... --file-contexts=... out.img out/odm_a`
3. 把重建镜像解回来对比：**45 个文件内容 SHA256 全等**；`-p` 条目 **54 条，路径/权限/uid/SELinux 标签零差异**

关键点：`--mount-point` 要和抽取时的目录名一致（`/odm_a`），这样标签映射才与原镜像一致。

工具：[`tools/patch_bootcmd.py`](tools\patch_bootcmd.py)（改 boot/vendor_boot 的 cmdline，固定字段原地改写，其余字节不动）。

### M9. v0.4：ColorOS 16 + permissive 启动 ✅

`out\mi11-venus-v0.4\`：与 v0.3 同一份 super（硬链接），但 `vendor_boot` 的 cmdline 追加了
`androidboot.selinux=permissive`（验证：magiskboot 回读 cmdline 已含该参数，ramdisk/dtb 大小不变）。

A16 system 跑在 A14 vendor 上，SELinux enforcing 几乎必然早期就被拒；先 permissive 拿下 logcat 再说。

### M10. 布局核实：donor 与 stock 同构 ✅

之前担心 donor 的 system 镜像“根下多一层 `/system`”。核实结果：**stock venus 的 system 镜像布局完全一样**
（根下有 `/system` 目录 + `/bin`、`/init` 等根级符号链接）—— 两者都是 system-as-root 挂在 `/`。

因此：donor 直接当 `system_a` 用是**结构正确**的；donor 里的 `/my_bigball`、`/my_heytap`、`/my_product`
等目录会直接出现在 `/my_*` 绝对路径下，**不需要额外建分区**。我上一轮的担心作废。

### M11. VINTF 静态兼容性分析（量化“为什么 A16 跑不起来”）✅

新增 [`tools/vintf_check.py`](tools\vintf_check.py)：解析 system 的 `compatibility_matrix.device.xml`（要求侧）
与 vendor 的 `manifest*.xml`（提供侧），比对 HAL 名称与版本。

对 ColorOS 16 system × venus vendor 的结果：

| 项 | 数量 |
|---|---|
| device matrix 要求 | 272 个 HAL 名称 / 365 条版本条目 |
| venus vendor 提供 | 125 个名称 / 134 条 |
| **缺失** | **215 个名称**（其中关键的见下） |

缺失里最致命的一批（都是 AIDL 新接口，A14 的 vendor 根本没有）：

- `android.hardware.audio.core`（v2 / v3）
- `android.hardware.radio` + `.data` / `.messaging` / `.modem` / `.network` / `.sim` / `.voice`
- `android.hardware.nfc`、`android.hardware.biometrics.face`
- `android.hardware.tether-offload`、`android.se.omapi`、`android.hardware.secure_element`

> 注：脚本对 `<version>1-3</version>` 这种区间写法按字面处理，所以“缺失”数偏保守/偏多；
> 但 `audio.core`、`radio.*`、`nfc` 这些是硬缺口，结论不受影响。

**结论：A16 系统 + A14 vendor 不是“打几个补丁”能解决的**，要么写 AIDL HAL shim（工作量按人月），
要么把 vendor/odm 也换成同 SoC 的 ColorOS 机器（SM8350：Find X3 Pro / 一加 9 Pro / realme GT）。

### M12. 战略修正

社区能跑的 venus 移植（Flyme 包）是**同 SoC 换全套**：它的 super 里 vendor 是魅族 18（SM8350）的。
所以两条路：

1. **同 SoC 全换**（最稳）：需要一台 SM8350 的 ColorOS 15 机型做 donor。但一加 9 Pro 官方只到
   OxygenOS 14（A14），Find X3 Pro 大概率也没有 ColorOS 15 → 这条路可能拿不到 A15 donor。
2. **只换 system 侧**（社区 Fiime 的做法，基于 Find X8 Ultra）：系统 A15 + venus vendor A14，
   差 1 代，缺口比 A16 小得多（等于把上面 215 个缺失砍掉大半），但仍需要 shim + 属性/init 补丁。

所以**目标版本必须是 A15**：A16 的缺口大到没有工程意义，而 A15 是社区已经证明可行的。

### M13. 拆出"能开机配方"（Flyme 成品包实测）✅

只解 super 头部 96 MB（流式解 zstd，不落 4.5GB 全镜像）就能读 metadata，Flyme 包的布局是：

| 分区 | Flyme | venus 原厂 |
|---|---|---|
| system_a | 5012.4 MiB | 682.1 |
| vendor_a | **1160.0 MiB** | 1374.1 |
| system_ext_a | 1141.1 MiB | 552.0 |
| product_a | 478.1 MiB | 4284.5 |
| odm_a | 1.8 MiB | 17.0 |
| mi_ext_a | 无 | 0.1 |

**它换了 vendor**（魅族 18，SM8350），并且把 mi_ext 整个删掉。
这就是"只换 system 不换 vendor 跑不起来"的直接证据 —— 与 VINTF 分析的结论一致。

新增工具：[`tools/unzip_entry.py`](tools\unzip_entry.py)（Python zip 流式提取，比 PowerShell 的
ZipArchive 快 10 倍以上，158 MB/s vs 5 MB/s）。

### M14. donor 渠道彻底排查完毕 + 找到可用的同 SoC 底包地址

| 渠道 | 结果 |
|---|---|
| onfix / romleyuan / romjd / firmwaredrive | 全部要注册或付费 |
| AndroidFileHost | 要登录，直链只返回 HTML |
| tadiphone dumps | 一加 9 Pro 只到 Android 12 |
| xreak.top | 有直链，但只做 HyperOS 移植 |
| **oxygenos.oneplus.net**（官方 CDN） | **有 OOS 14 直链，但本机 VPN 的 fake-IP（198.18.x）导致 TLS 握手失败**，curl/schannel 与 Python/OpenSSL 都不行 |
| OPPO CDN `gauss-*.allawnfs.com` | 带时效 token，过期 404 |

找到的可用地址（需要用户侧下载，写进了 [DONOR.md](DONOR.md)）：

- 一加 9 Pro OOS14 官方 OTA：`https://oxygenos.oneplus.net/8174_sign_LE2121_11_F_OTA_2290_all_DlbeyJ_00011011.zip`
- 一加 9 OOS14：`https://oxygenos.oneplus.net/8173_sign_LE2111_11_F_OTA_2290_all_nRBuNP_00011011.zip`
- 一加 9 Pro 14.0.0.740 QFIL 全量包：`https://firmwaredrive.com/files/134576`（要注册）

### M15. 新增两个工具

- [`tools/unzip_entry.py`](tools\unzip_entry.py)：Python zip 流式提取，**158 MB/s**（PowerShell 的 ZipArchive 只有 5 MB/s，差 30 倍）
- [`scripts/donor_from_ota.ps1`](scripts\donor_from_ota.ps1)：拿到 `payload.bin` 后一条命令出 donor 目录

### M16. 开始做真正的系统补丁（v0.5 构建中）

拿到 donor 之前，先把"改 system"的完整流程在自己手里跑通：

1. **解出完整 system 树**（`extract.erofs -x`，9493 个文件 / 7.45 GB，`config/` 里的
   `fs_config` / `file_contexts` / `fs_options` 齐全）
   - 关键经验：**C: 盘（SSD）解 9493 个小文件 5 分钟，D: 盘同操作要 30 分钟以上**，小文件写入是 D: 的死穴
2. **打补丁**（[`tools/patch_cos_for_venus.py`](tools\patch_cos_for_venus.py)）：
   - `compatibility_matrix.device.xml`：347 个 `<hal>` 中，把 vendor 给不出的 **265 个** 标成 `optional="true"`
     （否则开机会被 VINTF 检查直接 abort）
   - `system/build.prop`：`ro.build.product=qssi→venus`，补 `ro.product.device/name/model/brand/manufacturer`
   - 踩坑：glob 先命中了 `my_bigball/build.prop`，已还原并改为优先 `**/system/build.prop`
3. **重建 erofs**（`mkfs.erofs -zlz4hc --mount-point=/system --fs-config-file --file-contexts`）
   - lz4hc 单线程压缩很慢（实测 ~0.15 GB/分钟），5 GB 镜像要 20+ 分钟

> 这版的期望：能过 VINTF 检查、init 能往前走，但 **HAL 客户端仍然会失败**（HAL 服务本身不存在，
> 光把"要求"改成 optional 只是让检查不拦）。它的价值是验证"改 system → 重打包 → 刷入"的完整链路。

### M17. 找到真正可下载的同 SoC 底包（正在下）

你关掉 VPN 后网络变了：
- `oxygenos.oneplus.net` 已**废弃**（AliDNS 直接返回 Non-existent domain），旧链接全废
- **GitHub 反而能直连了**（之前被 fake-IP 挡）
- 关键发现：romprovider 的 LE2121（一加 9 Pro）页面挂着一个 **6.35 GB 的官方 component OTA**，
  托管在阿里云 OSS，不限速、不要登录：

```
https://gauss-componentotamanual.allawnofs.com/dfs/25/02/24/925436760aad447dbf7ab855cc466e19.zip
```

- 单连接被限速到 ~0.1 MB/s，已改用 [tools/fetch_ranges.py](tools\fetch_ranges.py)（8 线程分段下载，实测 15~19 MB/s）
- 下载中：`incoming\LE2121_ota.zip`

**这份包的意义**：一加 9 Pro = SM8350，OOS 14 = Android 14，和 venus 的 vendor 同代。
按 Flyme 成品包的配方（换 system/vendor/odm，去掉 mi_ext），这是**真正有机会开机**的路线。

代价：它是 OxygenOS 14（≈ColorOS 14），不是 ColorOS 15。而 COS15 那条路（A15 系统 + A14 vendor）
需要写 AIDL HAL shim，工作量以周计 —— 先拿到能开机的底座，再考虑换 system 升版本。

### M18. 拿到并解出 OnePlus 9 Pro (SM8350 / Android 14) 官方工厂包

**可用直链**（阿里云 OSS，无需登录、不限速）：

```
https://gauss-componentotamanual.allawnofs.com/dfs/25/02/24/925436760aad447dbf7ab855cc466e19.zip
```

- 6.35 GB，**OFP 工厂包**（不是 payload OTA），`IMAGES/` 里直接是分区镜像
- 单连接被限速到 ~1.5 MB/s，用 [`tools/fetch_ranges.py`](tools\fetch_ranges.py) 8 线程分段下载（峰值 20 MB/s）
- 合并 6.35 GB 太慢，改用 [`tools/split_zip.py`](tools\split_zip.py)：**把 .partN 伪装成一个可 seek 文件直接给 zipfile 用**，省掉 6.35 GB 重复写入

包内容（369 个条目）：

| 目录 | 内容 |
|---|---|
| `IMAGES/` | 241 个条目、8.28 GB：system.img / vendor.img / odm.img / system_ext.img / product.img / my_* 等全分区 |
| `RADIO/` | 50 个：modem、boot、vbmeta 等 |
| `MY_MANIFEST/` | OPPO 分区映射表 |

已提取并验证：

| 分区 | sparse | 转 raw 后 | 文件系统 |
|---|---|---|---|
| system | 775.4 MB | 0.76 GB | erofs |
| vendor | 579.2 MB | 0.57 GB | erofs |
| odm | 992.4 MB | 0.97 GB | erofs |
| system_ext | 1094.0 MB | 1.07 GB | erofs |
| product | 5.0 MB | ~0 | erofs |

**donor 是 Android 14 / SDK 34**（`ro.build.version.release=14`，`ro.build.product=qssi`），
和 venus 的 vendor 同代 —— 这就是能开机的关键前提。

### M19. v0.6（同 SoC A14 移植包）构建中

- 分区映射：donor 的 system/vendor/odm/product/system_ext → venus 的 `*_a`，`mi_ext` 保留 venus 原厂
- 用 venus 原厂 super 的 layout 重打包（组 A 上限 8.45 GiB，实际只用到 3.4 GB）
- 卡在 D 盘写入：lpmake 输出 3.4 GB，实测只有 0.4~3 MB/s，已写 2.2 GB

### M20. v0.6 已出包（同 SoC 移植，第一版）✅

`out\mi11-venus-v0.6\`：25 个镜像 / **4.29 GiB**

| super 内分区 | 来源 | 大小 |
|---|---|---|
| system_a | 一加 9 Pro OOS14 | 777.9 MiB |
| system_ext_a | 同上 | 1097.4 MiB |
| odm_a | 同上 | 995.5 MiB |
| vendor_a | 同上 | 581.1 MiB |
| product_a | 同上（**只有 5 MB 占位**） | 5.0 MiB |
| mi_ext_a | venus 原厂 | 0.1 MiB |

- `vendor_boot` 用 venus 原厂 + `androidboot.selinux=permissive`
- super 抽样校验 6/6 通过
- 已知缺陷：donor 的 `product` 是占位，OPPO 真正的产品内容在 `my_product`（496 MB）
  → 已据此构建 **v0.7**（`product_a` 换成 my_product），正在重打包

### M21. v0.7 构建中

把 `IMAGES/my_product.img`（496 MB，含 OPPO 的 app/overlay）转 raw 后作为 `product_a`，
重打包 super（约 3.85 GB）。预计比 v0.6 更容易过 framework 启动。

### M22. v0.7 已出包（同 SoC A14，可刷）✅

`out\mi11-venus-v0.7\`：25 个镜像 / **4.77 GiB**，super 3.85 GiB

| super 内分区 | 来源 | 大小 |
|---|---|---|
| system_a | 一加 9 Pro OOS14 | 777.9 MiB |
| system_ext_a | 同上 | 1097.4 MiB |
| odm_a | 同上 | 995.5 MiB |
| vendor_a | 同上 | 581.1 MiB |
| product_a | **my_product**（OPPO 真产品内容） | 497.9 MiB |
| mi_ext_a | venus 原厂 | 0.1 MiB |

- super 抽样校验 6/6 通过；`vendor_boot` 含 `androidboot.selinux=permissive`
- 关键判断：**venus 的 fstab 在它自己的 vendor_boot ramdisk 里**（donor 的 vendor 只有通用
  fstab 模板），所以挂载布局就是 venus 原厂那套 6 个分区 —— `my_*` 根本不会被挂载，
  这既避免了挂载失败，也意味着 OPPO 的 `my_bigball`/`my_heytap`/`my_stock` 内容缺失

预期：能过 first-stage init、可能到 bootanim；大概率缺 OPPO 应用/overlay 导致 SystemUI 异常。

### M23. v0.8 计划

把 `my_bigball` / `my_heytap` / `my_stock` / `my_preload` 的**内容树合并进 system 镜像根**
（system 挂在 `/`，所以 `/my_*` 绝对路径就能命中），再重建 system erofs。这是 COS16 移植包用过的做法。

### M24. v0.7 上机实测：卡开机 logo → 回落 recovery ⚠️

**刷写成功**（super 6 个 sparse 块 105 秒、boot/vendor_boot/dtbo/vbmeta/cust 全 OKAY，已双清 userdata+metadata），
但卡在开机 logo，随后自动进小米 recovery。

推断的失败位置（从现象倒推）：bootloader/vbmeta ✅ → 内核+first-stage init ✅（有 logo）→
挂载 super ✅ → **system init / framework ❌** → 重启次数保护 → recovery。

问题：v0.7 的 adb 是关的，recovery 里的 adb 又授权不了 → 拿不到 logcat，只能靠推。

### M25. v0.8 已出包（关键改动：默认开 adb）

`out\mi11-venus-v0.8\`：25 个镜像 / **5.25 GiB**，super 4.32 GiB，抽样校验 6/6

1. **`/my_product` 内容合并进 system 镜像根**（478 文件 / 0.58 GB），
   配合 [`tools/add_fs_entries.py`](tools\add_fs_entries.py) 补了 538 条 fs_config / file_contexts
   （否则 mkfs.erofs 会报 `failed to find ... in canned fs_config`）
2. **system/build.prop 加 `ro.debuggable=1`、`ro.adb.secure=0`、`persist.sys.usb.config=adb`**
   → 下次只要 init 能跑起来就能 `adb logcat`
3. `vendor_boot` 仍是 venus 原厂 + `androidboot.selinux=permissive`

## donor 现状（2026-11-29 排查）

| 来源 | 结论 |
|---|---|
| `D:\mi14\9.25Xiaomi14_MiApps_ColorOS_16.0.10.501_HOUJIIN-Beta4.zip`（8.05 GB） | **小米14 的 ColorOS 16 成品移植包**。它连 `vendor`/`odm` 一起换（同 SoC 的 ColorOS 机型才有可用 vendor），`system.new.dat` 5.1 GB。A16 系统对 venus 的 A14 vendor 差 3 代，暂不建议直接当 donor，但**做为结构参考极好** |
| `D:\Xiaomi11\[venus]Flyme-10.5...zip` | venus 的 Flyme 成品包，包结构（super + boot/vendor_boot/dtbo + 固件）与我们的方案一致 |
| tadiphone dumps | OnePlus 9 Pro 只到 Android 12，无 ColorOS 15 |
| onfix.cn | 有 Find X8（PKB110）ColorOS 15 线刷包，但下载链接**付费** |
| 官方 OTA `payload.bin` | 最稳，需要可用的下载直链（OPPO/一加 CDN），可配合 `payload_dump.py` 提取 |

**结论：现在缺一份 ColorOS 15（A15）的 system 侧镜像**。拿到后 `build_rom.ps1 -Donor <目录>` 就能出 v0.3。

## 当前状态

- D: 约 37 GB 可用
- 正在把 `build\super.raw`（8.50 GB）解成单分区镜像；这块盘写入只有 1~3 MB/s（存储栈查询都会卡），所以很慢
- WSL 的 VM 仍卡死（`WSLService` StopPending、`vmmemWSL` 杀不掉），`D:\WSL\Ubuntu\ext4.vhdx` 仍占 98.84 GB。
  现在不依赖 WSL，但重启一次能把这 65 GB 冗余回收

## 下一步

1. 解包完成 → `build_rom.ps1 -Version v0.2` 出 **stock 重打包包**，刷机验证 lpmake 产物能被 bootloader 接受（这是后续所有替换的前提）
2. 取 ColorOS 15 donor（官方 OTA 的 `payload.bin` 最稳），用 `payload_dump.py` 提 system/product/system_ext
3. `build_rom.ps1 -Version v0.3 -Donor <donor目录>` 出第一个真移植包
4. 刷入 → 收 logcat/dmesg → 按 [PORTPLAN.md](PORTPLAN.md) 的难点清单逐项修

## 风险与兜底

- 底层固件刷写中断会变砖，但 EDL 可救：`D:\Xiaomi11\edlwork\qfil_06.ps1` + `mi-noauth_888.elf`
- 分区原始备份：`D:\Xiaomi11\beifen`、`D:\Xiaomi11\nv`
- 手机：OS2.0.6.0 可正常开机，BL 已解锁，可随时连机
