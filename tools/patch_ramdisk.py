#!/usr/bin/env python3
"""Patch a boot image's ramdisk: replace a cpio file and/or add files.

Usage:
  patch_ramdisk.py <img> --out <out.img>
      [--replace <cpio_path> <local_file>]
      [--add <cpio_path> <local_file> [mode]]
"""
import argparse
import gzip
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aboot_ramdisk as A


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("img")
    ap.add_argument("--out", required=True)
    ap.add_argument("--replace", nargs=2, action="append", default=[])
    ap.add_argument("--add", nargs="+", action="append", default=[])
    args = ap.parse_args()

    info = A.parse(args.img)
    rd = info["buf"][info["ramdisk_off"]:info["ramdisk_off"] + info["ramdisk_size"]]
    raw = gzip.decompress(rd) if rd[:2] == b"\x1f\x8b" else rd

    for path, local in args.replace:
        body = open(local, "rb").read()
        raw = A.cpio_replace(raw, path, body)
        print("replace %-40s %d 字节" % (path, len(body)))

    extra = []
    for item in args.add:
        path, local = item[0], item[1]
        mode = int(item[2], 8) if len(item) > 2 else 0o100644
        extra.append((path.lstrip("/"), open(local, "rb").read(), mode))
        print("add     %-40s %d 字节 mode=%o" % (path, extra[-1][1].__len__(), mode))
    if extra:
        raw = A.cpio_rebuild(raw, extra)

    comp = gzip.compress(raw, 9)
    size = A.rebuild(info, comp, args.out)
    chk = A.parse(args.out)
    print("输出 %s ramdisk=%d 条目=%d%s" % (
        args.out, size, len(A.cpio_entries(raw)),
        (" dtb=%d" % chk["dtb_size"]) if chk["kind"] == "vendor_boot" else ""))


if __name__ == "__main__":
    main()
