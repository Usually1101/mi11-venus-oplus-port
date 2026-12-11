#!/usr/bin/env python3
"""Build a tiny "module metadata" stub APK.

PackageManagerService.ModuleInfoProvider looks up the package named by
config_defaultModuleMetadataProvider (com.android.modulemetadata) and reads the
XML resource referenced by its <meta-data android:name="android.content.pm.MODULE_METADATA">.
If the package is absent, mMetadataLoaded stays false and every later call to
getInstalledModules() throws, which kills system_server.

Only the *presence* of that package matters: loadModuleMetadata() sets its
mMetadataLoaded flag in a finally block, so even an unparseable XML resource is
enough. This tool therefore reuses an existing APK's resources.arsc + res/ tree,
swaps in a fresh binary manifest, and re-signs with a locally generated v1 key.

Usage:
  make_stub_apk.py <source.apk> <out.apk> <package_name> [--label "Module Metadata"]
"""
import base64
import hashlib
import os
import struct
import sys
import zipfile

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import NameOID
import datetime

# ---------------- AXML writer ----------------

RES_NULL_TYPE = 0x0000
RES_STRING_POOL_TYPE = 0x0001
RES_XML_TYPE = 0x0003
RES_XML_START_ELEMENT_TYPE = 0x0102
RES_XML_END_ELEMENT_TYPE = 0x0103
RES_XML_RESOURCE_MAP_TYPE = 0x0180
RES_XML_START_NAMESPACE_TYPE = 0x0100
RES_XML_END_NAMESPACE_TYPE = 0x0101

TYPE_REFERENCE = 0x01
TYPE_STRING = 0x03
TYPE_INT_DEC = 0x10
TYPE_INT_BOOLEAN = 0x12

ATTR_IDS = {
    "versionCode": 0x0101021B,
    "versionName": 0x0101021C,
    "label": 0x01010001,
    "name": 0x01010003,
    "hasCode": 0x0101000C,
    "resource": 0x01010025,
}


def encode_len(n):
    if n > 0x7F:
        return bytes([0x80 | (n >> 8), n & 0xFF])
    return bytes([n])


def string_pool(strings, flags_utf8=True):
    """Build a RES_STRING_POOL chunk in UTF-8 form."""
    offsets = []
    data = bytearray()
    for s in strings:
        offsets.append(len(data))
        b = s.encode("utf-8")
        data += encode_len(len(s)) + encode_len(len(b)) + b
        while len(data) % 4:
            data += b"\0"
    while len(data) % 4:
        data += b"\0"
    header_size = 28
    strings_start = header_size + 4 * len(strings)
    size = strings_start + len(data)
    out = struct.pack("<HHI", RES_STRING_POOL_TYPE, header_size, size)
    out += struct.pack("<IIIII", len(strings), 0, 1 << 8 if flags_utf8 else 0, strings_start, 0)
    for o in offsets:
        out += struct.pack("<I", o)
    out += bytes(data)
    return out


