"""彻底跳过 OPPO 的 arsc 检查。

背景：OPPO 在 ParsingPackageUtils.parseBaseApk 里写了：
    if-eqz v13, +0x21     ; 38 0d 21 00    containsAllocatedTable()==false 时跳到 0xb6
    const-string "Targeting R+ ... resources.arsc ..."
    ...报错返回（-124）
逻辑写反了，导致 arsc 正常的包反而被拒；但 OPPO 自己的部分 APK 确实用压缩 arsc，
所以正确做法是【无条件跳过】这段检查，行为等价于"永不报这个错"。

补丁：把 4 字节 `38 0d 21 00` 改成 `28 21 00 00`
      -> `goto +0x21` (0x28, 10t) + 2 个 nop

用法：python patch_arsc_check.py services.jar out.jar
"""
import hashlib
import struct
import sys
import zipfile
import zlib

MSG = b'Targeting R+ (version 30 and above) requires the resources.arsc'
PATTERN = bytes.fromhex('380d2100') + bytes.fromhex('1a0d')   # if-eqz v13,+0x21 ; const-string v13,...


def fix_checksums(buf):
    buf[12:32] = hashlib.sha1(bytes(buf[32:])).digest()
    struct.pack_into('<I', buf, 8, zlib.adler32(bytes(buf[12:])) & 0xFFFFFFFF)


def patch(dex_bytes):
    if MSG not in dex_bytes:
        return None
    off = dex_bytes.find(PATTERN)
    if off < 0:
        raise SystemExit('没找到目标指令序列')
    buf = bytearray(dex_bytes)
    assert buf[off] == 0x38, '首个字节不是 if-eqz'
    # goto +0x21 ; nop ; nop
    buf[off + 0] = 0x28
    buf[off + 1] = 0x21
    buf[off + 2] = 0x00
    buf[off + 3] = 0x00
    fix_checksums(buf)
    print('  已改为 goto +0x21（dex 偏移 0x%x）—— 无条件跳过 arsc 检查' % off)
    return bytes(buf)


def main():
    src, dst = sys.argv[1], sys.argv[2]
    z = zipfile.ZipFile(src)
    patched = 0
    with zipfile.ZipFile(dst, 'w', zipfile.ZIP_DEFLATED) as zo:
        for info in z.infolist():
            data = z.read(info.filename)
            if info.filename.endswith('.dex'):
                new = patch(data)
                if new is not None:
                    print('处理', info.filename)
                    data = new
                    patched += 1
            zo.writestr(info, data)
    if not patched:
        raise SystemExit('没有任何 dex 需要修改')
    print('写出', dst)


if __name__ == '__main__':
    main()
