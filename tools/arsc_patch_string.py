#!/usr/bin/env python3
"""Patch a string inside an APK's resources.arsc global string pool.

Only safe when the new value is not longer than the old one: the string stays in
its own slot, we rewrite the length prefix and zero-fill the rest, so every other
string's offset remains valid and no chunk size changes.

Usage:
  arsc_patch_string.py <in.apk> <out.apk> <old_value> <new_value>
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
    return {
        "off": off, "size": size, "hsize": hsize, "count": count,
        "utf8": utf8, "base": off + strings_start, "offsets": offsets,
    }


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
        return buf[p:p + m].decode("utf-8", "replace"), p, m, 0
    n = struct.unpack_from("<H", buf, p)[0]
    p += 2
    if n & 0x8000:
        n = ((n & 0x7FFF) << 16) | struct.unpack_from("<H", buf, p)[0]
        p += 2
    return buf[p:p + n * 2].decode("utf-16-le", "replace"), p, n, 2


def main():
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    src, dst, old, new = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]

    with zipfile.ZipFile(src) as z:
        arsc = z.read("resources.arsc")
        infos = z.infolist()
        blobs = {i.filename: z.read(i.filename) for i in infos if i.filename != "resources.arsc"}

    buf = bytearray(arsc)
    # 表头之后是全局字符串池
    hsize = struct.unpack_from("<H", buf, 2)[0]
    pool = read_pool(buf, hsize)

    target_idx = None
    for i, o in enumerate(pool["offsets"]):
        s, _, _, _ = decode_at(buf, pool["base"], o, pool["utf8"])
        if s == old:
            target_idx = i
            break
    if target_idx is None:
        raise SystemExit("字符串池里没有 %r" % old)

    off = pool["offsets"][target_idx]
    # 该字符串可用的最大长度 = 下一个字符串的起点（或池末尾）
    if target_idx + 1 < len(pool["offsets"]):
        limit = pool["offsets"][target_idx + 1]
    else:
        limit = pool["size"] - (pool["base"] - pool["off"])
    slot = limit - off

    def len_bytes(n):
        """UTF-8 池里每个字符串有两个长度：utf16 字符数 + utf8 字节数。"""
        if n > 0x7F:
            return bytes([0x80 | (n >> 8), n & 0xFF])
        return bytes([n])

    if pool["utf8"]:
        blob = new.encode("utf-8")
        prefix = len_bytes(len(new)) + len_bytes(len(blob))
    else:
        blob = new.encode("utf-16-le")
        n = len(blob) // 2
        prefix = struct.pack("<H", 0x8000 | (n >> 16)) + struct.pack("<H", n & 0xFFFF) if n > 0x7FFF else struct.pack("<H", n)
    need = len(prefix) + len(blob)
    if need > slot:
        raise SystemExit("新值太长：需要 %d 字节，槽位只有 %d 字节" % (need, slot))

    p = pool["base"] + off
    buf[p:pool["base"] + limit] = b"\0" * slot          # 清空整个槽位
    buf[p:p + len(prefix)] = prefix
    p += len(prefix)
    buf[p:p + len(blob)] = blob

    # 回写 APK：resources.arsc 与其余条目一起重新打包
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for info in infos:
            if info.filename == "resources.arsc":
                z.writestr("resources.arsc", bytes(buf))
            else:
                z.writestr(info, blobs[info.filename])
    print("已把 %r 改为 %r（池索引 %d，槽位 %d 字节）→ %s" % (old, new, target_idx, slot, dst))


if __name__ == "__main__":
    main()
