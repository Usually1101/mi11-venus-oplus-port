#!/usr/bin/env python3
"""Extract large entries from a zip using Python's C zipfile implementation."""
import os
import shutil
import sys
import time
import zipfile

def main():
    if len(sys.argv) < 4:
        raise SystemExit("usage: unzip_entry.py <zip> <outdir> <entry> [entry ...]")
    zpath, outdir = sys.argv[1], sys.argv[2]
    os.makedirs(outdir, exist_ok=True)
    with zipfile.ZipFile(zpath) as z:
        for entry in sys.argv[3:]:
            info = z.getinfo(entry)
            dst_name = os.path.basename(entry).replace(".new.dat", ".img")
            dst = os.path.join(outdir, dst_name)
            t0 = time.time()
            with z.open(info) as src, open(dst, "wb") as out:
                shutil.copyfileobj(src, out, 16 << 20)
            dt = time.time() - t0
            size = os.path.getsize(dst)
            print("%-40s -> %-14s %7.2f GiB  %5.1f s  (%.1f MB/s)"
                  % (entry, dst_name, size / 1024 ** 3, dt, size / 1024 ** 2 / max(dt, 1e-6)))

if __name__ == "__main__":
    main()
