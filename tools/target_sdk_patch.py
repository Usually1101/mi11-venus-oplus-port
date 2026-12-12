"""修改 APK AndroidManifest.xml 的 targetSdkVersion（二进制 AXML）。

正确做法：
  1. 读 RES_XML_RESOURCE_MAP (0x0180)，它把"字符串池索引 -> 资源ID"映射起来
  2. 找到资源 id 0x01010270 (targetSdkVersion) 对应的字符串池索引 i
  3. 遍历 RES_XML_START_ELEMENT (0x0102)，若某 attribute 的 name 字段 == i，
     就把它的 TypedValue.data（int）改成目标值

用法: python target_sdk_patch.py in.apk out.apk [newSdk]
"""
import struct
import sys
import zipfile

RES_STRING_POOL = 0x0001
RES_XML = 0x0003
RES_XML_RESOURCE_MAP = 0x0180
RES_XML_START_ELEMENT = 0x0102

ATTR_TARGET_SDK = 0x01010270
TYPE_INT = 0x10


def u16(b, o):
    return struct.unpack_from('<H', b, o)[0]


def u32(b, o):
    return struct.unpack_from('<I', b, o)[0]


def find_attr_index(data):
    """返回 targetSdkVersion 在字符串池中的索引（通过 resource map）"""
    pos = 8  # 跳过 XML 文件头
    total = u32(data, 4)
    while pos < total:
        ctype = u16(data, pos)
        hsize = u16(data, pos + 2)
        size = u32(data, pos + 4)
        if size == 0:
            break
        if ctype == RES_XML_RESOURCE_MAP:
            n = (size - hsize) // 4
            for k in range(n):
                if u32(data, pos + hsize + k * 4) == ATTR_TARGET_SDK:
                    return k
        pos += size
    return None


def patch(data, attr_index, new_sdk):
    pos = 8
    total = u32(data, 4)
    count = 0
    while pos < total:
        ctype = u16(data, pos)
        hsize = u16(data, pos + 2)
        size = u32(data, pos + 4)
        if size == 0:
            break
        if ctype == RES_XML_START_ELEMENT:
            # ResXMLTree_attrExt 紧跟 node 头（hsize 是 node 头大小，通常 16）
            ext = pos + hsize
            attr_start = u16(data, ext + 8)
            attr_size = u16(data, ext + 10)
            attr_count = u16(data, ext + 12)
            base = ext + attr_start
            for i in range(attr_count):
                a = base + i * attr_size
                name_idx = u32(data, a + 4)
                if name_idx == attr_index:
                    tv = a + 12  # ns(4)+name(4)+rawValue(4)
                    tsize = u16(data, tv)
                    dtype = data[tv + 3]
                    old = u32(data, tv + 4)
                    if tsize == 8 and dtype == TYPE_INT:
                        struct.pack_into('<I', data, tv + 4, new_sdk)
                        print('  targetSdkVersion %d -> %d' % (old, new_sdk))
                        count += 1
        pos += size
    return count


def main():
    src, dst = sys.argv[1], sys.argv[2]
    new_sdk = int(sys.argv[3]) if len(sys.argv) > 3 else 29
    z = zipfile.ZipFile(src)
    attr_index = None
    out_entries = []
    for info in z.infolist():
        data = z.read(info.filename)
        if info.filename == 'AndroidManifest.xml':
            buf = bytearray(data)
            attr_index = find_attr_index(buf)
            print('targetSdkVersion 字符串索引:', attr_index)
            if attr_index is None:
                raise SystemExit('resource map 里没有 targetSdkVersion')
            n = patch(buf, attr_index, new_sdk)
            print('已修改属性数:', n)
            if n == 0:
                raise SystemExit('没有找到 uses-sdk 的 targetSdkVersion 属性')
            data = bytes(buf)
        out_entries.append((info, data))
    with zipfile.ZipFile(dst, 'w') as zo:
        for info, data in out_entries:
            zo.writestr(info, data)
    print('写出', dst)


if __name__ == '__main__':
    main()
