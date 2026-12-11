#!/usr/bin/env python3
"""Sample-verify a repacked super against source partition images.

Reads the first and last N bytes of every partition directly out of the super
image (sparse aware) and compares them with the source image. Full SHA256 of the
whole image is possible but this disk makes 7 GB re-extraction painful.

Usage:
  verify_super.py <super.img> <parts_dir> [--bytes 4194304]
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lpunpack as LP


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("super_img")
    ap.add_argument("parts_dir")
    ap.add_argument("--bytes", type=int, default=4 << 20)
    args = ap.parse_args()

    meta = LP.load(args.super_img)
    reader = LP.open_reader(args.super_img, 0)
    data_base = meta.get("data_base", 0)
    bad = 0
    total = 0
    try:
        for part in meta["partitions"]:
            name = part["name"]
            size = LP.part_size(meta, part)
            src_path = os.path.join(args.parts_dir, name + ".img")
            if size == 0:
                continue
            if not os.path.exists(src_path):
                print("跳过 %-16s (无源镜像)" % name)
                continue
            checks = []
            if size <= args.bytes * 2:
                checks = [(0, size)]
            else:
                checks = [(0, args.bytes), (size - args.bytes, args.bytes)]
            ok = True
            with open(src_path, "rb") as sf:
                for off, n in checks:
                    e = meta["extents"][part["first_extent"]]
                    super_off = e["target_data"] * 512 + data_base + off
                    got = reader.read_at(super_off, n)
                    sf.seek(off)
                    if got != sf.read(n):
                        ok = False
                        break
            total += 1
            if ok:
                print("OK      %-16s %9.1f MiB  (校验 %s)" % (name, size / 1024 ** 2,
                      "全部" if len(checks) == 1 else "头尾各 %d MiB" % (args.bytes // 1024 // 1024)))
            else:
                print("FAIL    %-16s" % name)
                bad += 1
    finally:
        reader.close()
    print("\n结果: %d 个分区, %d 个失败" % (total, bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
