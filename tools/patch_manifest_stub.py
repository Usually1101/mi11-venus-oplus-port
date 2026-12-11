#!/usr/bin/env python3
"""Turn any existing APK into a `com.android.modulemetadata` stub by patching its
binary manifest's string pool and attribute indices (no structural changes).

Why: generating AXML from scratch is fragile, but appending strings to a pool and
repointing two attributes is mechanical. Every element/attribute chunk keeps its
layout, so Android's parser stays happy.

Usage:
  patch_manifest_stub.py <src.apk> <out.apk> [--package com.android.modulemetadata]
"""
import argparse
import hashlib
import base64
import os
import struct
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_stub_apk as S  # reuse v1 signing

RES_STRING_POOL_TYPE = 0x0001
RES_XML_TYPE = 0x0003
RES_XML_START_ELEMENT_TYPE = 0x0102
RES_XML_RESOURCE_MAP_TYPE = 0x0180

MODULE_KEY = "android.content.pm.MODULE_METADATA"


def decode_len(d, p):
    n = d[p]
    if n & 0x80:
        return ((n & 0x7F) << 8) | d[p + 1], p + 2
    return n, p + 1


def pool_strings(d):
    t, h, s = struct.unpack_from("<HHI", d, 8)
    cnt, style, flags, sstart, ststart = struct.unpack_from("<IIIII", d, 16)
    utf8 = bool(flags & (1 << 8))
    offs = struct.unpack_from("<%dI" % cnt, d, 8 + h)
    base = 8 + sstart
    out = []
    for o in offs:
        p = base + o
        if utf8:
            n16, p = decode_len(d, p)
            n8, p = decode_len(d, p)
            out.append(d[p:p + n8].decode("utf-8", "replace"))
        else:
            n, p = decode_len(d, p)
            out.append(d[p:p + n * 2].decode("utf-16-le", "replace"))
    return out, (8, h, s, cnt, flags, sstart, base, offs)


def build_pool(strings, utf8=True):
    offsets = []
    data = bytearray()
    for s in strings:
        offsets.append(len(data))
        b = s.encode("utf-8")
        ln = len(s)
        data += (bytes([0x80 | (ln >> 8), ln & 0xFF]) if ln > 0x7F else bytes([ln]))
        m = len(b)
        data += (bytes([0x80 | (m >> 8), m & 0xFF]) if m > 0x7F else bytes([m]))
        data += b
        while len(data) % 4:
            data += b"\0"
    while len(data) % 4:
        data += b"\0"
    header_size = 28
    strings_start = header_size + 4 * len(strings)
    size = strings_start + len(data)
    out = struct.pack("<HHI", RES_STRING_POOL_TYPE, header_size, size)
    out += struct.pack("<IIIII", len(strings), 0, 1 << 8, strings_start, 0)
    for o in offsets:
        out += struct.pack("<I", o)
    out += bytes(data)
    return out


def walk(d):
    """Yield (chunk_type, start, size, header_size) for top-level XML sub-chunks."""
    t, h, s = struct.unpack_from("<HHI", d, 0)
    off = 8
    while off + 8 <= len(d):
        ct, ch, cs = struct.unpack_from("<HHI", d, off)
        yield ct, off, cs, ch
        if cs <= 0:
            break
        off += cs


def find_attr(d, elem_off, name_idx):
    ns, name = struct.unpack_from("<II", d, elem_off + 16)
    ast, asz, acnt = struct.unpack_from("<HHH", d, elem_off + 24)
    for i in range(acnt):
        b = elem_off + 16 + ast + i * asz
        ans, aname, raw = struct.unpack_from("<III", d, b)
        if aname == name_idx:
            return b
    return None


