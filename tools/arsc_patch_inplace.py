#!/usr/bin/env python3
"""Patch a string inside an APK's resources.arsc *in place*, without rebuilding the zip.

framework-res.apk keeps resources.arsc uncompressed (stored) so the runtime can mmap
it; re-zipping the APK would deflate it and break framework loading. This tool finds
the stored entry's payload and rewrites the bytes directly, leaving the archive
structure (offsets, alignment, compression of every entry) untouched.

Usage:
  arsc_patch_inplace.py <in.apk> <out.apk> <old_value> <new_value>
"""
import struct
import sys
import zipfile


def read_pool(buf, off):
    typ, hsize, size = struct.unpack_from("<HHI", buf, off)
    if typ != 0x0001:
        raise SystemExit("not a string pool at %d" % off)
    count, style_count, flags, strings_start, styles_start = struct.unpack_from("<IIIII", buf, off + 8)
    utf8 = bool(flags & (1 << 8))
    offsets = list(struct.unpack_from("<%dI" % count, buf, off + hsize))
    return {"off": off, "size": size, "count": count, "utf8": utf8,
            "base": off + strings_start, "offsets": offsets}


def decode_at(buf, base, off, utf8):
    p = base + off
    if utf8:
        n = buf[p]
        p += 2 if (n & 0x80) else 1
        m = buf[p]
        if m & 0x80:
            m = ((m & 0x7F) << 8) | buf[p + 1]
            p += 2
        else:
            p += 1
        return buf[p:p + m].decode("utf-8", "replace")
    n = struct.unpack_from("<H", buf, p)[0]
    p += 2
    if n & 0x8000:
        n = ((n & 0x7FFF) << 16) | struct.unpack_from("<H", buf, p)[0]
        p += 2
    return buf[p:p + n * 2].decode("utf-16-le", "replace")


def len_bytes(n):
    if n > 0x7F:
        return bytes([0x80 | (n >> 8), n & 0xFF])
    return bytes([n])


def patch_arsc(arsc, old, new):
    buf = bytearray(arsc)
    hsize = struct.unpack_from("<H", buf, 2)[0]
    pool = read_pool(buf, hsize)
    idx = None
    for i, o in enumerate(pool["offsets"]):
        if decode_at(buf, pool["base"], o, pool["utf8"]) == old:
            idx = i
            break
    if idx is None:
        raise SystemExit("字符串池里没有 %r" % old)
    off = pool["offsets"][idx]
    limit = pool["offsets"][idx + 1] if idx + 1 < len(pool["offsets"]) else pool["size"] - (pool["base"] - pool["off"])
    slot = limit - off
    if pool["utf8"]:
        blob = new.encode("utf-8")
        prefix = len_bytes(len(new)) + len_bytes(len(blob))
    else:
        blob = new.encode("utf-16-le")
        n = len(blob) // 2
        prefix = struct.pack("<H", n)
    if len(prefix) + len(blob) > slot:
        raise SystemExit("新值太长：%d > 槽位 %d" % (len(prefix) + len(blob), slot))
    p = pool["base"] + off
    buf[p:pool["base"] + limit] = b"\0" * slot
    buf[p:p + len(prefix)] = prefix
    buf[p + len(prefix):p + len(prefix) + len(blob)] = blob
    return bytes(buf), idx, slot


def main():
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    src, dst, old, new = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]

    with zipfile.ZipFile(src) as z:
        info = z.getinfo("resources.arsc")
        if info.compress_type != zipfile.ZIP_STORED:
            raise SystemExit("resources.arsc 不是 stored，无法原地补丁")
        data_off = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra or b"")

    with open(src, "rb") as f:
        apk = bytearray(f.read())
    arsc = bytes(apk[data_off:data_off + info.file_size])
    patched, idx, slot = patch_arsc(arsc, old, new)
    apk[data_off:data_off + info.file_size] = patched
    # 重新计算 CRC32 并写回 local header 和 central directory
    import zlib
    crc = zlib.crc32(patched) & 0xFFFFFFFF
    struct.pack_into("<I", apk, info.header_offset + 14, crc)
    # 定位 EOCD → central directory
    eocd = apk.rfind(bytes([0x50, 0x4B, 0x05, 0x06]))
    if eocd < 0:
        raise SystemExit("找不到 EOCD")
    cd_off = struct.unpack_from("<I", apk, eocd + 16)[0]
    p_cd = cd_off
    while p_cd + 46 <= len(apk):
        if bytes(apk[p_cd:p_cd + 4]) != bytes([0x50, 0x4B, 0x01, 0x02]):
            break
        name_len = struct.unpack_from("<H", apk, p_cd + 28)[0]
        extra_len = struct.unpack_from("<H", apk, p_cd + 30)[0]
        cmt_len = struct.unpack_from("<H", apk, p_cd + 32)[0]
        name = bytes(apk[p_cd + 46:p_cd + 46 + name_len])
        if name == b"resources.arsc":
            struct.pack_into("<I", apk, p_cd + 16, crc)
            break
        p_cd += 46 + name_len + extra_len + cmt_len
    with open(dst, "wb") as f:
        f.write(bytes(apk))
    print("原地补丁完成：索引 %d，槽位 %d，%r → %r，CRC=0x%08x，输出 %s" % (idx, slot, old, new, crc, dst))


if __name__ == "__main__":
    main()
