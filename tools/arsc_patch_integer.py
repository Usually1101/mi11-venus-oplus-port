"""把 framework-res.apk 的 integer/config_navBarInteractionMode 改成 2。

ResTable_type 布局：
  header(8) id(1) flags(1) reserved(2) entryCount(4) entriesStart(4) config(64)
  偏移表：从 chunk + header_size 开始，每项 4 字节（相对 entriesStart）
  entry：从 chunk + entriesStart + offset 开始
"""
import struct
import sys
import zipfile

RES_TABLE = 0x0002
RES_TABLE_PACKAGE = 0x0200
RES_TABLE_TYPE = 0x0201

TARGET_RES_ID = 0x010E00BA  # integer/config_navBarInteractionMode
NEW_VALUE = 2


def u8(b, o):
    return b[o]


def u16(b, o):
    return struct.unpack_from('<H', b, o)[0]


def u32(b, o):
    return struct.unpack_from('<I', b, o)[0]


def patch(arsc, res_id, new_value, verbose=True):
    target_type = (res_id >> 16) & 0xFF
    target_entry = res_id & 0xFFFF
    pos = u16(arsc, 2)

    while pos < len(arsc):
        ctype = u16(arsc, pos)
        chdr = u16(arsc, pos + 2)
        csize = u32(arsc, pos + 4)
        if csize == 0:
            break
        if ctype != RES_TABLE_PACKAGE:
            pos += csize
            continue

        off = pos + chdr
        while off < pos + csize:
            st = u16(arsc, off)
            sh = u16(arsc, off + 2)
            ss = u32(arsc, off + 4)
            if ss == 0:
                break
            if st == RES_TABLE_TYPE:
                type_id = u8(arsc, off + 8)
                flags = u8(arsc, off + 9)
                entry_count = u32(arsc, off + 12)
                entries_start = u32(arsc, off + 16)
                cfg_size = u32(arsc, off + 20)
                lang = arsc[off + 24:off + 26]
                country = arsc[off + 26:off + 28]
                default_cfg = (lang == b'\x00\x00' and country == b'\x00\x00' and cfg_size <= 64)
                if type_id == target_type and default_cfg and target_entry < entry_count:
                    table = off + sh
                    if flags & 0x01:  # sparse：每项 (u16 idx, u16 off/4)
                        eoff = None
                        for i in range(entry_count):
                            idx = u16(arsc, table + i * 4)
                            o = u16(arsc, table + i * 4 + 2) * 4
                            if idx == target_entry:
                                eoff = off + entries_start + o
                                break
                    elif flags & 0x02:  # offset16
                        o = u16(arsc, table + target_entry * 2)
                        eoff = None if o == 0xFFFF else off + entries_start + o * 4
                    else:
                        o = u32(arsc, table + target_entry * 4)
                        eoff = None if o == 0xFFFFFFFF else off + entries_start + o
                    if eoff is None:
                        if verbose:
                            print('  entry 未找到')
                        return False
                    esz = u16(arsc, eoff)
                    eflags = u16(arsc, eoff + 2)
                    if eflags & 0x0001:
                        if verbose:
                            print('  complex entry')
                        return False
                    vpos = eoff + esz
                    dtype = u8(arsc, vpos + 3)
                    data = u32(arsc, vpos + 4)
                    if verbose:
                        print('  entry@0x%x size=%d flags=0x%x dtype=0x%02x value=%d'
                              % (eoff, esz, eflags, dtype, data))
                    struct.pack_into('<I', arsc, vpos + 4, new_value)
                    if verbose:
                        print('  -> %d' % new_value)
                    return True
            off += ss
        pos += csize
    return False


def repack(apk_path, out_path, arsc):
    z = zipfile.ZipFile(apk_path)
    with zipfile.ZipFile(out_path, 'w') as zo:
        for info in z.infolist():
            data = z.read(info.filename)
            if info.filename == 'resources.arsc':
                zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                zi.compress_type = zipfile.ZIP_STORED
                zo.writestr(zi, bytes(arsc))
            else:
                zo.writestr(info, data)


def main():
    apk, out = sys.argv[1], sys.argv[2]
    z = zipfile.ZipFile(apk)
    arsc = bytearray(z.read('resources.arsc'))
    print('resources.arsc %d bytes' % len(arsc))
    ok = patch(arsc, TARGET_RES_ID, NEW_VALUE)
    print('patch ok' if ok else 'patch FAILED')
    if ok:
        repack(apk, out, arsc)
        print('written', out)


if __name__ == '__main__':
    main()
