#!/usr/bin/env python3
"""Repack a venus (Xiaomi 11) super image from per-partition images.

Reads the layout (device size, groups, partition order) from a reference super
image, takes partition images from an overlay directory (falling back to a
stock-parts directory), then calls lpmake.

Usage:
  repack_super.py --ref <stock super.img> --parts <dir> [--stock-parts <dir>]
                  --out <super.img> [--sparse] [--slack-mb 64]
                  [--lpmake <lpmake.exe>] [--dry-run]
"""
import argparse
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lpunpack as LP

ALIGN = 4096


def round_up(n, a=ALIGN):
    return (n + a - 1) // a * a


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", required=True, help="参考 super（取 layout）")
    ap.add_argument("--parts", required=True, help="覆盖镜像目录")
    ap.add_argument("--stock-parts", default="", help="缺省镜像目录")
    ap.add_argument("--out", required=True)
    ap.add_argument("--lpmake", default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                    "mk", "lpmake.exe"))
    ap.add_argument("--slack-mb", type=int, default=64, help="每个 group 预留余量")
    ap.add_argument("--sparse", action="store_true", default=True)
    ap.add_argument("--no-sparse", dest="sparse", action="store_false")
    ap.add_argument("--virtual-ab", action="store_true", default=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    meta = LP.load(args.ref)
    device_size = meta["block_devices"][0]["size"]
    geo = meta["geometry"]

    # 收集每个分区的镜像
    chosen, missing = {}, []
    for p in meta["partitions"]:
        name = p["name"]
        need = LP.part_size(meta, p)
        cands = [os.path.join(args.parts, name + ".img")]
        if args.stock_parts:
            cands.append(os.path.join(args.stock_parts, name + ".img"))
        src = next((c for c in cands if os.path.exists(c) and os.path.getsize(c) > 0), None)
        if src is None:
            if need == 0:
                continue          # 空槽位分区，直接不建
            missing.append(name)
            continue
        # 分区大小按镜像实际大小（4K 对齐）。不能用 max(stock)，否则换了更小的
        # donor 分区后仍按原厂大小占位，总量会超。
        size = round_up(os.path.getsize(src))
        chosen[name] = {"path": src, "size": size, "group": meta["groups"][p["group_index"]]["name"]}

    if missing:
        raise SystemExit("缺少镜像: %s" % ", ".join(missing))

    # 组大小：至少原值，且不小于本组分区之和 + 余量
    groups = {}
    for g in meta["groups"]:
        groups[g["name"]] = g["maximum_size"]
    for name, info in chosen.items():
        g = info["group"]
        used = sum(i["size"] for i in chosen.values() if i["group"] == g)
        groups[g] = max(groups.get(g, 0), used + args.slack_mb * 1024 * 1024)

    # 总量校验（metadata 也要占地方）
    meta_bytes = geo["metadata_max_size"] * geo["metadata_slot_count"] + 0x1000
    # 注意：venus 是 A/B 槽位分组（qti_dynamic_partitions_a / _b），两个组各自
    # 声明 8.45 GiB 而设备只有 8.50 GiB 是正常的 —— 同一时刻只用一个组。
    # 所以不能按"组总和 <= 设备"来裁剪，只校验每个组内部装得下。
    for gname, gsize in groups.items():
        used = sum(i["size"] for i in chosen.values() if i["group"] == gname)
        if used > gsize:
            raise SystemExit("分组 %s 装不下: 需要 %.1f MiB，组上限 %.1f MiB"
                             % (gname, used / 1024 ** 2, gsize / 1024 ** 2))

    used_total = sum(i["size"] for i in chosen.values())
    if used_total > device_size - meta_bytes:
        raise SystemExit("分区总量 %.1f MiB 超出设备可用 %.1f MiB"
                         % (used_total / 1024 ** 2, (device_size - meta_bytes) / 1024 ** 2))

    # 组上限不能超过设备可用空间（否则 lpmake 会写出装不下的镜像）
    cap = device_size - meta_bytes
    for gname in list(groups):
        if groups[gname] > cap:
            used = sum(i["size"] for i in chosen.values() if i["group"] == gname)
            groups[gname] = max(used, cap)

    cmd = [args.lpmake,
           "--device-size=%d" % device_size,
           "--metadata-size=%d" % geo["metadata_max_size"],
           "--metadata-slots=%d" % geo["metadata_slot_count"],
           "--super-name=%s" % meta["block_devices"][0]["partition_name"],
           "--output=%s" % args.out]
    if args.virtual_ab:
        cmd.append("--virtual-ab")
    if args.sparse:
        cmd.append("--sparse")
    for gname, gsize in groups.items():
        if gsize > 0:
            cmd.append("--group=%s:%d" % (gname, gsize))
    for name, info in chosen.items():
        cmd.append("--partition=%s:readonly:%d:%s" % (name, info["size"], info["group"]))
        cmd.append("--image=%s=%s" % (name, info["path"]))

    print("device: %.2f GiB  partitions: %d  groups: %d"
          % (device_size / 1024 ** 3, len(chosen), len(groups)))
    for name, info in chosen.items():
        print("  %-16s %9.1f MiB  <- %s" % (name, info["size"] / 1024 ** 2, os.path.basename(info["path"])))
    for gname, gsize in groups.items():
        print("  group %-26s %9.1f MiB" % (gname, gsize / 1024 ** 2))

    if args.dry_run:
        print("\n[dry-run] %s" % " ".join(cmd))
        return

    if os.path.exists(args.out):
        os.remove(args.out)
    print("\n调用 lpmake ...")
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        print(proc.stdout[-4000:])
        print(proc.stderr[-4000:], file=sys.stderr)
        raise SystemExit("lpmake 失败，退出码 %d" % proc.returncode)

    # 回读校验：分区数量、大小、名字
    check = LP.load(args.out)
    got = {p["name"]: LP.part_size(check, p) for p in check["partitions"]}
    bad = []
    for name, info in chosen.items():
        if got.get(name) != info["size"]:
            bad.append("%s: 期望 %d 实际 %s" % (name, info["size"], got.get(name)))
    if bad:
        raise SystemExit("回读校验失败:\n" + "\n".join(bad))
    print("输出: %s (%.2f GiB)" % (args.out, os.path.getsize(args.out) / 1024 ** 3))
    print("回读校验通过: %d 个分区，大小一致" % len(got))


if __name__ == "__main__":
    main()
