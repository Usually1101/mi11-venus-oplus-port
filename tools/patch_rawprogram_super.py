#!/usr/bin/env python3
"""Mark super.img as a raw (non-sparse) image inside rawprogram XMLs.

The fastboot ROM ships a sparse super.img; we replace it with a raw liblp image
from the recovery package, so fh_loader must not try to parse it as sparse.
"""
import glob
import re
import sys

pattern = re.compile(r"<program [^>]*/>")
count = 0

for path in glob.glob(sys.argv[1] if len(sys.argv) > 1 else r"D:\Xiaomi11\flash06\rawprogram*.xml"):
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()

    def fix(m):
        global count
        line = m.group(0)
        if 'filename="super.img"' in line and 'sparse="true"' in line:
            count += 1
            return line.replace('sparse="true"', 'sparse="false"')
        return line

    new = pattern.sub(fix, text)
    if new != text:
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(new)
        print("patched", path)

print("total super entries patched:", count)