def patch(src_apk, out_apk, package):
    with zipfile.ZipFile(src_apk) as z:
        items = [(i, z.read(i.filename)) for i in z.infolist()]
    manifest = bytearray(next(d for i, d in items if i.filename == "AndroidManifest.xml"))

    strings, meta = pool_strings(manifest)
    header_size, pool_size, xml_size = meta[1], meta[2], meta[3]
    table_size = struct.unpack_from("<I", manifest, 4)[0]

    # 找到 <manifest> 与 <application>/<meta-data>
    manifest_off = app_off = meta_off = None
    for ct, off, cs, ch in walk(manifest):
        if ct == RES_XML_START_ELEMENT_TYPE:
            name_idx = struct.unpack_from("<I", manifest, off + 20)[0]
            nm = strings[name_idx] if name_idx < len(strings) else ""
            if nm == "manifest" and manifest_off is None:
                manifest_off = off
            elif nm == "application" and app_off is None:
                app_off = off
            elif nm == "meta-data" and meta_off is None:
                meta_off = off
    if manifest_off is None or meta_off is None:
        raise SystemExit("源 APK 的 manifest 里没有 meta-data，换一个源")

    # 追加两个字符串
    new_strings = strings + [package, MODULE_KEY]
    pkg_idx = len(strings)
    key_idx = len(strings) + 1

    new_pool = build_pool(new_strings)
    delta = len(new_pool) - pool_size

    # 重排：XML 头 + 新池 + 其余块（位置整体后移 delta）
    rest_start = 8 + pool_size
    rest = bytes(manifest[rest_start:])

    # 在新坐标下定位属性
    def shift(x):
        return x + delta

    manifest_elem = shift(manifest_off)
    meta_elem = shift(meta_off)

    out = bytearray(new_pool)   # 暂时缺 XML 头，稍后拼
    body = bytearray(rest)

    def find_attr_local(elem_rel, name_idx_local):
        # elem_rel 是相对 body 起点的元素偏移
        ns, name = struct.unpack_from("<II", body, elem_rel + 16)
        ast, asz, acnt = struct.unpack_from("<HHH", body, elem_rel + 24)
        for i in range(acnt):
            b = elem_rel + 16 + ast + i * asz
            ans, aname, raw = struct.unpack_from("<III", body, b)
            if aname == name_idx_local:
                return b
        return None

    pkg_name_idx = strings.index("package") if "package" in strings else None
    if pkg_name_idx is None:
        raise SystemExit("manifest 里找不到 package 属性名")
    key_name_idx = strings.index("name") if "name" in strings else None
    if key_name_idx is None:
        raise SystemExit("manifest 里找不到 name 属性名")

    pkg_attr = find_attr_local(manifest_elem - 8 - pool_size, pkg_name_idx)
    if pkg_attr is None:
        raise SystemExit("找不到 package 属性的位置")
    struct.pack_into("<I", body, pkg_attr + 8, pkg_idx)      # rawValue
    struct.pack_into("<I", body, pkg_attr + 16, pkg_idx)     # typedValue.data

    key_attr = find_attr_local(meta_elem - 8 - pool_size, key_name_idx)
    if key_attr is None:
        raise SystemExit("找不到 meta-data 的 name 属性")
    struct.pack_into("<I", body, key_attr + 8, key_idx)
    struct.pack_into("<I", body, key_attr + 16, key_idx)

    new_size = 8 + len(new_pool) + len(body)
    header = struct.pack("<HHI", RES_XML_TYPE, 8, new_size)
    manifest = header + new_pool + bytes(body)

    tmp = out_apk + ".unsigned"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for info, data in items:
            if info.filename == "AndroidManifest.xml":
                z.writestr(zipfile.ZipInfo("AndroidManifest.xml"), manifest)
            elif not info.filename.startswith("META-INF/"):
                z.writestr(info, data)
    S.v1_sign(tmp, out_apk)
    os.remove(tmp)
    print("已生成 %s（package=%s, meta-data key=%s, 原 %d 字节 → %d 字节）" %
          (out_apk, package, MODULE_KEY, len(manifest) - delta, len(manifest)))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--package", default="com.android.modulemetadata")
    a = ap.parse_args()
    patch(a.src, a.out, a.package)
