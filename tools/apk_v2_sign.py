#!/usr/bin/env python3
"""Sign an APK with APK Signature Scheme v2 (and keep v1 files if present).

Android 11+ rejects v1-only APKs for modern targets ("has no certificates at
entry AndroidManifest.xml"), so a hand-built system APK must carry a v2 block.
This writes the APK Signing Block in front of the central directory and fixes
the EOCD's central-directory offset, then computes the chunked SHA-256 digest
exactly as apksig does.

Usage:
  apk_v2_sign.py <in.apk> <out.apk> [--key tools/keys/stub.pem --cert tools/keys/stub.crt]
"""
import argparse
import hashlib
import os
import struct
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

APK_SIG_BLOCK_MAGIC = b"APK Sig Block 42"
V2_BLOCK_ID = 0x7109871A
CHUNK = 1024 * 1024

SIG_RSA_PKCS1_SHA256 = 0x0103
SIG_RSA_PKCS1_SHA512 = 0x0104
DIGEST_SHA256 = 0x0101


def u32(n):
    return struct.pack("<I", n)


def lp(b):
    return u32(len(b)) + b


def read_key(path):
    with open(path, "rb") as f:
        return serialization.load_pem_private_key(f.read(), password=None)


def read_cert(path):
    with open(path, "rb") as f:
        return x509.load_pem_x509_certificate(f.read())


def chunked_digest(sections):
    """apksig 的 chunked SHA-256：每 1MB 一块，块前缀 0xa5，顶层前缀 0x5a。"""
    chunk_digests = []
    for data in sections:
        for off in range(0, len(data), CHUNK):
            part = data[off:off + CHUNK]
            d = hashlib.sha256(b"\xa5" + u32(len(part)) + part).digest()
            chunk_digests.append(d)
    top = hashlib.sha256()
    top.update(b"\x5a" + u32(len(chunk_digests)))
    for d in chunk_digests:
        top.update(d)
    return top.digest()


def seq(*parts):
    """apksig 的 encodeAsSequenceOfLengthPrefixedElements。"""
    body = b"".join(lp(p) for p in parts)
    return u32(len(body)) + body


def build_v2_block(apk_sections, key, cert):
    digest = chunked_digest(apk_sections)

    # digests: 序列，元素 = u32(算法) + lp(摘要)
    digest_records = seq(u32(DIGEST_SHA256) + lp(digest))
    certs = seq(cert.public_bytes(serialization.Encoding.DER))
    attrs = seq()
    signed_data = seq(digest_records, certs, attrs)

    signature = key.sign(signed_data, padding.PKCS1v15(), hashes.SHA256())
    signatures = seq(u32(SIG_RSA_PKCS1_SHA256) + lp(signature))
    pubkey = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)

    signer = seq(signed_data, signatures, pubkey)
    return seq(signer)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--key", default="tools/keys/stub.pem")
    ap.add_argument("--cert", default="tools/keys/stub.crt")
    a = ap.parse_args()

    key = read_key(a.key)
    cert = read_cert(a.cert)

    with open(a.src, "rb") as f:
        data = f.read()

    # 定位 EOCD
    eocd = data.rfind(b"PK\x05\x06")
    if eocd < 0:
        raise SystemExit("找不到 EOCD")
    cd_size, cd_off = struct.unpack_from("<II", data, eocd + 12)

    contents = data[:cd_off]
    cd = data[cd_off:cd_off + cd_size]
    eocd_bytes = data[eocd:]

    # 先用占位 block 算出最终 EOCD（其中 CD 偏移指向 block 起点）
    v2 = build_v2_block([contents, cd, eocd_bytes], key, cert)
    pair = struct.pack("<Q", 4 + len(v2)) + struct.pack("<I", V2_BLOCK_ID) + v2
    block_size = len(pair) + 8 + 16
    block = struct.pack("<Q", block_size) + pair + struct.pack("<Q", block_size) + APK_SIG_BLOCK_MAGIC

    new_cd_off = len(contents) + len(block)
    new_eocd = bytearray(eocd_bytes)
    struct.pack_into("<I", new_eocd, 16, new_cd_off)

    # 用最终 EOCD 重新计算摘要
    v2 = build_v2_block([contents, cd, bytes(new_eocd)], key, cert)
    pair = struct.pack("<Q", 4 + len(v2)) + struct.pack("<I", V2_BLOCK_ID) + v2
    block_size = len(pair) + 8 + 16
    block = struct.pack("<Q", block_size) + pair + struct.pack("<Q", block_size) + APK_SIG_BLOCK_MAGIC

    out = contents + block + cd + bytes(new_eocd)
    with open(a.out, "wb") as f:
        f.write(out)
    print("v2 签名完成：%s（block %d 字节，CD 偏移 %d → %d）" %
          (a.out, len(block), cd_off, new_cd_off))


if __name__ == "__main__":
    main()
