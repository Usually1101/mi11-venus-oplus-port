import sys, os, struct
sys.path.insert(0, r"D:\Xiaomi11\mi11-work\tools")
import lpunpack as L

path = sys.argv[1]
pat = sys.argv[2] if len(sys.argv) > 2 else "e2e1f5e0"
pat = bytes.fromhex(pat)

r = L.SparseReader(path, 0)
# 文件偏移 -> 逻辑偏移 反查表
chunks = r.chunks  # (out_off, out_len, kind, file_off, fill)

def logical_of(file_off):
    for out_off, out_len, kind, foff, fill in chunks:
        if kind == L.CHUNK_RAW and foff <= file_off < foff + out_len:
            return out_off + (file_off - foff)
    return None

sz = os.path.getsize(path)
print("file size %.2f GiB, chunks %d" % (sz / 1024**3, len(chunks)))
hits = 0
bs = 8 << 20
with open(path, "rb") as f:
    off = 0
    while off < sz and hits < 8:
        f.seek(off)
        buf = f.read(bs)
        if not buf:
            break
        i = buf.find(pat)
        while i >= 0 and hits < 8:
            fo = off + i
            lo = logical_of(fo)
            print("hit file@%#x -> logical@%s" % (fo, hex(lo) if lo is not None else "?"))
            hits += 1
            i = buf.find(pat, i + 1)
        off += bs
r.close()
