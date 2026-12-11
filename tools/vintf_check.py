#!/usr/bin/env python3
"""Static VINTF compatibility check: which HALs the system requires but the
vendor image does not provide.

Requirement side : system's /etc/vintf/compatibility_matrix*.xml
Provider side    : vendor's /etc/vintf/manifest*.xml

Handles both HIDL versions ("1.2") and AIDL versions ("3").

Usage:
  vintf_check.py <system_vintf_dir> <vendor_vintf_dir>
"""
import glob
import os
import sys
import xml.etree.ElementTree as ET


def hal_versions(hal):
    return [(v.text or "").strip() for v in hal.findall("version") if (v.text or "").strip()]


def iter_hal_entries(path, patterns):
    for pattern in patterns:
        for f in glob.glob(os.path.join(path, "**", pattern), recursive=True):
            try:
                root = ET.parse(f).getroot()
            except ET.ParseError:
                continue
            for hal in root.iter("hal"):
                name_el = hal.find("name")
                if name_el is None or not (name_el.text or "").strip():
                    continue
                yield hal, name_el.text.strip(), os.path.basename(f)


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    sys_dir, vnd_dir = sys.argv[1], sys.argv[2]

    required = {}
    for hal, name, src in iter_hal_entries(sys_dir, ["compatibility_matrix.device.xml"]):
        if hal.get("optional") == "true":
            continue
        for v in hal_versions(hal) or [""]:
            required[(name, v)] = src

    provided = {}
    for hal, name, src in iter_hal_entries(vnd_dir, ["*.xml"]):
        for v in hal_versions(hal) or [""]:
            provided.setdefault((name, v), src)

    print("system 要求 HAL 条目: %d" % len(required))
    print("vendor 提供 HAL 条目: %d" % len(provided))

    have_by_name = {}
    for (name, v) in provided:
        have_by_name.setdefault(name, set()).add(v)

    missing, version_gap = [], []
    for (name, v), src in sorted(required.items()):
        if (name, v) in provided:
            continue
        if name not in have_by_name:
            missing.append((name, v, src))
        else:
            version_gap.append((name, v, sorted(have_by_name[name]), src))

    print("\n=== 完全缺失 (%d) ===" % len(missing))
    for name, v, src in missing:
        print("  %-62s 需要 %-4s (%s)" % (name, v or "-", src))

    print("\n=== 有 HAL 但版本不匹配 (%d) ===" % len(version_gap))
    for name, v, have, src in version_gap:
        print("  %-62s 需要 %-4s 现有 %s" % (name, v or "-", ",".join(have)))

    print("\n结论: 缺失 %d 项，版本不匹配 %d 项" % (len(missing), len(version_gap)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
