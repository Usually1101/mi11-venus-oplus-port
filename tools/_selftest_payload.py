"""Self-test for payload_dump.py: build a synthetic OTA payload, then dump it."""
import bz2
import os
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = os.path.join(HERE, "_selftest")
BS = 4096


def varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def tag(field, wtype):
    return varint((field << 3) | wtype)


def ld(field, payload):
    return tag(field, 2) + varint(len(payload)) + payload


def vint(field, value):
    return tag(field, 0) + varint(value)


def extent(start, num):
    return vint(1, start) + vint(2, num)


def make_payload():
    data = bytearray()

    def add(blob):
        off = len(data)
        data.extend(blob)
        return off

    # system: block0 = 'A'*4096 (REPLACE), block1 = zeros (ZERO)
    off_a = add(b"A" * BS)
    op_a = vint(1, 0) + vint(2, off_a) + vint(3, BS) + ld(6, extent(0, 1))
    op_z = vint(1, 6) + ld(6, extent(1, 1))

    # product: block0 = bz2('B'*4096)
    comp = bz2.compress(b"B" * BS)
    off_b = add(comp)
    op_b = vint(1, 1) + vint(2, off_b) + vint(3, len(comp)) + ld(6, extent(0, 1))

    def partition(name, size, ops):
        body = ld(1, name.encode()) + ld(7, vint(1, size))
        for op in ops:
            body += ld(8, op)
        return body

    man = vint(3, BS) + ld(13, partition("system", 2 * BS, [op_a, op_z])) \
        + ld(13, partition("product", BS, [op_b]))

    hdr = b"CrAU" + struct.pack(">Q", 2) + struct.pack(">Q", len(man)) + struct.pack(">I", 0)
    return hdr + man + bytes(data)


def main():
    os.makedirs(WORK, exist_ok=True)
    payload = os.path.join(WORK, "payload.bin")
    with open(payload, "wb") as f:
        f.write(make_payload())
    print("payload written: %d bytes" % os.path.getsize(payload))

    py = sys.executable
    dump = os.path.join(HERE, "payload_dump.py")
    print("--- list ---")
    subprocess.run([py, dump, "list", payload], check=True)

    out = os.path.join(WORK, "out")
    print("--- extract ---")
    subprocess.run([py, dump, "extract", payload, out], check=True)

    sys_img = open(os.path.join(out, "system.img"), "rb").read()
    prod_img = open(os.path.join(out, "product.img"), "rb").read()
    ok = True
    checks = [
        ("system size", len(sys_img) == 2 * BS),
        ("system block0", sys_img[:BS] == b"A" * BS),
        ("system block1 zero", sys_img[BS:] == b"\0" * BS),
        ("product size", len(prod_img) == BS),
        ("product content", prod_img == b"B" * BS),
    ]
    for name, passed in checks:
        print("%-20s %s" % (name, "PASS" if passed else "FAIL"))
        ok &= passed
    print("SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
