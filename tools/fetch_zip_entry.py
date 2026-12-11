#!/usr/bin/env python3
"""Download a single entry out of a remote ZIP using HTTP Range requests.

The donor OFP is a 6.8 GB zip but we only need two partitions out of it. This
fetches the tail, parses the central directory, then pulls just the byte range of
the requested entry (parallel segments) and decompresses it if needed.

Usage:
  fetch_zip_entry.py <url> <entry_name> <out_file> [--threads 4]
"""
import argparse
import os
import struct
import sys
import threading
import urllib.request
import zlib

UA = {"User-Agent": "Mozilla/5.0"}


def range_get(url, start, end, retries=3):
    """Inclusive byte range."""
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={**UA, "Range": "bytes=%d-%d" % (start, end)})
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
            if len(data) == end - start + 1:
                return data
        except Exception as e:
            if attempt == retries - 1:
                raise RuntimeError("range %d-%d failed: %s" % (start, end, e))
    raise RuntimeError("short read %d-%d" % (start, end))


def total_size(url):
    req = urllib.request.Request(url, method="HEAD", headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return int(r.headers["Content-Length"])


def find_eocd(url, size):
    tail_len = min(size, 256 * 1024)
    tail = range_get(url, size - tail_len, size - 1)
    i = tail.rfind(b"PK\x05\x06")
    if i < 0:
        raise SystemExit("EOCD not found")
    eocd_off = size - tail_len + i
    cd_size, cd_off = struct.unpack_from("<II", tail, i + 12)
    if cd_off == 0xFFFFFFFF or cd_size == 0xFFFFFFFF:
        # ZIP64: locator 紧跟在 EOCD 前面，指向 ZIP64 EOCD 记录
        loc = tail.rfind(b"PK\x06\x07")
        if loc < 0:
            raise SystemExit("ZIP64 locator not found")
        z64_off = struct.unpack_from("<Q", tail, loc + 8)[0]
        rec = range_get(url, z64_off, z64_off + 56 - 1)
        if rec[:4] != b"PK\x06\x06":
            raise SystemExit("ZIP64 EOCD not found at %d" % z64_off)
        cd_size = struct.unpack_from("<Q", rec, 40)[0]
        cd_off = struct.unpack_from("<Q", rec, 48)[0]
        print("ZIP64: CD=%d bytes @%d" % (cd_size, cd_off))
    return eocd_off, cd_off, cd_size


def parse_cd(cd):
    entries = {}
    p = 0
    while p + 46 <= len(cd):
        if cd[p:p + 4] != b"PK\x01\x02":
            break
        (method, csize, usize) = struct.unpack_from("<HII", cd, p + 10)[0], None, None
        method = struct.unpack_from("<H", cd, p + 10)[0]
        csize = struct.unpack_from("<I", cd, p + 20)[0]
        usize = struct.unpack_from("<I", cd, p + 24)[0]
        nl, el, cl = struct.unpack_from("<HHH", cd, p + 28)
        llocal = struct.unpack_from("<I", cd, p + 42)[0]
        name = cd[p + 46:p + 46 + nl].decode("utf-8", "replace")
        if 0xFFFFFFFF in (csize, usize, llocal):
            # ZIP64 extra field (id 0x0001)：按 usize, csize, offset 顺序补 8 字节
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


def fetch_entry(url, name, out_path, threads=4):
    size = total_size(url)
    eocd_off, cd_off, cd_size = find_eocd(url, size)
    print("zip=%d bytes, CD=%d bytes @%d" % (size, cd_size, cd_off))
    cd = range_get(url, cd_off, cd_off + cd_size - 1)
    entries = parse_cd(cd)
    if name not in entries:
        raise SystemExit("no entry %r (have %d entries)" % (name, len(entries)))
    e = entries[name]
    print("entry %s: method=%d csize=%d usize=%d off=%d" % (name, e["method"], e["csize"], e["usize"], e["off"]))

    # local header
    lh = range_get(url, e["off"], e["off"] + 29)
    nl, el = struct.unpack_from("<HH", lh, 26)
    data_start = e["off"] + 30 + nl + el
    data_end = data_start + e["csize"] - 1

    buf = bytearray(e["csize"])
    seg = (e["csize"] + threads - 1) // threads
    threads_list = []
    errors = []

    def worker(i, s, en):
        try:
            chunk = range_get(url, s, en)
            buf[s - data_start:en - data_start + 1] = chunk
        except Exception as ex:
            errors.append(ex)

    for i in range(threads):
        s = data_start + i * seg
        en = min(data_end, s + seg - 1)
        if s > en:
            break
        t = threading.Thread(target=worker, args=(i, s, en))
        t.start()
        threads_list.append(t)
    for t in threads_list:
        t.join()
    if errors:
        raise errors[0]

    raw = bytes(buf)
    if e["method"] == 0:
        out = raw
    elif e["method"] == 8:
        out = zlib.decompress(raw, -15)
    else:
        raise SystemExit("unsupported method %d" % e["method"])

    with open(out_path, "wb") as f:
        f.write(out)
    print("wrote %s (%.1f MB)" % (out_path, len(out) / 1024 / 1024))
    if e["usize"] and len(out) != e["usize"]:
        print("警告: 解压后大小与中央目录不符 (%d vs %d)" % (len(out), e["usize"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("entry")
    ap.add_argument("out")
    ap.add_argument("--threads", type=int, default=4)
    a = ap.parse_args()
    fetch_entry(a.url, a.entry, a.out, a.threads)


if __name__ == "__main__":
    main()
