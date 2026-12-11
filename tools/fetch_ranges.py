#!/usr/bin/env python3
"""Segmented HTTP(S) downloader using only the standard library.

Splits the file into N byte ranges, fetches them concurrently, then stitches
them together. Works around servers that throttle a single connection.

Usage:
  fetch_ranges.py <url> <outfile> [--parts 8] [--retries 3]
"""
import argparse
import os
import sys
import threading
import time
import urllib.request

UA = {"User-Agent": "Mozilla/5.0"}


def head_size(url):
    req = urllib.request.Request(url, method="HEAD", headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return int(r.headers["Content-Length"])


def fetch_range(url, start, end, path, retries=3):
    want = end - start + 1
    for attempt in range(retries):
        try:
            got = os.path.getsize(path) if os.path.exists(path) else 0
            if got >= want:
                return True
            headers = dict(UA)
            headers["Range"] = "bytes=%d-%d" % (start + got, end)
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as r, open(path, "ab") as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
            if os.path.getsize(path) >= want:
                return True
        except Exception as e:
            print("  range %d-%d retry %d: %s" % (start, end, attempt + 1, e), file=sys.stderr)
            time.sleep(2 + attempt * 3)
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("out")
    ap.add_argument("--parts", type=int, default=8)
    ap.add_argument("--retries", type=int, default=4)
    args = ap.parse_args()

    size = head_size(args.url)
    print("size: %d bytes (%.2f GiB), %d parts" % (size, size / 1024 ** 3, args.parts))
    span = size // args.parts
    ranges = []
    for i in range(args.parts):
        start = i * span
        end = size - 1 if i == args.parts - 1 else (i + 1) * span - 1
        ranges.append((start, end))

    part_paths = ["%s.part%d" % (args.out, i) for i in range(args.parts)]
    for p in part_paths:
        if os.path.exists(p) and os.path.getsize(p) > 0:
            pass  # 断点续传：保留已有部分

    threads = []
    ok = [True] * args.parts
    t0 = time.time()

    def worker(idx):
        start, end = ranges[idx]
        ok[idx] = fetch_range(args.url, start, end, part_paths[idx], args.retries)

    for i in range(args.parts):
        t = threading.Thread(target=worker, args=(i,))
        t.start()
        threads.append(t)

    last = 0
    while any(t.is_alive() for t in threads):
        time.sleep(5)
        done = sum(os.path.getsize(p) for p in part_paths if os.path.exists(p))
        rate = done / max(1e-6, time.time() - t0) / 1024 ** 2
        print("  %.2f / %.2f GiB  (%.1f MiB/s)" % (done / 1024 ** 3, size / 1024 ** 3, rate), flush=True)
        if done == last:
            pass
        last = done

    for t in threads:
        t.join()

    if not all(ok):
        raise SystemExit("部分分片失败，保留 .partN 可重跑续传")

    with open(args.out, "wb") as out:
        for p in part_paths:
            with open(p, "rb") as f:
                while True:
                    chunk = f.read(16 << 20)
                    if not chunk:
                        break
                    out.write(chunk)
    for p in part_paths:
        os.remove(p)
    print("完成: %s (%.2f GiB)" % (args.out, os.path.getsize(args.out) / 1024 ** 3))


if __name__ == "__main__":
    main()
