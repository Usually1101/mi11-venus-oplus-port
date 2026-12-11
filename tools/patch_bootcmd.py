#!/usr/bin/env python3
"""Append kernel cmdline arguments to an Android vendor_boot / boot image in place.

The cmdline is a fixed-size field inside the header, so appending arguments does
not move any data: we rewrite the field (NUL padded) and leave everything else
byte-identical.

Usage:
  patch_bootcmd.py <image> [--add "androidboot.selinux=permissive"] [--out out.img]
"""
import argparse
import struct
import sys

CANDIDATE_CMDLINE_OFFSETS = {
    # Android boot header v3: magic(8) ver(4) page(4) kernel_addr(4)
    # ramdisk_addr(4) ramdisk_size(4) cmdline[1536] ...
    1536: 28,
    # vendor_boot header v3: magic(8) ver(4) page(4) kernel_addr(4)
    # ramdisk_addr(4) ramdisk_size(4) cmdline[2048] ...
    2048: 28,
    # vendor_boot v4 has the same cmdline offset/size
}


def find_cmdline(buf):
    for size, off in sorted(CANDIDATE_CMDLINE_OFFSETS.items(), key=lambda kv: -kv[0]):
        field = buf[off:off + size]
        text = field.split(b"\0")[0]
        # 合法 cmdline：可打印 ASCII 且以空格分隔，允许为空
        if all(32 <= c < 127 for c in text):
            return off, size, text.decode()
    return None, None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--add", action="append", default=[],
                    help="要追加的参数，可多次指定")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    with open(args.image, "rb") as f:
        buf = bytearray(f.read())

    magic = buf[:8]
    if magic not in (b"ANDROID!", b"VNDRBOOT"):
        raise SystemExit("不认识的镜像 magic: %r" % magic)

    off, size, cmdline = find_cmdline(buf)
    if off is None:
        raise SystemExit("找不到 cmdline 字段")

    print("magic      : %s" % magic.decode(errors="replace"))
    print("cmdline 位置: %d, 字段 %d 字节" % (off, size))
    print("原 cmdline : %s" % (cmdline or "(空)"))

    new = cmdline
    for extra in args.add:
        if extra not in new.split():
            new = (new + " " + extra).strip()

    if len(new.encode()) > size - 1:
        raise SystemExit("追加后超长: %d > %d" % (len(new), size - 1))

    field = new.encode().ljust(size, b"\0")
    buf[off:off + size] = field

    out = args.out or args.image
    with open(out, "wb") as f:
        f.write(buf)
    print("新 cmdline : %s" % new)
    print("已写入     : %s" % out)


if __name__ == "__main__":
    main()
