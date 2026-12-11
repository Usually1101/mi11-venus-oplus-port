#!/usr/bin/env python3
"""Patch a ColorOS system tree so it can boot on a foreign vendor (venus).

Two patches:
  1. /system/etc/vintf/compatibility_matrix.device.xml
     Mark as optional every <hal> whose name the vendor image does not provide.
     Without this the VINTF check aborts at boot with 200+ missing HALs.
  2. /system/build.prop
     Claim the target device identity (ro.product.device etc.).

Usage:
  patch_cos_for_venus.py --tree <extracted system root> --vendor-vintf <dir>
                         [--device venus] [--model "Mi 11"] [--brand Xiaomi]
"""
import argparse
import glob
import os
import re
import sys
import xml.etree.ElementTree as ET

PROPS = {
    "ro.product.device": "venus",
    "ro.product.name": "venus",
    "ro.build.product": "venus",
    "ro.product.model": "Mi 11",
    "ro.product.brand": "Xiaomi",
    "ro.product.manufacturer": "Xiaomi",
}


def vendor_hal_names(vintf_dir):
    names = set()
    for f in glob.glob(os.path.join(vintf_dir, "**", "*.xml"), recursive=True):
        try:
            root = ET.parse(f).getroot()
        except ET.ParseError:
            continue
        for hal in root.iter("hal"):
            n = hal.find("name")
            if n is not None and (n.text or "").strip():
                names.add(n.text.strip())
    return names


def find_one(pattern, what):
    hits = glob.glob(pattern, recursive=True)
    if not hits:
        raise SystemExit("找不到 %s（pattern: %s）" % (what, pattern))
    return hits[0]


def patch_matrix(tree, provided):
    path = find_one(os.path.join(tree, "**", "compatibility_matrix.device.xml"),
                    "compatibility_matrix.device.xml")

    ET.register_namespace("", "http://schemas.android.com/apk/res/android")
    tree_xml = ET.parse(path)
    root = tree_xml.getroot()

    total = changed = 0
    for hal in root.iter("hal"):
        n = hal.find("name")
        if n is None or not (n.text or "").strip():
            continue
        total += 1
        name = n.text.strip()
        if name in provided:
            continue
        if hal.get("optional") != "true":
            hal.set("optional", "true")
            changed += 1

    tree_xml.write(path, encoding="utf-8", xml_declaration=True)
    return path, total, changed


def patch_build_prop(tree, props):
    path = find_one(os.path.join(tree, "**", "system", "build.prop"), "system/build.prop")

    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()

    out, seen = [], set()
    changed = []
    for line in lines:
        m = re.match(r"^\s*([A-Za-z0-9_.\-]+)\s*=\s*(.*)$", line)
        if m and m.group(1) in props:
            key = m.group(1)
            seen.add(key)
            new = "%s=%s" % (key, props[key])
            if line != new:
                changed.append((key, m.group(2), props[key]))
            out.append(new)
        else:
            out.append(line)
    for key, val in props.items():
        if key not in seen:
            out.append("%s=%s" % (key, val))
            changed.append((key, "(无)", val))

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    return path, changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", required=True)
    ap.add_argument("--vendor-vintf", required=True)
    ap.add_argument("--device", default="venus")
    ap.add_argument("--model", default="Mi 11")
    ap.add_argument("--brand", default="Xiaomi")
    args = ap.parse_args()

    props = dict(PROPS)
    props.update({"ro.product.device": args.device, "ro.product.name": args.device,
                  "ro.build.product": args.device, "ro.product.model": args.model,
                  "ro.product.brand": args.brand, "ro.product.manufacturer": args.brand})

    provided = vendor_hal_names(args.vendor_vintf)
    print("vendor 提供的 HAL 名称: %d" % len(provided))

    path, total, changed = patch_matrix(args.tree, provided)
    print("\n[1] %s" % path)
    print("    <hal> 条目 %d 个，标记为 optional: %d 个" % (total, changed))

    path, changes = patch_build_prop(args.tree, props)
    print("\n[2] %s" % path)
    for key, old, new in changes:
        print("    %-28s %-30s -> %s" % (key, old, new))
    print("\n完成。下一步用 mkfs.erofs 重建镜像（--fs-config-file/--file-contexts 见 config/）。")


if __name__ == "__main__":
    main()
