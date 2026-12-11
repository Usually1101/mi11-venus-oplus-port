#!/usr/bin/env python3
"""Minimal liblp reader for Android dynamic partitions.

Handles:
  * raw and Android-sparse super images (sparse read in place, no 8 GB temp copy)
  * images whose liblp area is not at offset 0 (venus stock super: +8192)
  * the extended liblp header variant used by this device, where a 32-byte
    SHA-256 per section pushes the geometry fields / table descriptors further
    into the header (auto-detected).

Usage:
  lpunpack.py info   <super.img>
  lpunpack.py list   <super.img>
  lpunpack.py json   <super.img>
  lpunpack.py unpack <super.img> <outdir> [partition ...]
"""
import json
import os
import struct
import sys

GEOMETRY_MAGIC = 0x616C4467
HEADER_MAGIC = 0x414C5030
SPARSE_MAGIC = 0xED26FF3A
TARGET_LINEAR = 0
TARGET_ZERO = 1

CHUNK_RAW = 0xCAC1
CHUNK_FILL = 0xCAC2
CHUNK_DONT_CARE = 0xCAC3
CHUNK_CRC32 = 0xCAC4

# metadata_max_size / slot_count / logical_block_size 的起始偏移候选（40 = 带扩展字段的变体）
GEOMETRY_FIELD_OFFSETS = (12, 40)
# 四张表描述符的起始偏移（标准 24；带 32B SHA-256 扩展的变体 80）
HEADER_DESC_OFFSETS = (24, 80, 56, 48)


class RawReader:
    def __init__(self, path, base=0):
        self.path = path
        self.base = base
        self.f = open(path, "rb")
        self.f.seek(0, os.SEEK_END)
        self.size = max(0, self.f.tell() - base)

    def read_at(self, off, n):
        self.f.seek(self.base + off)
        out = b""
        while len(out) < n:
            chunk = self.f.read(min(n - len(out), 16 << 20))
            if not chunk:
                break
            out += chunk
        return out

    def close(self):
        self.f.close()


class SparseReader:
    def __init__(self, path, base=0):
        self.path = path
        self.base = base
        self.f = open(path, "rb")
        hdr = self.f.read(28)
        magic, _major, _minor, fhsz, chsz, blk = struct.unpack_from("<IHHHHI", hdr, 0)
        if magic != SPARSE_MAGIC:
            raise ValueError("not a sparse image")
        self.blk = blk
        total_blks, total_chunks = struct.unpack_from("<II", hdr, 16)
        self.size = max(0, total_blks * blk - base)
        self.chunks = []
        self.f.seek(fhsz)
        out_off = 0
        for _ in range(total_chunks):
            ch = self.f.read(chsz)
            ctype, _res, chunk_sz, total_sz = struct.unpack_from("<HHII", ch, 0)
            body_off = self.f.tell()
            out_len = chunk_sz * blk
            fill = 0
            if ctype == CHUNK_FILL:
                fill = self.f.read(4)[0]
            if ctype in (CHUNK_RAW, CHUNK_FILL, CHUNK_DONT_CARE):
                self.chunks.append((out_off, out_len, ctype, body_off, fill))
            elif ctype != CHUNK_CRC32:
                raise ValueError("unknown sparse chunk type %#x" % ctype)
            self.f.seek(body_off + (total_sz - chsz))
            out_off += out_len

    def read_at(self, off, n):
        off += self.base
        end = min(off + n, self.size + self.base)
        out = bytearray()
        pos = off
        for out_off, out_len, kind, file_off, fill in self.chunks:
            if out_off + out_len <= pos:
                continue
            if out_off >= end:
                break
            take_start = max(pos, out_off)
            take_end = min(end, out_off + out_len)
            take = take_end - take_start
            if take <= 0:
                continue
            inner = take_start - out_off
            if kind == CHUNK_RAW:
                self.f.seek(file_off + inner)
                out += self.f.read(take)
            elif kind == CHUNK_FILL:
                out += bytes([fill]) * take
            else:
                out += b"\0" * take
            pos = take_end
        if len(out) < n:
            out += b"\0" * (n - len(out))
        return bytes(out)

    def close(self):
        self.f.close()


def open_reader(path, base=0):
    with open(path, "rb") as f:
        magic = struct.unpack_from("<I", f.read(4), 0)[0]
    if magic == SPARSE_MAGIC:
        return SparseReader(path, base)
    return RawReader(path, base)


def _printable_name(raw):
    name = raw.split(b"\0")[0]
    if not name:
        return None
    try:
        s = name.decode("ascii")
    except UnicodeDecodeError:
        return None
    if not all(32 <= ord(c) < 127 for c in s):
        return None
    return s


