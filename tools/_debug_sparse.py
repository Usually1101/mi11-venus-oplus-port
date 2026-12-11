import struct, sys

p = r"D:\Xiaomi11\flash06\super.img"
f = open(p, "rb")
hdr = f.read(28)
magic, major, minor, fhsz, chsz, blk = struct.unpack_from("<IHHHHI", hdr, 0)
total_blks, total_chunks, csum = struct.unpack_from("<II I", hdr, 16)
print("magic=%#x ver=%d.%d fhsz=%d chsz=%d blk=%d total_blks=%d chunks=%d csum=%#x"
      % (magic, major, minor, fhsz, chsz, blk, total_blks, total_chunks, csum))
print("logical size = %.2f GiB" % (total_blks * blk / 1024**3))

f.seek(fhsz)
out_off = 0
for i in range(min(total_chunks, 8)):
    ch = f.read(chsz)
    ctype, res, chunk_sz, total_sz = struct.unpack_from("<HHII", ch, 0)
    body = f.tell()
    names = {0xCAC1: "RAW", 0xCAC2: "FILL", 0xCAC3: "DONT_CARE", 0xCAC4: "CRC32"}
    extra = ""
    if ctype == 0xCAC2:
        extra = " fill=%d" % f.read(4)[0]
    print("chunk %d: %-9s out_off=%12d size=%10d total_sz=%10d%s"
          % (i, names.get(ctype, hex(ctype)), out_off, chunk_sz * blk, total_sz, extra))
    f.seek(body + (total_sz - chsz))
    out_off += chunk_sz * blk

# 直接看逻辑偏移 0 处的内容
f.seek(fhsz)
ch = f.read(chsz)
ctype, res, chunk_sz, total_sz = struct.unpack_from("<HHII", ch, 0)
body = f.tell()
print("\nfirst chunk type=%s body_off=%d" % (hex(ctype), body))
if ctype == 0xCAC1:
    data = f.read(32)
    print("first 32 bytes:", data.hex())
    print("u32@0 = %#x" % struct.unpack_from("<I", data, 0)[0])