class AxmlBuilder:
    def __init__(self):
        self.strings = []
        self.index = {}

    def s(self, text):
        if text not in self.index:
            self.index[text] = len(self.strings)
            self.strings.append(text)
        return self.index[text]

    def attr(self, name, value, value_type, res_id=None):
        return ("attr", name, value, value_type)

    def build(self, root_tag, root_attrs, children):
        """children: list of (tag, attrs) pairs, one level deep."""
        body = bytearray()

        # start namespace (android)
        ns_uri = self.s("http://schemas.android.com/apk/res/android")
        ns_prefix = self.s("android")
        # ResXMLTree_node(16) + namespaceExt(prefix,uri)
        body += struct.pack("<HHIIIII", RES_XML_START_NAMESPACE_TYPE, 16, 24,
                            1, 0xFFFFFFFF, ns_prefix, ns_uri)

        ns = ns_uri

        def emit_start(tag, attrs):
            tag_idx = self.s(tag)
            attr_chunks = bytearray()
            for item in attrs:
                name, value, vtype = item[0], item[1], item[2]
                use_ns = item[3] if len(item) > 3 else True
                attr_ns = ns if use_ns else 0xFFFFFFFF
                name_idx = self.s(name)
                raw = self.s(value) if vtype == TYPE_STRING else 0xFFFFFFFF
                if vtype == TYPE_REFERENCE:
                    data = value
                elif vtype == TYPE_STRING:
                    data = self.index[value]
                else:
                    data = value
                attr_chunks += struct.pack("<IIIHBBI", attr_ns, name_idx, raw, 8, 0, vtype, data)
            # node(16) + attrExt(20) + attrs
            ext = struct.pack("<IIHHHHHH", ns, tag_idx, 20, 20, len(attrs), 0, 0, 0)
            size = 16 + len(ext) + len(attr_chunks)
            body.extend(struct.pack("<HHIII", RES_XML_START_ELEMENT_TYPE, 16, size, 1, 0xFFFFFFFF))
            body.extend(ext)
            body.extend(attr_chunks)

        def emit_end(tag):
            tag_idx = self.s(tag)
            body.extend(struct.pack("<HHIIIII", RES_XML_END_ELEMENT_TYPE, 16, 24,
                                    1, 0xFFFFFFFF, ns, tag_idx))

        def emit_tree(tag, attrs, subs):
            emit_start(tag, attrs)
            for sub in subs:
                emit_tree(sub[0], sub[1], sub[2] if len(sub) > 2 else [])
            emit_end(tag)

        emit_start(root_tag, root_attrs)
        for child in children:
            emit_tree(child[0], child[1], child[2] if len(child) > 2 else [])
        emit_end(root_tag)
        body += struct.pack("<HHIIIII", RES_XML_END_NAMESPACE_TYPE, 16, 24,
                            1, 0xFFFFFFFF, ns_prefix, ns_uri)
        pool = string_pool(self.strings)
        # 资源 ID 映射（AOSP 解析 resource 属性时用，可为空）
        resmap = struct.pack("<HHI", RES_XML_RESOURCE_MAP_TYPE, 8, 8)
        size = 8 + len(pool) + len(resmap) + len(body)
        header = struct.pack("<HHI", RES_XML_TYPE, 8, size)
        return header + pool + resmap + bytes(body)


def build_manifest(package, label, xml_res_id):
    b = AxmlBuilder()
    manifest_attrs = [
        ("package", package, TYPE_STRING, False),
        ("versionCode", 1, TYPE_INT_DEC),
        ("versionName", "1.0", TYPE_STRING),
    ]
    app_attrs = [
        ("hasCode", 0, TYPE_INT_BOOLEAN),
        ("label", label, TYPE_STRING),
    ]
    meta_attrs = [
        ("name", "android.content.pm.MODULE_METADATA", TYPE_STRING),
        ("resource", xml_res_id, TYPE_REFERENCE),
    ]
    return b.build("manifest", manifest_attrs,
                   [("application", app_attrs, [("meta-data", meta_attrs)])])


# ---------------- 从源 APK 取一个 xml 资源 id ----------------

def find_xml_resource_id(apk_path):
    import arsc_strings as A
    data = zipfile.ZipFile(apk_path).read("resources.arsc")
    # 遍历 package 里的 type chunk，找到 name 为 'xml' 的 type id 与其条目
    hsize = struct.unpack_from("<H", data, 2)[0]
    t, h, s = struct.unpack_from("<HHI", data, hsize)
    off = hsize + s  # 跳过全局字符串池
    while off + 8 <= len(data):
        t, h, s = struct.unpack_from("<HHI", data, off)
        if t == 0x0200:
            typestr_off = off + struct.unpack_from("<I", data, off + 268)[0]
            key_off = off + struct.unpack_from("<I", data, off + 276)[0]
            type_strings, _ = A.read_string_pool(data, typestr_off)
            sub_off = off + h + 0
            # 定位到 key pool 之后
            _, key_end = A.read_string_pool(data, key_off)
            sub = key_end
            while sub + 8 <= off + s:
                st, sh, ss = struct.unpack_from("<HHI", data, sub)
                if ss <= 0 or st == 0:
                    break
                if st == 0x0201:
                    type_id = data[sub + 8]
                    flags = data[sub + 9]
                    entry_count = struct.unpack_from("<I", data, sub + 12)[0]
                    entries_start = struct.unpack_from("<I", data, sub + 16)[0]
                    name = type_strings[type_id - 1] if type_id - 1 < len(type_strings) else ""
                    if name == "xml":
                        if flags & 0x01:
                            offs = struct.unpack_from("<%dH" % entry_count, data, sub + sh)
                            offs = [o * 4 if o != 0xFFFF else 0xFFFFFFFF for o in offs]
                        else:
                            offs = list(struct.unpack_from("<%dI" % entry_count, data, sub + sh))
                        for i, eo in enumerate(offs):
                            if eo == 0xFFFFFFFF:
                                continue
                            return (0x7F << 24) | (type_id << 16) | i
                sub += ss
        off += s
    raise SystemExit("源 APK 里找不到 xml 资源")