def detect_base(path):
    """Find where the liblp area starts (metadata header = base + 4096)."""
    r = open_reader(path, 0)
    try:
        head = r.read_at(0, 1 << 20)
    finally:
        r.close()
    geo_m = struct.pack("<I", GEOMETRY_MAGIC)
    hdr_m = struct.pack("<I", HEADER_MAGIC)
    idx = head.find(hdr_m)
    while idx >= 0:
        cand = idx - 4096
        if cand >= 0 and head[cand:cand + 4] == geo_m:
            return cand
        idx = head.find(hdr_m, idx + 1)
    if head[:4] == geo_m:
        return 0
    raise SystemExit("no liblp geometry/metadata found in %s" % path)


def parse_geometry(reader):
    buf = reader.read_at(0, 4096)
    if len(buf) < 4096 or struct.unpack_from("<I", buf, 0)[0] != GEOMETRY_MAGIC:
        raise SystemExit("not a liblp super image (no geometry magic)")
    for off in GEOMETRY_FIELD_OFFSETS:
        max_size, slots, blk = struct.unpack_from("<3I", buf, off)
        if 16384 <= max_size <= (4 << 20) and 1 <= slots <= 4 and blk in (512, 4096, 8192):
            return {"metadata_max_size": max_size, "metadata_slot_count": slots,
                    "logical_block_size": blk, "field_offset": off}
    raise SystemExit("could not decode liblp geometry (unknown layout)")


def parse_metadata(buf, geo):
    if len(buf) < 256 or struct.unpack_from("<I", buf, 0)[0] != HEADER_MAGIC:
        raise SystemExit("bad liblp metadata header")
    _magic, major, minor, header_size = struct.unpack_from("<IHHI", buf, 0)
    max_size = geo["metadata_max_size"]

    for db in HEADER_DESC_OFFSETS:
        try:
            descs = [struct.unpack_from("<III", buf, db + i * 12) for i in range(4)]
        except struct.error:
            continue
        ok = True
        for off, num, esz in descs:
            if num > 4096 or esz > 512 or esz == 0:
                ok = False
                break
            if header_size + off + num * esz > max_size:
                ok = False
                break
        if not ok:
            continue
        p_off, p_num, p_esz = descs[0]
        head_bytes = buf[header_size + p_off:header_size + p_off + 36]
        if p_num == 0 or _printable_name(head_bytes) is None:
            continue

        def table(off, num, esz):
            start = header_size + off
            return [buf[start + i * esz:start + (i + 1) * esz] for i in range(num)]

        parts = []
        for raw in table(*descs[0]):
            name = _printable_name(raw[0:36])
            attrs, first_e, n_e, grp = struct.unpack_from("<IIII", raw, 36)
            parts.append({"name": name, "attributes": attrs, "first_extent": first_e,
                          "num_extents": n_e, "group_index": grp})
        padded = descs[1][2] == 32
        extents = []
        for raw in table(*descs[1]):
            if padded:
                ns, tt = struct.unpack_from("<QI", raw, 0)
                td = struct.unpack_from("<Q", raw, 16)[0]
                ts = struct.unpack_from("<I", raw, 24)[0]
            else:
                ns, tt, td, ts = struct.unpack_from("<QIQI", raw, 0)
            extents.append({"num_sectors": ns, "target_type": tt,
                            "target_data": td, "target_source": ts})
        groups = []
        for raw in table(*descs[2]):
            name = _printable_name(raw[0:36]) or "?"
            flags, max_g = struct.unpack_from("<IQ", raw, 36)
            groups.append({"name": name, "flags": flags, "maximum_size": max_g})
        devices = []
        for raw in table(*descs[3]):
            first_s, align, align_off, size = struct.unpack_from("<QIIQ", raw, 0)
            name = _printable_name(raw[24:60]) or "super"
            flags = struct.unpack_from("<I", raw, 60)[0]
            devices.append({"first_logical_sector": first_s, "alignment": align,
                            "alignment_offset": align_off, "size": size,
                            "partition_name": name, "flags": flags})
        return {"major": major, "minor": minor, "header_size": header_size,
                "desc_offset": db,
                "entry_sizes": {"partition": descs[0][2], "extent": descs[1][2],
                                "group": descs[2][2], "device": descs[3][2]},
                "partitions": parts, "extents": extents, "groups": groups,
                "block_devices": devices}
    raise SystemExit("could not locate liblp metadata tables (unknown header variant)")


KNOWN_FS = (b"\x53\xef", bytes.fromhex("e2e1f5e0"), b"AVB0", bytes.fromhex("1020f5f2"))


def _looks_like_partition(buf):
    if len(buf) < 4096:
        return False
    return (buf[1080:1082] == KNOWN_FS[0] or buf[1024:1028] == KNOWN_FS[1]
            or buf[:4] == KNOWN_FS[2] or buf[1024:1028] == KNOWN_FS[3])


def detect_data_base(path, meta):
    """Geometry/metadata may be shifted by a prefix, while extents stay absolute.

    Try the raw offset first, then the metadata base; whichever yields a real
    filesystem superblock wins.
    """
    probes = [p for p in meta["partitions"] if part_size(meta, p) > 0][:4]
    for cand in (0, meta.get("base_offset", 0)):
        r = open_reader(path, 0)
        try:
            hits = 0
            for part in probes:
                e = meta["extents"][part["first_extent"]]
                if _looks_like_partition(r.read_at(e["target_data"] * 512 + cand, 4096)):
                    hits += 1
            if hits:
                return cand
        finally:
            r.close()
    return 0


