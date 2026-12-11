#!/usr/bin/env python3
"""Minimal Android resources.arsc reader.

Reads an APK's resources.arsc and resolves named resources to their values,
which is what you need when a framework config points at a package name
(e.g. config_servicesExtensionPackage) and you have no aapt at hand.

Usage:
  arsc_strings.py get  <apk> <res_name>
  arsc_strings.py grep <apk> <substring>
  arsc_strings.py list <apk> [type_name]
"""
import struct
import sys
import zipfile

RES_STRING_POOL_TYPE = 0x0001
RES_TABLE_TYPE = 0x0002
RES_TABLE_PACKAGE_TYPE = 0x0200
RES_TABLE_TYPE_TYPE = 0x0201
RES_TABLE_TYPE_SPEC_TYPE = 0x0202

TYPE_STRING = 0x03

# Res_value 的 data 指向全局字符串池时的几种 dataType
STRING_DATATYPES = {0x03}


def read_string_pool(buf, off):
    """Return (strings, pool_end). String pool chunks are self-describing."""
    typ, hsize, size = struct.unpack_from("<HHI", buf, off)
    if typ != RES_STRING_POOL_TYPE:
        raise ValueError("not a string pool at %d (type=0x%04x)" % (off, typ))
    string_count, style_count, flags, strings_start, styles_start = struct.unpack_from("<IIIII", buf, off + 8)
    utf8 = bool(flags & (1 << 8))
    offsets = struct.unpack_from("<%dI" % string_count, buf, off + hsize)
    base = off + strings_start
    strings = []
    for o in offsets:
        p = base + o
        if utf8:
            # utf16 length (1-2 bytes), then utf8 length (1-2 bytes), then data
            n = buf[p]
            p += 2 if (n & 0x80) else 1
            m = buf[p]
            if m & 0x80:
                m = ((m & 0x7F) << 8) | buf[p + 1]
                p += 2
            else:
                p += 1
            strings.append(buf[p:p + m].decode("utf-8", "replace"))
        else:
            n = struct.unpack_from("<H", buf, p)[0]
            p += 2
            if n & 0x8000:
                n = ((n & 0x7FFF) << 16) | struct.unpack_from("<H", buf, p)[0]
                p += 2
            strings.append(buf[p:p + n * 2].decode("utf-16-le", "replace"))
    return strings, off + size


def parse_apk(apk_path):
    with zipfile.ZipFile(apk_path) as z:
        data = z.read("resources.arsc")
    typ, hsize, size = struct.unpack_from("<HHI", data, 0)
    if typ != RES_TABLE_TYPE:
        raise ValueError("not a resource table")
    pkg_count = struct.unpack_from("<I", data, 8)[0]
    global_strings, _ = read_string_pool(data, hsize)

    off = hsize
    # 跳过全局字符串池块
    t, h, s = struct.unpack_from("<HHI", data, off)
    if t == RES_STRING_POOL_TYPE:
        off += s
    elif t == 0x0202 or t == 0x0201:
        pass

    entries = []   # (res_name, type_name, config_index, value_str_or_hex)
    while off + 8 <= len(data):
        t, h, s = struct.unpack_from("<HHI", data, off)
        if s <= 0:
            break
        if t == RES_TABLE_PACKAGE_TYPE:
            # ResTable_package: id@8 name[128]@12 typeStrings@140 keyStrings@148
            # name 是 128 个 UTF-16 字符（256 字节，12..268）
            typestr_off = off + struct.unpack_from("<I", data, off + 268)[0]
            key_off = off + struct.unpack_from("<I", data, off + 276)[0]
            type_strings, _ = read_string_pool(data, typestr_off)
            key_strings, key_end = read_string_pool(data, key_off)
            sub = key_end
            while sub + 8 <= off + s:
                st, sh, ss = struct.unpack_from("<HHI", data, sub)
                if ss <= 0 or st == 0:
                    break
                if st == RES_TABLE_TYPE_TYPE:
                    type_id = data[sub + 8]
                    flags = data[sub + 9]
                    entry_count = struct.unpack_from("<I", data, sub + 12)[0]
                    entries_start = struct.unpack_from("<I", data, sub + 16)[0]
                    # config 大小
                    cfg_size = struct.unpack_from("<I", data, sub + 20)[0]
                    if flags & 0x01:   # FLAG_OFFSET16
                        offsets = [o * 4 if o != 0xFFFF else 0xFFFFFFFF
                                   for o in struct.unpack_from("<%dH" % entry_count, data, sub + sh)]
                    else:
                        offsets = struct.unpack_from("<%dI" % entry_count, data, sub + sh)
                    type_name = type_strings[type_id - 1] if type_id - 1 < len(type_strings) else "?"
                    for i, eo in enumerate(offsets):
                        if eo == 0xFFFFFFFF:
                            continue
                        epos = sub + entries_start + eo
                        if epos + 8 > len(data):
                            continue
                        try:
                            esize, eflags, ekey = struct.unpack_from("<HHI", data, epos)
                        except struct.error:
                            continue
                        key_name = key_strings[ekey] if ekey < len(key_strings) else "?"
                        vpos = epos + esize
                        if vpos + 8 > len(data):
                            continue
                        try:
                            vsize, res0, dtype, vdata = struct.unpack_from("<HBBI", data, vpos)
                        except struct.error:
                            continue
                        if dtype in STRING_DATATYPES and vdata < len(global_strings):
                            val = global_strings[vdata]
                        else:
                            val = "0x%08x" % vdata
                        entries.append((key_name, type_name, i, val))
                if st == RES_TABLE_TYPE_SPEC_TYPE:
                    pass
                sub += ss
        off += s
    return entries


def main():
    if len(sys.argv) < 4:
        raise SystemExit(__doc__)
    cmd, apk, arg = sys.argv[1], sys.argv[2], sys.argv[3]
    entries = parse_apk(apk)
    if cmd == "get":
        hits = [e for e in entries if e[0] == arg]
        if not hits:
            print("未找到资源: %s" % arg)
            return
        for name, typ, idx, val in hits:
            print("%-40s type=%-12s config#%-3d = %s" % (name, typ, idx, val))
    elif cmd == "grep":
        hits = [e for e in entries if arg.lower() in str(e[3]).lower()]
        print("匹配 %d 条" % len(hits))
        for name, typ, idx, val in hits[:40]:
            print("%-45s = %s" % (name, val))
    elif cmd == "list":
        seen = {}
        for name, typ, idx, val in entries:
            seen[typ] = seen.get(typ, 0) + 1
        print(seen)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
