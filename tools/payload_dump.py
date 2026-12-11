#!/usr/bin/env python3
"""Extract partitions from an Android OTA `payload.bin` without extra deps.

Implements just enough protobuf wire parsing for update_engine's manifest
(DeltaArchiveManifest / PartitionUpdate / InstallOperation / Extent), so it runs
on a stock Python with no protobuf package.

Usage:
  payload_dump.py list    <payload.bin>
  payload_dump.py extract <payload.bin> <outdir> [partition ...]

Supported ops: REPLACE, REPLACE_BZ, REPLACE_XZ, ZERO.
MOVE / SOURCE_COPY / *_BSDIFF need the old image and are skipped with a warning.
"""
import bz2
import lzma
import os
import struct
import sys

OP_REPLACE = 0
OP_REPLACE_BZ = 1
OP_MOVE = 2
OP_BSDIFF = 3
OP_SOURCE_COPY = 4
OP_SOURCE_BSDIFF = 5
OP_ZERO = 6
OP_DISCARD = 7
OP_REPLACE_XZ = 8

OP_NAMES = {0: "REPLACE", 1: "REPLACE_BZ", 2: "MOVE", 3: "BSDIFF", 4: "SOURCE_COPY",
            5: "SOURCE_BSDIFF", 6: "ZERO", 7: "DISCARD", 8: "REPLACE_XZ", 9: "PUFFDIFF",
            10: "BROTLI_BSDIFF", 11: "ZUCCHINI", 12: "LZ4DIFF_BSDIFF", 13: "LZ4DIFF_PUFFDIFF"}


# ---------- minimal protobuf wire format ----------

def read_varint(buf, pos):
    result = shift = 0
    while True:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7


def parse_fields(buf):
    """Yield (field_number, wire_type, value) for one message."""
    pos = 0
    end = len(buf)
    while pos < end:
        key, pos = read_varint(buf, pos)
        field, wtype = key >> 3, key & 7
        if wtype == 0:
            val, pos = read_varint(buf, pos)
        elif wtype == 1:
            val = buf[pos:pos + 8]
            pos += 8
        elif wtype == 2:
            ln, pos = read_varint(buf, pos)
            val = buf[pos:pos + ln]
            pos += ln
        elif wtype == 5:
            val = buf[pos:pos + 4]
            pos += 4
        else:
            raise ValueError("unsupported wire type %d" % wtype)
        yield field, wtype, val


def as_uint(val):
    return val if isinstance(val, int) else struct.unpack("<Q", val.ljust(8, b"\0"))[0]


def parse_extent(buf):
    ext = {"start_block": 0, "num_blocks": 0}
    for f, _t, v in parse_fields(buf):
        if f == 1:
            ext["start_block"] = as_uint(v)
        elif f == 2:
            ext["num_blocks"] = as_uint(v)
    return ext


def parse_operation(buf):
    op = {"type": 0, "data_offset": 0, "data_length": 0, "dst_extents": []}
    for f, _t, v in parse_fields(buf):
        if f == 1:
            op["type"] = as_uint(v)
        elif f == 2:
            op["data_offset"] = as_uint(v)
        elif f == 3:
            op["data_length"] = as_uint(v)
        elif f == 6:
            op["dst_extents"].append(parse_extent(v))
    return op


def parse_partition(buf):
    part = {"name": None, "size": 0, "ops": []}
    for f, _t, v in parse_fields(buf):
        if f == 1:
            part["name"] = v.decode("utf-8", "replace")
        elif f == 7:
            for pf, _pt, pv in parse_fields(v):
                if pf == 1:
                    part["size"] = as_uint(pv)
        elif f == 8:
            part["ops"].append(parse_operation(v))
    return part


def parse_manifest(buf):
    man = {"block_size": 4096, "minor_version": 0, "partitions": []}
    for f, _t, v in parse_fields(buf):
        if f == 3:
            man["block_size"] = as_uint(v)
        elif f == 12:
            man["minor_version"] = as_uint(v)
        elif f == 13:
            man["partitions"].append(parse_partition(v))
    return man


def read_payload_header(f):
    magic = f.read(4)
    if magic != b"CrAU":
        raise SystemExit("不是 payload.bin（magic=%r）" % magic)
    version = struct.unpack(">Q", f.read(8))[0]
    manifest_size = struct.unpack(">Q", f.read(8))[0]
    if version >= 2:
        meta_sig_size = struct.unpack(">I", f.read(4))[0]
    else:
        meta_sig_size = 0
    manifest = parse_manifest(f.read(manifest_size))
    header_size = f.tell() + meta_sig_size
    return version, manifest, header_size


def cmd_list(path):
    with open(path, "rb") as f:
        version, man, _ = read_payload_header(f)
    print("payload 版本 : %d" % version)
    print("block_size   : %d" % man["block_size"])
    print("minor_version: %d" % man["minor_version"])
    print("分区 %d 个:" % len(man["partitions"]))
    for p in man["partitions"]:
        nbytes = p["size"] or sum(e["num_blocks"] for o in p["ops"] for e in o["dst_extents"]) * man["block_size"]
        ops = {}
        for o in p["ops"]:
            name = OP_NAMES.get(o["type"], str(o["type"]))
            ops[name] = ops.get(name, 0) + 1
        print("  %-16s %10.1f MiB  ops=%s" % (p["name"], nbytes / 1024 ** 2,
                                              ",".join("%s×%d" % kv for kv in sorted(ops.items()))))


def cmd_extract(path, outdir, wanted):
    os.makedirs(outdir, exist_ok=True)
    with open(path, "rb") as f:
        version, man, header_size = read_payload_header(f)
        bs = man["block_size"]
        for p in man["partitions"]:
            name = p["name"]
            if wanted and name not in wanted:
                continue
            total = p["size"] or (max((e["start_block"] + e["num_blocks"])
                                      for o in p["ops"] for e in o["dst_extents"]) * bs)
            dst = os.path.join(outdir, name + ".img")
            skipped = 0
            with open(dst, "wb") as out:
                out.truncate(total)
                for op in p["ops"]:
                    t = op["type"]
                    payload_off = header_size + op["data_offset"]
                    if t in (OP_REPLACE, OP_REPLACE_BZ, OP_REPLACE_XZ):
                        f.seek(payload_off)
                        raw = f.read(op["data_length"])
                        if t == OP_REPLACE_BZ:
                            raw = bz2.decompress(raw)
                        elif t == OP_REPLACE_XZ:
                            raw = lzma.decompress(raw)
                        pos = 0
                        for e in op["dst_extents"]:
                            n = e["num_blocks"] * bs
                            out.seek(e["start_block"] * bs)
                            out.write(raw[pos:pos + n])
                            pos += n
                    elif t in (OP_ZERO, OP_DISCARD):
                        for e in op["dst_extents"]:
                            out.seek(e["start_block"] * bs)
                            out.write(b"\0" * (e["num_blocks"] * bs))
                    else:
                        skipped += 1
            print("[%s] %-16s %8.1f MiB%s" % ("ok" if not skipped else "部分", name,
                                              total / 1024 ** 2,
                                              "" if not skipped else "  (跳过 %d 个依赖旧镜像的 op)" % skipped))


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    cmd, path = sys.argv[1], sys.argv[2]
    if cmd == "list":
        cmd_list(path)
    elif cmd == "extract":
        cmd_extract(path, sys.argv[3], set(sys.argv[4:]))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
