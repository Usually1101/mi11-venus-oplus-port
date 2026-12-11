#!/usr/bin/env python3
"""Patch an integer inside an array resource of a framework APK's resources.arsc.

OPPO's ColorDisplayService rejects `setColorModeInternal(0)` because the device's
`config_availableColorModes` array does not contain mode 0. Rewriting the array
(adding an item) would shift every offset, so instead this rewrites the *first*
item's value in place: the array then contains 0 and the check passes.

Usage:
  arsc_patch_array.py <in.apk> <out.apk> <res_name> <int_value>
"""
import struct
import sys
import zipfile

RES_TABLE_TYPE = 0x0002
RES_TABLE_PACKAGE_TYPE = 0x0200
RES_TABLE_TYPE_TYPE = 0x0201
RES_STRING_POOL_TYPE = 0x0001
FLAG_COMPLEX = 0x0001
TYPE_INT_DEC = 0x10


def read_pool(buf, off):
    typ, hsize, size = struct.unpack_from("<HHI", buf, off)
    if typ != RES_STRING_POOL_TYPE:
        raise SystemExit("no string pool at %d" % off)
    count, style, flags, sstart, ststart = struct.unpack_from("<IIIII", buf, off + 8)
    utf8 = bool(flags & (1 << 8))
    offs = struct.unpack_from("<%dI" % count, buf, off + hsize)
    base = off + sstart
    out = []
    for o in offs:
        p = base + o
        if utf8:
            n = buf[p]; p += 2 if (n & 0x80) else 1
            m = buf[p]
            if m & 0x80:
                m = ((m & 0x7F) << 8) | buf[p + 1]; p += 2
            else:
                p += 1
            out.append(buf[p:p + m].decode("utf-8", "replace"))
        else:
            n = struct.unpack_from("<H", buf, p)[0]; p += 2
            out.append(buf[p:p + n * 2].decode("utf-16-le", "replace"))
    return out, off + size


def find_array_entry(data, want_key):
    """Return (entry_abs_offset, map_count, first_map_offset) for an array resource."""
    hsize = struct.unpack_from("<H", data, 2)[0]
    _, _, s = struct.unpack_from("<HHI", data, hsize)
    off = hsize + s
    while off + 8 <= len(data):
        t, h, size = struct.unpack_from("<HHI", data, off)
        if size <= 0:
            break
        if t == RES_TABLE_PACKAGE_TYPE:
            key_off = off + struct.unpack_from("<I", data, off + 276)[0]
            key_strings, key_end = read_pool(data, key_off)
            sub = key_end
            while sub + 8 <= off + size:
                st, sh, ss = struct.unpack_from("<HHI", data, sub)
                if ss <= 0 or st == 0:
                    break
                if st == RES_TABLE_TYPE_TYPE:
                    flags = data[sub + 9]
                    entry_count = struct.unpack_from("<I", data, sub + 12)[0]
                    entries_start = struct.unpack_from("<I", data, sub + 16)[0]
                    if flags & 0x01:
                        offs = [o * 4 if o != 0xFFFF else 0xFFFFFFFF
                                for o in struct.unpack_from("<%dH" % entry_count, data, sub + sh)]
                    else:
                        offs = list(struct.unpack_from("<%dI" % entry_count, data, sub + sh))
                    for eo in offs:
                        if eo == 0xFFFFFFFF:
                            continue
                        epos = sub + entries_start + eo
                        if epos + 8 > len(data):
                            continue
                        esize, eflags, ekey = struct.unpack_from("<HHI", data, epos)
                        if ekey >= len(key_strings):
                            continue
                        if key_strings[ekey] != want_key:
                            continue
                        if not (eflags & FLAG_COMPLEX):
                            raise SystemExit("资源不是数组/复杂类型")
                        # ResTable_map_entry: header(8) + parent(4) + count(4)
                        count = struct.unpack_from("<I", data, epos + 12)[0]
                        first_map = epos + esize
                        return epos, count, first_map
                sub += ss
        off += size
    raise SystemExit("找不到资源: %s" % want_key)


def main():
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    src, dst, res_name, value = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4], 0)

    with zipfile.ZipFile(src) as z:
        info = z.getinfo("resources.arsc")
        if info.compress_type != zipfile.ZIP_STORED:
            raise SystemExit("resources.arsc 不是 stored，无法原地补丁")
        data_off = info.header_offset + 30 + len(info.filename.encode()) + len(info.extra or b"")

    apk = bytearray(open(src, "rb").read())
    arsc = bytes(apk[data_off:data_off + info.file_size])

    epos, count, first_map = find_array_entry(arsc, res_name)
    print("找到 %s：entry@%d，数组项数=%d，首项@%d" % (res_name, epos, count, first_map))

    # ResTable_map: name(4) + Res_value{ size(2) res0(1) type(1) data(4) }
    vsize, res0, dtype, dval = struct.unpack_from("<HBBI", arsc, first_map + 4)
    print("原首项: type=0x%02x data=0x%08x" % (dtype, dval))

    apk[data_off + first_map + 4:data_off + first_map + 12] = struct.pack(
        "<HBBI", 8, 0, TYPE_INT_DEC, value & 0xFFFFFFFF)

    # 重算 CRC
    import zlib
    patched = bytes(apk[data_off:data_off + info.file_size])
    crc = zlib.crc32(patched) & 0xFFFFFFFF
    struct.pack_into("<I", apk, info.header_offset + 14, crc)
    eocd = apk.rfind(bytes([0x50, 0x4B, 0x05, 0x06]))
    cd = struct.unpack_from("<I", apk, eocd + 16)[0]
    p = cd
    while p + 46 <= len(apk):
        if bytes(apk[p:p + 4]) != bytes([0x50, 0x4B, 0x01, 0x02]):
            break
        nl, el, cl = struct.unpack_from("<HHH", apk, p + 28)
        name = bytes(apk[p + 46:p + 46 + nl])
        if name == b"resources.arsc":
            struct.pack_into("<I", apk, p + 16, crc)
            break
        p += 46 + nl + el + cl

    open(dst, "wb").write(bytes(apk))
    print("已把 %s 的首项改为 %d（CRC=0x%08x）→ %s" % (res_name, value, crc, dst))


if __name__ == "__main__":
    main()
