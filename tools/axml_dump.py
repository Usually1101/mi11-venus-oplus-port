#!/usr/bin/env python3
"""Dump a binary AndroidManifest.xml (AXML) so generated manifests can be verified."""
import struct
import sys
import zipfile

RES_STRING_POOL_TYPE = 0x0001
RES_XML_TYPE = 0x0003
RES_XML_START_ELEMENT_TYPE = 0x0102
RES_XML_END_ELEMENT_TYPE = 0x0103
RES_XML_RESOURCE_MAP_TYPE = 0x0180
RES_XML_START_NAMESPACE_TYPE = 0x0100
RES_XML_END_NAMESPACE_TYPE = 0x0101

TYPE_NAMES = {0x00: "null", 0x01: "ref", 0x02: "attr", 0x03: "string", 0x10: "int",
              0x11: "hex", 0x12: "bool", 0x04: "float", 0x05: "dim", 0x06: "frac"}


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
            n = buf[p]
            p += 2 if (n & 0x80) else 1
            m = buf[p]
            if m & 0x80:
                m = ((m & 0x7F) << 8) | buf[p + 1]
                p += 2
            else:
                p += 1
            out.append(buf[p:p + m].decode("utf-8", "replace"))
        else:
            n = struct.unpack_from("<H", buf, p)[0]
            p += 2
            out.append(buf[p:p + n * 2].decode("utf-16-le", "replace"))
    return out, off + size


def dump(data):
    typ, hsize, size = struct.unpack_from("<HHI", data, 0)
    if typ != RES_XML_TYPE:
        raise SystemExit("not AXML (type=0x%04x)" % typ)
    strings, off = read_pool(data, 8)
    depth = 0
    while off + 8 <= len(data):
        t, h, s = struct.unpack_from("<HHI", data, off)
        if s <= 0:
            break
        if t == RES_XML_START_NAMESPACE_TYPE:
            prefix = struct.unpack_from("<I", data, off + 16)[0]
            uri = struct.unpack_from("<I", data, off + 20)[0]
            print("%sxmlns:%s=%s" % ("  " * depth, strings[prefix], strings[uri]))
        elif t == RES_XML_END_NAMESPACE_TYPE:
            pass
        elif t == RES_XML_START_ELEMENT_TYPE:
            ns, name = struct.unpack_from("<II", data, off + 16)
            attr_start, attr_size, attr_count = struct.unpack_from("<HHH", data, off + 24)
            attrs = []
            base = off + 16 + attr_start
            for i in range(attr_count):
                ans, aname, raw = struct.unpack_from("<III", data, base + i * attr_size)
                vsize, res0, dtype, vdata = struct.unpack_from("<HBBI", data, base + i * attr_size + 12)
                nm = strings[aname]
                if dtype == 0x03:
                    val = strings[vdata]
                elif dtype == 0x12:
                    val = "true" if vdata else "false"
                elif dtype == 0x01:
                    val = "0x%08x" % vdata
                else:
                    val = str(vdata)
                attrs.append("%s%s=%s" % ("" if ans == 0xFFFFFFFF else "android:", nm, val))
            print("%s<%s %s>" % ("  " * depth, strings[name], " ".join(attrs)))
            depth += 1
        elif t == RES_XML_END_ELEMENT_TYPE:
            depth -= 1
            name = struct.unpack_from("<I", data, off + 20)[0]
            print("%s</%s>" % ("  " * max(depth, 0), strings[name]))
        off += s


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    path = sys.argv[1]
    if path.endswith(".apk"):
        data = zipfile.ZipFile(path).read("AndroidManifest.xml")
    else:
        data = open(path, "rb").read()
    dump(data)


if __name__ == "__main__":
    main()
