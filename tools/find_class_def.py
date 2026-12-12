"""在给定目录树里搜索某个类的 class_def（真正定义，而非引用）。"""
import os
import struct
import sys
import zipfile


def u32(d, o):
    return struct.unpack_from('<I', d, o)[0]


def string_at(d, string_ids_off, idx):
    off = u32(d, string_ids_off + idx * 4)
    p = off
    n = 0
    shift = 0
    while True:
        b = d[p]
        p += 1
        n |= (b & 0x7f) << shift
        if not (b & 0x80):
            break
        shift += 7
    end = d.index(b'\x00', p)
    return d[p:end].decode('utf-8', 'replace')


def defines_class(d, target):
    try:
        if d[:4] != b'dex\n':
            return False
        string_ids_size = u32(d, 56)
        string_ids_off = u32(d, 60)
        type_ids_off = u32(d, 68)
        class_defs_size = u32(d, 96)
        class_defs_off = u32(d, 100)
        if class_defs_size == 0:
            return False
        for i in range(class_defs_size):
            base = class_defs_off + i * 32
            if base + 4 > len(d):
                return False
            type_idx = u32(d, base)
            sidx = u32(d, type_ids_off + type_idx * 4)
            if string_at(d, string_ids_off, sidx) == target:
                return True
    except Exception:
        return False
    return False


def scan(root, target):
    hits = []
    for dp, dn, fn in os.walk(root):
        for n in fn:
            if not n.lower().endswith(('.apk', '.jar')):
                continue
            p = os.path.join(dp, n)
            try:
                z = zipfile.ZipFile(p)
                for e in z.namelist():
                    if e.endswith('.dex'):
                        if defines_class(z.read(e), target):
                            hits.append((p, e))
                            break
                z.close()
            except Exception:
                pass
    return hits


if __name__ == '__main__':
    target = sys.argv[1]
    roots = sys.argv[2:]
    for root in roots:
        if not os.path.isdir(root):
            print('skip', root)
            continue
        hits = scan(root, target)
        print('%s -> %d 处定义' % (root, len(hits)))
        for p, e in hits[:10]:
            print('   %s (%s)' % (p, e))
