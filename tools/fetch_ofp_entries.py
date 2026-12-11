#!/usr/bin/env python3
"""Fetch specific entries of a remote ZIP over a single HTTP connection (via curl).

The donor OFP host throttles/hangs parallel range requests but a single connection
runs at a decent rate, so this walks the zip metadata with curl, then downloads
only the requested entries' byte ranges and decompresses them.

Usage:
  fetch_ofp_entries.py <url> <outdir> <entry> [<entry> ...]
"""
import argparse
import os
import struct
import subprocess
import sys
import zlib

CURL = "curl.exe"


def curl_range(url, start, end, out, resume=False):
    args = [CURL, "-sS", "--retry", "3", "--max-time", "7200",
            "-r", "%d-%d" % (start, end), "-o", out]
    if resume:
        args.insert(3, "-C")
        args.remove("-C")
        args = [CURL, "-sS", "--retry", "3", "--max-time", "7200", "-C", "-",
                "-r", "%d-%d" % (start, end), "-o", out, url]
    else:
        args.append(url)
    subprocess.run(args, check=True)


def head_size(url):
    out = subprocess.run([CURL, "-sSI", "--max-time", "60", url],
                         capture_output=True, text=True, check=True).stdout
    for line in out.splitlines():
        if line.lower().startswith("content-length:"):
            return int(line.split(":")[1].strip())
    raise SystemExit("no content-length")


def read_remote(url, start, end, tmp):
    curl_range(url, start, end, tmp)
    with open(tmp, "rb") as f:
        return f.read()


def parse_cd(cd):
    entries = {}
    p = 0
    while p + 46 <= len(cd) and cd[p:p + 4] == b"PK\x01\x02":
        method = struct.unpack_from("<H", cd, p + 10)[0]
        csize = struct.unpack_from("<I", cd, p + 20)[0]
        usize = struct.unpack_from("<I", cd, p + 24)[0]
        nl, el, cl = struct.unpack_from("<HHH", cd, p + 28)
        llocal = struct.unpack_from("<I", cd, p + 42)[0]
        name = cd[p + 46:p + 46 + nl].decode("utf-8", "replace")
        if 0xFFFFFFFF in (csize, usize, llocal):
            ex = cd[p + 46 + nl:p + 46 + nl + el]
            q = 0
            while q + 4 <= len(ex):
                hid, hsz = struct.unpack_from("<HH", ex, q)
                if hid == 0x0001:
                    v = ex[q + 4:q + 4 + hsz]
                    k = 0
                    if usize == 0xFFFFFFFF:
                        usize = struct.unpack_from("<Q", v, k)[0]; k += 8
                    if csize == 0xFFFFFFFF:
                        csize = struct.unpack_from("<Q", v, k)[0]; k += 8
                    if llocal == 0xFFFFFFFF:
                        llocal = struct.unpack_from("<Q", v, k)[0]; k += 8
                    break
                q += 4 + hsz
        entries[name] = dict(method=method, csize=csize, usize=usize, off=llocal)
        p += 46 + nl + el + cl
    return entries


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("outdir")
    ap.add_argument("entries", nargs="+")
    a = ap.parse_args()

    os.makedirs(a.outdir, exist_ok=True)
    tmp = os.path.join(a.outdir, "_meta.bin")

    size = head_size(a.url)
    print("zip size:", size)

    tail_len = min(size, 256 * 1024)
    tail = read_remote(a.url, size - tail_len, size - 1, tmp)
    i = tail.rfind(b"PK\x05\x06")
    if i < 0:
        raise SystemExit("EOCD not found")
    cd_size, cd_off = struct.unpack_from("<II", tail, i + 12)
    if cd_off == 0xFFFFFFFF or cd_size == 0xFFFFFFFF:
        loc = tail.rfind(b"PK\x06\x07")
        z64_off = struct.unpack_from("<Q", tail, loc + 8)[0]
        rec = read_remote(a.url, z64_off, z64_off + 55, tmp)
        cd_size = struct.unpack_from("<Q", rec, 40)[0]
        cd_off = struct.unpack_from("<Q", rec, 48)[0]
        print("ZIP64: CD %d @%d" % (cd_size, cd_off))
    else:
        print("CD %d @%d" % (cd_size, cd_off))

    cd = read_remote(a.url, cd_off, cd_off + cd_size - 1, tmp)
    entries = parse_cd(cd)
    print("entries:", len(entries))

    for name in a.entries:
        if name not in entries:
            print("MISSING", name)
            continue
        e = entries[name]
        out = os.path.join(a.outdir, os.path.basename(name))
        print("fetch %s (method=%d csize=%.1f MB)" % (name, e["method"], e["csize"] / 1024 / 1024))
        lh = read_remote(a.url, e["off"], e["off"] + 29, tmp)
        nl, el = struct.unpack_from("<HH", lh, 26)
        data_start = e["off"] + 30 + nl + el
        raw_path = out + ".raw"
        curl_range(a.url, data_start, data_start + e["csize"] - 1, raw_path)
        with open(raw_path, "rb") as f:
            raw = f.read()
        if e["method"] == 0:
            data = raw
        elif e["method"] == 8:
            data = zlib.decompress(raw, -15)
        else:
            raise SystemExit("unsupported method %d" % e["method"])
        with open(out, "wb") as f:
            f.write(data)
        os.remove(raw_path)
        print("  wrote %s (%.1f MB)" % (out, len(data) / 1024 / 1024))

    if os.path.exists(tmp):
        os.remove(tmp)


if __name__ == "__main__":
    main()
