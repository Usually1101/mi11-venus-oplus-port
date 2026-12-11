#!/usr/bin/env python3
"""Inspect / modify Android boot & vendor_boot images (header v3/v4).

Unlike magiskboot's repack (which drops the vendor_boot dtb), this rebuilds the
image byte-for-byte: header fields are kept, only the ramdisk blob changes and
only the affected size field is updated. The DTB is copied verbatim.

Usage:
  aboot_ramdisk.py info   <img>
  aboot_ramdisk.py list   <img> [pattern]
  aboot_ramdisk.py inject <img> <local_file> <cpio_path> <out_img> [--mode 0644]
"""
import gzip
import io
import os
import struct
import sys

PAGE = 4096
MAGIC_BOOT = b"ANDROID!"
MAGIC_VENDOR = b"VNDRBOOT"


# ---------- image parsing ----------

def parse_boot(buf):
    magic = buf[:8]
    kernel_size, ramdisk_size, os_version, header_size = struct.unpack_from("<4I", buf, 8)
    header_version = struct.unpack_from("<I", buf, 40)[0]
    cmdline = buf[44:44 + 1536].split(b"\0")[0].decode()
    off = (header_size + PAGE - 1) // PAGE * PAGE if header_size % PAGE else header_size
    kernel_off = off if header_size % PAGE == 0 else (header_size + PAGE - 1) // PAGE * PAGE
    # 标准布局：header(页对齐) + kernel(页对齐) + ramdisk
    kernel_off = (header_size + PAGE - 1) // PAGE * PAGE
    ramdisk_off = kernel_off + ((kernel_size + PAGE - 1) // PAGE * PAGE)
    return {
        "kind": "boot", "magic": magic, "header_size": header_size,
        "header_version": header_version, "cmdline": cmdline,
        "kernel_off": kernel_off, "kernel_size": kernel_size,
        "ramdisk_off": ramdisk_off, "ramdisk_size": ramdisk_size,
    }


def parse_vendor_boot(buf):
    magic = buf[:8]
    (version, page_size, kernel_addr, ramdisk_addr, ramdisk_size) = struct.unpack_from("<5I", buf, 8)
    cmdline = buf[28:28 + 2048].split(b"\0")[0].decode()
    tags_addr = struct.unpack_from("<I", buf, 28 + 2048)[0]
    name = buf[28 + 2048 + 4:28 + 2048 + 4 + 16].split(b"\0")[0].decode()
    header_size, dtb_size = struct.unpack_from("<2I", buf, 28 + 2048 + 4 + 16)
    dtb_addr = struct.unpack_from("<Q", buf, 28 + 2048 + 4 + 16 + 8)[0]
    ramdisk_off = header_size
    dtb_off = (ramdisk_off + ramdisk_size + page_size - 1) // page_size * page_size
    return {
        "kind": "vendor_boot", "magic": magic, "header_version": version,
        "page_size": page_size, "header_size": header_size,
        "cmdline": cmdline, "name": name,
        "ramdisk_off": ramdisk_off, "ramdisk_size": ramdisk_size,
        "dtb_off": dtb_off, "dtb_size": dtb_size,
    }


def parse(img_path):
    buf = open(img_path, "rb").read()
    magic = buf[:8]
    if magic == MAGIC_BOOT:
        info = parse_boot(buf)
    elif magic == MAGIC_VENDOR:
        info = parse_vendor_boot(buf)
    else:
        raise SystemExit("不认识的镜像 magic: %r" % magic)
    info["buf"] = buf
    return info


# ---------- cpio (newc) ----------

def cpio_entries(data):
    """Yield (name, mode, body_offset, body_len, header_offset) for newc archives."""
    pos = 0
    out = []
    while pos + 110 <= len(data):
        hdr = data[pos:pos + 110]
        if hdr[:6] not in (b"070701", b"070702"):
            break
        try:
            fields = [int(hdr[6 + i * 8:14 + i * 8], 16) for i in range(13)]
        except ValueError:
            break
        mode, uid, gid, nlink, mtime, filesize = fields[1], fields[2], fields[3], fields[4], fields[5], fields[6]
        namesize = fields[11]
        name = data[pos + 110:pos + 110 + namesize - 1].split(b"\0")[0].decode(errors="replace")
        body_off = pos + 110 + namesize
        body_off = (body_off + 3) // 4 * 4
        out.append({"name": name, "mode": mode, "uid": uid, "gid": gid,
                    "filesize": filesize, "body_off": body_off, "header_off": pos})
        pos = body_off + filesize
        pos = (pos + 3) // 4 * 4
        if name == "TRAILER!!!":
            break
    return out


def cpio_rebuild(data, extra):
    """Return new cpio data with `extra` = [(path, blob, mode)] appended before TRAILER."""
    entries = data
    idx = entries.rfind(b"070701")
    # 找到 TRAILER 头
    trailer_off = None
    pos = 0
    while pos + 110 <= len(data):
        hdr = data[pos:pos + 110]
        if hdr[:6] not in (b"070701", b"070702"):
            break
        fields = [int(hdr[6 + i * 8:14 + i * 8], 16) for i in range(13)]
        namesize, filesize = fields[11], fields[6]
        name = data[pos + 110:pos + 110 + namesize - 1].split(b"\0")[0]
        body_off = (pos + 110 + namesize + 3) // 4 * 4
        if name == b"TRAILER!!!":
            trailer_off = pos
            break
        pos = (body_off + filesize + 3) // 4 * 4
    if trailer_off is None:
        raise SystemExit("cpio 里找不到 TRAILER")

    head = data[:trailer_off]
    trailer = data[trailer_off:]

    def entry(name, body, mode, ino):
        name_b = name.encode() + b"\0"
        hdr = b"070701" + b"".join(
            ("%08X" % v).encode() for v in (
                ino, mode, 0, 0, 1, 0, len(body), 0, 0, 0, 0, len(name_b), 0))
        out = hdr + name_b
        out += b"\0" * ((4 - len(out) % 4) % 4)
        out += body
        out += b"\0" * ((4 - len(out) % 4) % 4)
        return out

    parts = [head]
    ino = 300000
    for name, blob, mode in extra:
        parts.append(entry(name, blob, mode, ino))
        ino += 1
    parts.append(trailer)
    return b"".join(parts)


def cpio_replace(data, path, new_body):
    """Rebuild the archive with one entry's body replaced (same name/mode)."""
    entries = []
    pos = 0
    while pos + 110 <= len(data):
        hdr = data[pos:pos + 110]
        if hdr[:6] not in (b"070701", b"070702"):
            break
        fields = [int(hdr[6 + i * 8:14 + i * 8], 16) for i in range(13)]
        mode, namesize, filesize = fields[1], fields[11], fields[6]
        name = data[pos + 110:pos + 110 + namesize - 1].split(b"\0")[0].decode(errors="replace")
        body_off = (pos + 110 + namesize + 3) // 4 * 4
        body = data[body_off:body_off + filesize]
        if name == "TRAILER!!!":
            break
        entries.append([name, mode, body])
        pos = (body_off + filesize + 3) // 4 * 4

    found = False
    for e in entries:
        if e[0] == path.lstrip("/"):
            e[2] = new_body
            found = True
    if not found:
        raise SystemExit("cpio 里没有 %s" % path)

    def enc(name, body, mode, ino):
        name_b = name.encode() + b"\0"
        hdr = b"070701" + b"".join(
            ("%08X" % v).encode() for v in (
                ino, mode, 0, 0, 1, 0, len(body), 0, 0, 0, 0, len(name_b), 0))
        out = hdr + name_b
        out += b"\0" * ((4 - len(out) % 4) % 4)
        out += body
        out += b"\0" * ((4 - len(out) % 4) % 4)
        return out

    parts = [enc(n, b, m, 400000 + i) for i, (n, m, b) in enumerate(entries)]
    parts.append(enc("TRAILER!!!", b"", 0, 999999))
    return b"".join(parts)


def extract_file(data, path):
    pos = 0
    while pos + 110 <= len(data):
        hdr = data[pos:pos + 110]
        if hdr[:6] not in (b"070701", b"070702"):
            break
        fields = [int(hdr[6 + i * 8:14 + i * 8], 16) for i in range(13)]
        mode, namesize, filesize = fields[1], fields[11], fields[6]
        name = data[pos + 110:pos + 110 + namesize - 1].split(b"\0")[0].decode(errors="replace")
        body_off = (pos + 110 + namesize + 3) // 4 * 4
        if name == path.lstrip("/"):
            return data[body_off:body_off + filesize], mode
        if name == "TRAILER!!!":
            break
        pos = (body_off + filesize + 3) // 4 * 4
    raise SystemExit("cpio 里没有 %s" % path)


# ---------- rebuild ----------

def rebuild(info, new_ramdisk_blob, out_path):
    buf = info["buf"]
    if info["kind"] == "boot":
        ramdisk_off = info["ramdisk_off"]
        old_size = info["ramdisk_size"]
        new_size = len(new_ramdisk_blob)
        head = bytearray(buf[:ramdisk_off])
        struct.pack_into("<I", head, 12, new_size)          # ramdisk_size @ offset 12
        tail = buf[ramdisk_off + old_size:]
        out = bytes(head) + new_ramdisk_blob
        # 页对齐尾部
        pad = (PAGE - len(out) % PAGE) % PAGE
        out += b"\0" * pad + tail
    else:
        ramdisk_off = info["ramdisk_off"]
        old_size = info["ramdisk_size"]
        dtb_off = info["dtb_off"]
        dtb_blob = buf[dtb_off:dtb_off + info["dtb_size"]]
        new_size = len(new_ramdisk_blob)
        head = bytearray(buf[:ramdisk_off])
        struct.pack_into("<I", head, 24, new_size)          # vendor_ramdisk_size @ offset 24
        page = info["page_size"]
        out = bytes(head) + new_ramdisk_blob
        pad = (page - len(out) % page) % page
        out += b"\0" * pad + dtb_blob
        pad = (page - len(out) % page) % page
        out += b"\0" * pad
    with open(out_path, "wb") as f:
        f.write(out)
    return new_size


# ---------- commands ----------

def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    cmd = sys.argv[1]
    info = parse(sys.argv[2])

    if cmd == "info":
        for k, v in info.items():
            if k == "buf":
                continue
            if k == "cmdline":
                print("%-16s %s" % (k, v[:60] + ("..." if len(v) > 60 else "")))
            else:
                print("%-16s %s" % (k, v))
        return

    ramdisk = info["buf"][info["ramdisk_off"]:info["ramdisk_off"] + info["ramdisk_size"]]
    print("ramdisk 头部: %s (%d 字节)" % (ramdisk[:2].hex(), len(ramdisk)))
    raw = gzip.decompress(ramdisk) if ramdisk[:2] == b"\x1f\x8b" else ramdisk
    entries = cpio_entries(raw)
    print("cpio 条目: %d" % len(entries))

    if cmd == "list":
        pat = sys.argv[3] if len(sys.argv) > 3 else ""
        for e in entries:
            if pat and pat not in e["name"]:
                continue
            print("  %-40s mode=%o size=%d" % (e["name"], e["mode"], e["filesize"]))
        return

    if cmd == "inject":
        local, target, out_img = sys.argv[3], sys.argv[4], sys.argv[5]
        mode = 0o100644
        if "--mode" in sys.argv:
            mode = int(sys.argv[sys.argv.index("--mode") + 1], 8)
        blob = open(local, "rb").read()
        new_raw = cpio_rebuild(raw, [(target.lstrip("/"), blob, mode)])
        comp = gzip.compress(new_raw, 9)
        new_size = rebuild(info, comp, out_img)
        print("注入 %s (%d 字节) → 新 ramdisk %d 字节 → %s" % (target, len(blob), new_size, out_img))
        check = parse(out_img)
        print("回读: kind=%s ramdisk_size=%d%s" % (
            check["kind"], check["ramdisk_size"],
            (" dtb_size=%d" % check["dtb_size"]) if check["kind"] == "vendor_boot" else ""))
        return

    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
