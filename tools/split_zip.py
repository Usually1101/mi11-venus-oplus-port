#!/usr/bin/env python3
"""Treat a file split into .partN pieces as one seekable file (for zipfile).

Avoids concatenating multi-GB downloads (which thrashes the disk).

Usage:
  split_zip.py list  <prefix>
  split_zip.py extract <prefix> <outdir> [member ...]
  split_zip.py cat   <prefix> <member> <outfile>

<prefix> is the path without the ".partN" suffix, e.g. incoming\\LE2121_ota.zip
"""
import glob
import os
import re
import shutil
import sys
import zipfile


class SplitFile:
    def __init__(self, paths):
        self.paths = sorted(paths, key=lambda p: int(re.search(r"\.part(\d+)$", p).group(1)))
        self.sizes = [os.path.getsize(p) for p in self.paths]
        self.starts = []
        acc = 0
        for s in self.sizes:
            self.starts.append(acc)
            acc += s
        self.size = acc
        self.pos = 0
        self.handles = [None] * len(self.paths)

    def _handle(self, idx):
        if self.handles[idx] is None:
            self.handles[idx] = open(self.paths[idx], "rb")
        return self.handles[idx]

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        if whence == 0:
            self.pos = off
        elif whence == 1:
            self.pos += off
        else:
            self.pos = self.size + off
        return self.pos

    def read(self, n=-1):
        if n is None or n < 0:
            n = self.size - self.pos
        out = bytearray()
        while n > 0 and self.pos < self.size:
            idx = 0
            for i, start in enumerate(self.starts):
                if start <= self.pos < start + self.sizes[i]:
                    idx = i
                    break
            inner = self.pos - self.starts[idx]
            avail = self.sizes[idx] - inner
            take = min(n, avail)
            h = self._handle(idx)
            h.seek(inner)
            chunk = h.read(take)
            if not chunk:
                break
            out += chunk
            self.pos += len(chunk)
            n -= len(chunk)
        return bytes(out)

    def close(self):
        for h in self.handles:
            if h:
                h.close()


def open_split(prefix):
    parts = glob.glob(prefix + ".part*")
    if not parts:
        raise SystemExit("找不到分片: %s.part*" % prefix)
    return SplitFile(parts)


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    cmd, prefix = sys.argv[1], sys.argv[2]
    f = open_split(prefix)
    print("分片 %d 个，合计 %.2f GB" % (len(f.paths), f.size / 1024 ** 3))

    with zipfile.ZipFile(f) as z:
        if cmd == "list":
            infos = z.infolist()
            print("条目 %d 个" % len(infos))
            tops = {}
            for i in infos:
                top = i.filename.split("/")[0]
                tops.setdefault(top, [0, 0])
                tops[top][0] += 1
                tops[top][1] += i.file_size
            for k, (cnt, size) in sorted(tops.items(), key=lambda kv: -kv[1][1])[:25]:
                print("  %-30s %5d 个  %8.2f GB" % (k, cnt, size / 1024 ** 3))
            for i in infos[:15]:
                print("    %-50s %8.1f MB" % (i.filename, i.file_size / 1024 ** 2))
        elif cmd == "extract":
            outdir = sys.argv[3]
            wanted = sys.argv[4:]
            os.makedirs(outdir, exist_ok=True)
            for i in z.infolist():
                if i.is_dir():
                    continue
                if wanted and not any(i.filename.startswith(w) for w in wanted):
                    continue
                dst = os.path.join(outdir, i.filename.replace("/", os.sep))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with z.open(i) as src, open(dst, "wb") as out:
                    shutil.copyfileobj(src, out, 16 << 20)
                print("  %-56s %8.1f MB" % (i.filename, i.file_size / 1024 ** 2))
        elif cmd == "cat":
            member, outfile = sys.argv[3], sys.argv[4]
            with z.open(member) as src, open(outfile, "wb") as out:
                shutil.copyfileobj(src, out, 16 << 20)
            print("写出 %s (%.2f GB)" % (outfile, os.path.getsize(outfile) / 1024 ** 3))
        else:
            raise SystemExit(__doc__)
    f.close()


if __name__ == "__main__":
    main()