def load(path):
    base = detect_base(path)
    reader = open_reader(path, base)
    try:
        geo = parse_geometry(reader)
        meta = parse_metadata(reader.read_at(4096, geo["metadata_max_size"]), geo)
        meta["geometry"] = geo
        meta["is_sparse"] = isinstance(reader, SparseReader)
        meta["base_offset"] = base
    finally:
        reader.close()
    meta["data_base"] = detect_data_base(path, meta)
    return meta


def part_size(meta, part):
    total = 0
    for i in range(part["num_extents"]):
        total += meta["extents"][part["first_extent"] + i]["num_sectors"] * 512
    return total


def cmd_info(path):
    meta = load(path)
    geo, bd = meta["geometry"], meta["block_devices"]
    print("source           : %s%s" % (path, "  (sparse)" if meta["is_sparse"] else ""))
    print("liblp base       : %d" % meta["base_offset"])
    print("header variant   : desc@%d  geometry fields@%d" % (meta["desc_offset"], geo["field_offset"]))
    print("metadata version : %d.%d  (entry sizes %s)" % (meta["major"], meta["minor"], meta["entry_sizes"]))
    print("metadata slots   : %d x %d bytes" % (geo["metadata_slot_count"], geo["metadata_max_size"]))
    print("logical block    : %d" % geo["logical_block_size"])
    print("super size       : %d bytes (%.2f GiB)" % (bd[0]["size"], bd[0]["size"] / 1024 ** 3))
    print("groups:")
    for g in meta["groups"]:
        print("  %-26s max=%12d  (%6.2f GiB)  flags=%#x"
              % (g["name"], g["maximum_size"], g["maximum_size"] / 1024 ** 3, g["flags"]))
    print("partitions: %d" % len(meta["partitions"]))


def cmd_list(path):
    meta = load(path)
    rows = [(p["name"], part_size(meta, p), meta["groups"][p["group_index"]]["name"], p["attributes"])
            for p in meta["partitions"]]
    for name, size, grp, attrs in sorted(rows, key=lambda r: -r[1]):
        print("%-26s %14d  %9.1fMiB  group=%-24s attrs=%#x" % (name, size, size / 1024 ** 2, grp, attrs))


def cmd_json(path):
    meta = load(path)
    out = {
        "source": os.path.abspath(path),
        "is_sparse": meta["is_sparse"],
        "base_offset": meta["base_offset"],
        "data_base": meta["data_base"],
        "desc_offset": meta["desc_offset"],
        "geometry": meta["geometry"],
        "entry_sizes": meta["entry_sizes"],
        "block_devices": meta["block_devices"],
        "groups": meta["groups"],
        "partitions": [dict(p, size=part_size(meta, p),
                            group=meta["groups"][p["group_index"]]["name"])
                       for p in meta["partitions"]],
    }
    print(json.dumps(out, indent=2))


def cmd_unpack(path, outdir, wanted):
    meta = load(path)
    reader = open_reader(path, 0)
    data_base = meta.get("data_base", 0)
    os.makedirs(outdir, exist_ok=True)
    total = len(meta["partitions"])
    try:
        for idx, p in enumerate(meta["partitions"], 1):
            name = p["name"]
            if wanted and name not in wanted:
                continue
            dst = os.path.join(outdir, name + ".img")
            size = part_size(meta, p)
            with open(dst, "wb") as out:
                for i in range(p["num_extents"]):
                    e = meta["extents"][p["first_extent"] + i]
                    nbytes = e["num_sectors"] * 512
                    if e["target_type"] == TARGET_ZERO:
                        left = nbytes
                        while left:
                            n = min(left, 8 << 20)
                            out.write(b"\0" * n)
                            left -= n
                    elif e["target_type"] == TARGET_LINEAR:
                        if e["target_source"] != 0:
                            raise SystemExit("partition %s target_source %d unsupported"
                                             % (name, e["target_source"]))
                        base = e["target_data"] * 512 + data_base
                        done = 0
                        while done < nbytes:
                            n = min(nbytes - done, 8 << 20)
                            buf = reader.read_at(base + done, n)
                            if not buf:
                                raise SystemExit("partition %s short read" % name)
                            out.write(buf)
                            done += len(buf)
                    else:
                        raise SystemExit("partition %s target_type %d unsupported"
                                         % (name, e["target_type"]))
            print("[%2d/%d] %-26s %9.1f MiB" % (idx, total, name, size / 1024 ** 2))
    finally:
        reader.close()


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    cmd, path = sys.argv[1], sys.argv[2]
    if cmd == "info":
        cmd_info(path)
    elif cmd == "list":
        cmd_list(path)
    elif cmd == "json":
        cmd_json(path)
    elif cmd == "unpack":
        cmd_unpack(path, sys.argv[3], set(sys.argv[4:]))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