# ---------------- v1 签名 ----------------

def get_key(key_path):
    if os.path.exists(key_path):
        with open(key_path, "rb") as f:
            return serialization.load_pem_private_key(f.read(), password=None)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with open(key_path, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM,
                                  serialization.PrivateFormat.TraditionalOpenSSL,
                                  serialization.NoEncryption()))
    return key


def get_cert(key, cert_path):
    if os.path.exists(cert_path):
        with open(cert_path, "rb") as f:
            return x509.load_pem_x509_certificate(f.read())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "DSH Stub")])
    now = datetime.datetime.utcnow()
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .sign(key, hashes.SHA256()))
    with open(cert_path, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    return cert


def v1_sign(zip_path, out_path, key_path="tools/keys/stub.pem", cert_path="tools/keys/stub.crt"):
    key = get_key(key_path)
    cert = get_cert(key, cert_path)

    with zipfile.ZipFile(zip_path) as z:
        entries = [(i, z.read(i.filename)) for i in z.infolist()]

    manifest_lines = ["Manifest-Version: 1.0", "Created-By: dsh-stub", ""]
    for info, data in entries:
        digest = base64.b64encode(hashlib.sha256(data).digest()).decode()
        manifest_lines.append("Name: %s" % info.filename)
        manifest_lines.append("SHA-256-Digest: %s" % digest)
        manifest_lines.append("")
    manifest = "\r\n".join(manifest_lines) + "\r\n"

    sf_lines = ["Signature-Version: 1.0", "Created-By: dsh-stub",
                "SHA-256-Digest-Manifest: %s" % base64.b64encode(hashlib.sha256(manifest.encode()).digest()).decode(),
                ""]
    sf = "\r\n".join(sf_lines) + "\r\n"

    pkcs7_der = (pkcs7.PKCS7SignatureBuilder()
                 .set_data(sf.encode())
                 .add_signer(cert, key, hashes.SHA256())
                 .sign(serialization.Encoding.DER, [pkcs7.PKCS7Options.DetachedSignature,
                                                    pkcs7.PKCS7Options.NoCapabilities,
                                                    pkcs7.PKCS7Options.Binary]))

    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        for info, data in entries:
            if info.filename.startswith("META-INF/"):
                continue
            z.writestr(info.filename, data)
        z.writestr("META-INF/MANIFEST.MF", manifest)
        z.writestr("META-INF/CERT.SF", sf)
        z.writestr("META-INF/CERT.RSA", pkcs7_der)


def main():
    if len(sys.argv) < 4:
        raise SystemExit(__doc__)
    src, dst, package = sys.argv[1], sys.argv[2], sys.argv[3]
    label = "Module Metadata"

    res_id = find_xml_resource_id(src)
    print("复用 XML 资源 id: 0x%08x" % res_id)
    manifest = build_manifest(package, label, res_id)

    tmp = dst + ".unsigned"
    with zipfile.ZipFile(src) as z:
        items = [(i, z.read(i.filename)) for i in z.infolist()]
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for info, data in items:
            if info.filename == "AndroidManifest.xml":
                z.writestr(zipfile.ZipInfo("AndroidManifest.xml"), manifest)
            else:
                z.writestr(info, data)

    v1_sign(tmp, dst)
    os.remove(tmp)
    print("已生成 %s (package=%s, manifest %d 字节)" % (dst, package, len(manifest)))


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    main()
