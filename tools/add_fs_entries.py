#!/usr/bin/env python3
"""Append fs_config / file_contexts entries for a newly merged subtree.

mkfs.erofs refuses to build when a file is missing from the canned fs_config, so
after merging e.g. my_product into the system tree we must register every new
path.

Usage:
  add_fs_entries.py <tree_root> <config_dir> <subdir> [--label system_file]
"""
import argparse
import os
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tree_root", help="extraction root, e.g. C:/Temp/v8_sys/system")
    ap.add_argument("config_dir", help="dir containing *_fs_config / *_file_contexts")
    ap.add_argument("subdir", help="newly merged subdir name, e.g. my_product")
    ap.add_argument("--label", default="system_file")
    ap.add_argument("--prefix", default="system", help="fs_config path prefix (source dir name)")
    ap.add_argument("--mount", default="/system", help="file_contexts mount prefix")
    args = ap.parse_args()

    fs_cfg = os.path.join(args.config_dir, "system_fs_config")
    fctx = os.path.join(args.config_dir, "system_file_contexts")

    have_cfg = set()
    with open(fs_cfg, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = line.split()
            if parts:
                have_cfg.add(parts[0])

    have_ctx = set()
    with open(fctx, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = line.split()
            if parts:
                have_ctx.add(parts[0])

    base = os.path.join(args.tree_root, args.subdir)
    if not os.path.isdir(base):
        raise SystemExit("目录不存在: %s" % base)

    cfg_new, ctx_new = [], []
    for root, dirs, files in os.walk(base):
        rel_root = os.path.relpath(root, args.tree_root).replace(os.sep, "/")
        for name in dirs + files:
            rel = rel_root + "/" + name
            key = args.prefix + "/" + rel
            if key not in have_cfg:
                mode = "0755" if name in dirs else "0644"
                cfg_new.append("%s 0 0 %s" % (key, mode))
                have_cfg.add(key)
            mkey = args.mount + "/" + rel
            if mkey not in have_ctx:
                ctx_new.append("%s u:object_r:%s:s0" % (mkey, args.label))
                have_ctx.add(mkey)

    with open(fs_cfg, "a", encoding="utf-8") as f:
        f.write("\n".join(cfg_new) + "\n")
    with open(fctx, "a", encoding="utf-8") as f:
        f.write("\n".join(ctx_new) + "\n")

    print("追加 fs_config %d 条, file_contexts %d 条" % (len(cfg_new), len(ctx_new)))


if __name__ == "__main__":
    sys.exit(main())
