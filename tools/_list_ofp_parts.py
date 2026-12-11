import re
import sys
import zipfile

sys.path.insert(0, r"D:\Xiaomi11\mi11-work\tools")
import split_zip as S

f = S.open_split(r"D:\Xiaomi11\mi11-work\incoming\LE2121_ota.zip")
with zipfile.ZipFile(f) as z:
    names = [n for n in z.namelist() if n.startswith("IMAGES/rawprogram")]
    print("rawprogram 文件:", names)
    rows = []
    for n in names:
        data = z.read(n).decode("utf-8", "replace")
        for m in re.finditer(r'filename="([^"]*)"', data):
            pass
        for m in re.finditer(r'<program\b[^>]*>', data):
            tag = m.group(0)
            fn = re.search(r'filename="([^"]*)"', tag)
            label = re.search(r'label="([^"]*)"', tag)
            if fn and label and fn.group(1):
                rows.append((label.group(1), fn.group(1)))
    seen = set()
    for label, fn in sorted(rows):
        if label.endswith("_a") and label[:-2] not in seen:
            seen.add(label[:-2])
            print("  %-24s %s" % (label, fn))
f.close()
