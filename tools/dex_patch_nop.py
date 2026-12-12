"""保结构的 DEX 方法 NOP 补丁。

把指定方法的指令全部替换为 NOP，最后一条替换为对应类型的 return，
**不改变 insns_size 和 try/catch 结构**，因此 dex 校验一定通过
（可用 `dex2oat --compiler-filter=verify` 验证 rc=0）。

用法:
  python dex_patch_nop.py in.dex 'Lcom/x/Y;' methodName [out.dex]
或（jar）:
  python dex_patch_nop.py in.jar 'Lcom/x/Y;' methodName [out.jar]
"""
import hashlib
import struct
import sys
import zipfile
import zlib

# 返回指令
RETURN_VOID = 0x000E
RETURN_INT = 0x000F
RETURN_OBJECT = 0x0011
RETURN_WIDE = 0x0010
RETURN = 0x0011  # 通用对象返回（return-object v0）

RETURN_TYPES = {
    'V': RETURN_VOID,
    'Z': RETURN_INT, 'B': RETURN_INT, 'S': RETURN_INT, 'C': RETURN_INT, 'I': RETURN_INT,
    'J': RETURN_WIDE, 'F': RETURN_WIDE, 'D': RETURN_WIDE,
}


class Dex:
    def __init__(self, data):
        self.d = data
        self.string_ids_size = struct.unpack_from('<I', data, 56)[0]
        self.string_ids_off = struct.unpack_from('<I', data, 60)[0]
        self.type_ids_size = struct.unpack_from('<I', data, 64)[0]
        self.type_ids_off = struct.unpack_from('<I', data, 68)[0]
        self.proto_ids_size = struct.unpack_from('<I', data, 72)[0]
        self.proto_ids_off = struct.unpack_from('<I', data, 76)[0]
        self.method_ids_size = struct.unpack_from('<I', data, 88)[0]
        self.method_ids_off = struct.unpack_from('<I', data, 92)[0]
        self.class_defs_size = struct.unpack_from('<I', data, 96)[0]
        self.class_defs_off = struct.unpack_from('<I', data, 100)[0]

    def _uleb(self, off):
        val = 0
        shift = 0
        while True:
            b = self.d[off]
            off += 1
            val |= (b & 0x7f) << shift
            if not (b & 0x80):
                break
            shift += 7
        return val, off

    def string(self, idx):
        off = struct.unpack_from('<I', self.d, self.string_ids_off + idx * 4)[0]
        _, p = self._uleb(off)
        end = self.d.index(b'\x00', p)
        return self.d[p:end].decode('utf-8', 'replace')

    def type(self, idx):
        return self.string(struct.unpack_from('<I', self.d, self.type_ids_off + idx * 4)[0])

    def proto_return_type(self, proto_idx):
        base = self.proto_ids_off + proto_idx * 12
        ret_type_idx = struct.unpack_from('<I', self.d, base + 4)[0]
        return self.type(ret_type_idx)

    def method(self, idx):
        base = self.method_ids_off + idx * 8
        class_idx = struct.unpack_from('<H', self.d, base)[0]
        proto_idx = struct.unpack_from('<H', self.d, base + 2)[0]
        name_idx = struct.unpack_from('<I', self.d, base + 4)[0]
        return self.type(class_idx), self.string(name_idx), self.proto_return_type(proto_idx)

    def class_data(self, class_idx):
        cd_off = struct.unpack_from('<I', self.d, self.class_defs_off + class_idx * 32 + 24)[0]
        if cd_off == 0:
            return []
        p = cd_off
        static_fields, p = self._uleb(p)
        instance_fields, p = self._uleb(p)
        direct_methods, p = self._uleb(p)
        virtual_methods, p = self._uleb(p)
        out = []
        for _ in range(static_fields + instance_fields):
            _, p = self._uleb(p)
            _, p = self._uleb(p)
        for count in (direct_methods, virtual_methods):
            midx = 0
            for _ in range(count):
                diff, p = self._uleb(p)
                acc, p = self._uleb(p)
                code_off, p = self._uleb(p)
                midx += diff
                out.append((midx, acc, code_off))
        return out

    def find_class_def(self, descriptor):
        for i in range(self.class_defs_size):
            base = self.class_defs_off + i * 32
            type_idx = struct.unpack_from('<I', self.d, base)[0]
            if self.type(type_idx) == descriptor:
                return i
        return None


def fix_checksums(buf):
    buf[12:32] = hashlib.sha1(bytes(buf[32:])).digest()
    struct.pack_into('<I', buf, 8, zlib.adler32(bytes(buf[12:])) & 0xffffffff)


def patch_dex(buf, descriptor, method_name):
    # buf 必须是 bytearray，就地修改（调用方持有同一个对象）
    dex = Dex(bytes(buf))
    cd = dex.find_class_def(descriptor)
    if cd is None:
        raise SystemExit('类未找到: ' + descriptor)
    for midx, acc, code_off in dex.class_data(cd):
        cls, name, ret = dex.method(midx)
        if name != method_name:
            continue
        if code_off == 0:
            print('  %s 是 abstract/native（无代码），跳过' % name)
            return False
        insns_size = struct.unpack_from('<I', buf, code_off + 12)[0]
        ret_op = RETURN_TYPES.get(ret[0], RETURN)
        for i in range(insns_size):
            struct.pack_into('<H', buf, code_off + 16 + i * 2, 0x0000)
        struct.pack_into('<H', buf, code_off + 16 + (insns_size - 1) * 2, ret_op)
        fix_checksums(buf)
        print('  已 NOP: %s %s 返回类型 %s, insns=%d -> 结构不变' % (cls, name, ret, insns_size))
        return True
    print('  方法未找到:', method_name)
    return False


def main():
    src = sys.argv[1]
    desc = sys.argv[2]
    mname = sys.argv[3]
    dst = sys.argv[4] if len(sys.argv) > 4 else None

    if src.lower().endswith('.dex'):
        data = open(src, 'rb').read()
        buf = bytearray(data)
        ok = patch_dex(buf, desc, mname)
        if ok and dst:
            open(dst, 'wb').write(bytes(buf))
            print('写出', dst)
        return

    # jar
    z = zipfile.ZipFile(src)
    out = dst or (src + '.patched')
    ok = False
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zo:
        for info in z.infolist():
            data = z.read(info.filename)
            if info.filename == 'classes.dex':
                buf = bytearray(data)
                ok = patch_dex(buf, desc, mname)
                data = bytes(buf) if ok else data
            zo.writestr(info, data)
    print('写出', out, '(patched=%s)' % ok)


if __name__ == '__main__':
    main()
