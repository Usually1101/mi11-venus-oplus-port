#!/usr/bin/env python3
"""Patch a single DEX method so it returns immediately (return-void).

Motivation: OPPO's OplusFeatureColorMode keeps calling ColorDisplayService with a
colour mode the device never reports, which kills system_server. Disabling that
one method is the smallest possible change, and it does not require baksmali/smali:
DEX stores each method's bytecode in a code_item whose insns can be replaced by a
single `return-void` (0x000e) without moving anything else.

Usage:
  dex_patch_return.py <classes.dex> <class_descriptor> <method_name> <out.dex>
    e.g. dex_patch_return.py classes.dex 'Lcom/android/server/display/color/OplusFeatureColorMode;' updateColorMode1 out.dex
"""
import struct
import sys

NO_INDEX = 0xFFFFFFFF


class Dex:
    def __init__(self, data):
        self.d = data
        (self.string_ids_size, self.string_ids_off,
         self.type_ids_size, self.type_ids_off,
         self.proto_ids_size, self.proto_ids_off,
         self.field_ids_size, self.field_ids_off,
         self.method_ids_size, self.method_ids_off,
         self.class_defs_size, self.class_defs_off) = struct.unpack_from("<12I", data, 56)

    def string(self, idx):
        off = struct.unpack_from("<I", self.d, self.string_ids_off + idx * 4)[0]
        # uleb128 utf16_size 然后 MUTF-8 串
        p = off
        while self.d[p] & 0x80:
            p += 1
        p += 1
        end = self.d.index(b"\0", p)
        return self.d[p:end].decode("utf-8", "replace")

    def type_name(self, idx):
        str_idx = struct.unpack_from("<I", self.d, self.type_ids_off + idx * 4)[0]
        return self.string(str_idx)

    def method(self, idx):
        class_idx, proto_idx, name_idx = struct.unpack_from("<HHI", self.d, self.method_ids_off + idx * 8)
        return self.type_name(class_idx), self.string(name_idx)

    def read_uleb(self, p):
        result = 0
        shift = 0
        while True:
            b = self.d[p]
            p += 1
            result |= (b & 0x7F) << shift
            if not (b & 0x80):
                break
            shift += 7
        return result, p

    def class_data(self, class_idx):
        """Return (methods, code_offs) for a class_def index."""
        off = struct.unpack_from("<I", self.d, self.class_defs_off + class_idx * 32 + 24)[0]
        if off == 0:
            return []
        p = off
        static_fields, p = self.read_uleb(p)
        instance_fields, p = self.read_uleb(p)
        direct_methods, p = self.read_uleb(p)
        virtual_methods, p = self.read_uleb(p)
        for _ in range(static_fields + instance_fields):
            _, p = self.read_uleb(p)
            _, p = self.read_uleb(p)
        out = []
        for count, is_direct in ((direct_methods, True), (virtual_methods, False)):
            idx = 0
            for _ in range(count):
                diff, p = self.read_uleb(p)
                idx += diff
                access, p = self.read_uleb(p)
                code_off, p = self.read_uleb(p)
                out.append((idx, access, code_off, is_direct))
        return out

    def find_class_def(self, descriptor):
        for i in range(self.class_defs_size):
            class_idx = struct.unpack_from("<I", self.d, self.class_defs_off + i * 32)[0]
            if self.type_name(class_idx) == descriptor:
                return i
        return None


def patch(src, descriptor, method_name, dst):
    data = bytearray(open(src, "rb").read())
    dex = Dex(bytes(data))
    cd = dex.find_class_def(descriptor)
    if cd is None:
        raise SystemExit("找不到类: %s" % descriptor)
    patched = 0
    for midx, access, code_off, is_direct in dex.class_data(cd):
        cls, name = dex.method(midx)
        if name != method_name:
            continue
        if code_off == 0:
            print("方法 %s 没有字节码（abstract/native），跳过" % name)
            continue
        # code_item: registers_size, ins_size, outs_size, tries_size (u16 x4), debug_info_off(u32),
        #            insns_size(u32), insns(u16 * insns_size)
        old_size = struct.unpack_from("<I", data, code_off + 12)[0]
        old_tries = struct.unpack_from("<H", data, code_off + 6)[0]
        struct.pack_into("<H", data, code_off + 6, 0)           # tries_size = 0（否则 try 范围越界）
        struct.pack_into("<I", data, code_off + 12, 1)          # insns_size = 1
        struct.pack_into("<H", data, code_off + 16, 0x000E)     # return-void
        print("已补丁 %s.%s (code_off=0x%x, 原 insns=%d → 1, tries %d → 0)" %
              (descriptor.split('/')[-1], name, code_off, old_size, old_tries))
        patched += 1
    if not patched:
        raise SystemExit("没找到方法 %s" % method_name)

    # 重算 DEX 校验和与 SHA-1 签名
    import hashlib
    data[12:32] = hashlib.sha1(bytes(data[32:])).digest()
    struct.pack_into("<I", data, 8, __import__("zlib").adler32(bytes(data[12:])) & 0xFFFFFFFF)
    open(dst, "wb").write(bytes(data))
    print("输出 %s" % dst)


if __name__ == "__main__":
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    patch(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4])
