#!/var/jb/usr/bin/python3
"""Install a wheel by extraction, bypassing pip's platform-tag check.

macOS arm64 wheels are not *tagged* as installable on iOS, so ``pip install``
refuses them even though (after fix_native.py) they load fine. This helper
unpacks a wheel straight into a site-packages directory.

It handles the standard wheel layout:

    <name>/...                 package files            -> target/
    <name>-<ver>.dist-info/    metadata                 -> target/
    <name>-<ver>.data/purelib/ ...                     -> target/
    <name>-<ver>.data/platlib/ ...                     -> target/

and ``--rename-ext`` converts ``*.cpython-315-darwin.so`` to
``*.cpython-315-arm64-iphoneos.so`` so CPython's extension suffix list finds it.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import zipfile

EXT_RE = re.compile(r"^(?P<stem>.+)\.cpython-\d+-darwin\.so$")


def rename_ext(root: str, suffix: str) -> int:
    renamed = 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            m = EXT_RE.match(name)
            if not m:
                continue
            src = os.path.join(dirpath, name)
            dst = os.path.join(dirpath, f"{m.group('stem')}{suffix}")
            if os.path.exists(dst):
                os.remove(src)
            else:
                os.replace(src, dst)
            renamed += 1
    return renamed


def install(wheel: str, target: str, suffix: str | None, verbose: bool) -> None:
    os.makedirs(target, exist_ok=True)
    with zipfile.ZipFile(wheel) as zf:
        names = zf.namelist()
        data_dirs: set[str] = set()
        for name in names:
            m = re.match(r"^[^/]+?-\d[^/]*\.data/(purelib|platlib)/", name)
            if m:
                data_dirs.add(name.split(".data/")[0] + ".data")
        for name in names:
            parts = name.split("/")
            if any(name.startswith(d + "/") for d in data_dirs):
                rest = name.split(".data/", 1)[1]
                kind, _, rel = rest.partition("/")
                if kind not in ("purelib", "platlib") or not rel:
                    continue
                dest = os.path.join(target, rel)
            elif name.endswith("/"):
                dest = os.path.join(target, name)
                os.makedirs(dest, exist_ok=True)
                continue
            else:
                dest = os.path.join(target, name)
            os.makedirs(os.path.dirname(dest) or target, exist_ok=True)
            with zf.open(name) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
            mode = zf.getinfo(name).external_attr >> 16
            if mode & 0o111:
                os.chmod(dest, 0o755)
            if verbose:
                print(f"  {rel_display(name)}")

    if suffix:
        renamed = rename_ext(target, suffix)
        if verbose and renamed:
            print(f"  renamed {renamed} extension module(s) to {suffix}")


def rel_display(name: str) -> str:
    return name


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("wheel")
    ap.add_argument("--target", required=True)
    ap.add_argument("--rename-ext", metavar="SUFFIX",
                    help="e.g. .cpython-315-arm64-iphoneos.so")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    install(args.wheel, args.target, args.rename_ext, args.verbose)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
