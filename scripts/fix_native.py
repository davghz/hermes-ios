#!/var/jb/usr/bin/python3
"""Prepare a macOS arm64 Mach-O bundle for loading under iOS on older CPUs.

Three independent fixes, all idempotent:

1. **Platform retag.**  ``LC_BUILD_VERSION`` platform macOS(1)/maccatalyst(6)
   -> iOS(2), minos raised to iOS 15.0.  ``LC_VERSION_MIN_MACOSX`` is rewritten
   to ``LC_VERSION_MIN_IPHONEOS``.  Without this dyld reports
   ``incompatible platform (have (macOS), need (iOS))``.

2. **ARMv8.3+/8.4 instructions.**  Rust wheels use RCpc/LSE2 atomics that an
   A11 (iPhone 8/X) cannot execute; the first import dies with ``SIGILL``.
   Patch them to ARMv8.2 equivalents:

       LDAPUR* -> LDUR*   STLUR* -> STUR*   LDAPR* -> LDAR*

   Only applied when the running CPU lacks RCpc (``hw.optional.arm.FEAT_LRCPC``
   is 0) unless ``--force`` is passed — on A12+ the native instructions are
   faster and already legal.

3. **dylib paths.**  macOS wheels link
   ``.../CoreFoundation.framework/Versions/A/CoreFoundation``; iOS ships
   ``.../CoreFoundation.framework/CoreFoundation``.  Rewritten in place when
   the replacement is not longer than the original.

Every changed file is re-signed with ``ldid -S`` (the jailbreak ad-hoc signer).
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import struct
import subprocess
import sys

MH_MAGIC_64 = 0xFEEDFACF
MH_MAGIC_32 = 0xFEEDFACE
FAT_MAGIC = 0xCAFEBABE
FAT_MAGIC_64 = 0xCAFEBABF

MH_PIE = 0x200000

LC_SEGMENT_64 = 0x19
LC_LOAD_DYLIB = 0xC
LC_ID_DYLIB = 0xD
LC_LOAD_WEAK_DYLIB = 0x18 | 0x80000000
LC_REEXPORT_DYLIB = 0x1F | 0x80000000
LC_LAZY_LOAD_DYLIB = 0x20
LC_LOAD_UPWARD_DYLIB = 0x23 | 0x80000000
LC_BUILD_VERSION = 0x32
LC_VERSION_MIN_MACOSX = 0x24
LC_VERSION_MIN_IPHONEOS = 0x25

PLATFORM_MACOS = 1
PLATFORM_IOS = 2
IOS_MINOS = 0x000F0000  # 15.0

LOAD_CMDS = {
    LC_LOAD_DYLIB,
    LC_ID_DYLIB,
    LC_LOAD_WEAK_DYLIB,
    LC_REEXPORT_DYLIB,
    LC_LAZY_LOAD_DYLIB,
    LC_LOAD_UPWARD_DYLIB,
}

DYLIB_REWRITES = {
    b"/System/Library/Frameworks/CoreFoundation.framework/Versions/A/CoreFoundation":
        b"/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation",
    b"/System/Library/Frameworks/IOKit.framework/Versions/A/IOKit":
        b"/System/Library/Frameworks/IOKit.framework/IOKit",
    b"/System/Library/Frameworks/Security.framework/Versions/A/Security":
        b"/System/Library/Frameworks/Security.framework/Security",
}

# --- ARMv8.3 RCpc families -------------------------------------------------
# Variable fields: Rt (bits 0-4), Rn (bits 5-9), imm9 (bits 12-20).
# So the mask that keeps the opcode is ~0x1FF3FF == 0xFFE00C00.
UNSCALED_MASK = 0xFFE00C00          # LDAPUR*/STLUR*
UNSCALED_XOR = 0x21000000           # -> LDUR*/STUR*
REG_MASK = 0xFFFFFC00               # LDAPR* (Rt + Rn variable)
REG_XOR = 0x30603C00                # -> LDAR*

# One representative encoding per family (see docs/HOW-IT-WORKS.md).
UNSCALED_FAMILIES = (
    0xD9410109,  # ldapur x
    0x99410109,  # ldapur w
    0x19410109,  # ldapurb
    0x59410109,  # ldapurh
    0x19810109,  # ldapursb x
    0x19C10109,  # ldapursb w
    0x59810109,  # ldapursh x
    0x59C10109,  # ldapursh w
    0xD9010109,  # stlur x
    0x99010109,  # stlur w
    0x19010109,  # stlurb
    0x59010109,  # stlurh
)
REG_FAMILIES = (
    0xF8BFC109,  # ldapr x
    0xB8BFC109,  # ldapr w
    0x38BFC109,  # ldaprb
    0x78BFC109,  # ldaprh
)

UNSCALED_TABLE = tuple((UNSCALED_MASK, w & UNSCALED_MASK, UNSCALED_XOR) for w in UNSCALED_FAMILIES)
REG_TABLE = tuple((REG_MASK, w & REG_MASK, REG_XOR) for w in REG_FAMILIES)


def cpu_has_rcpc() -> bool:
    """True when the device supports ARMv8.3 RCpc (A12 and newer)."""
    try:
        out = subprocess.run(
            ["sysctl", "-n", "hw.optional.arm.FEAT_LRCPC"],
            capture_output=True, text=True, check=False,
        ).stdout.strip()
        return out == "1"
    except OSError:
        return False


def ldid_sign(path: str) -> None:
    ldid = shutil.which("ldid") or "/var/jb/usr/bin/ldid"
    if not os.path.exists(ldid):
        print(f"  ! ldid not found; {os.path.basename(path)} left unsigned", file=sys.stderr)
        return
    subprocess.run([ldid, "-S", path], check=False, capture_output=True)


def is_macho(data: bytes) -> bool:
    if len(data) < 32:
        return False
    return struct.unpack_from("<I", data, 0)[0] in (MH_MAGIC_64, MH_MAGIC_32)


def is_fat(data: bytes) -> bool:
    if len(data) < 8:
        return False
    return struct.unpack_from(">I", data, 0)[0] in (FAT_MAGIC, FAT_MAGIC_64)


def sections(data: bytearray):
    """Yield (sectname, segname, file_offset, size) for a thin 64-bit image."""
    ncmds = struct.unpack_from("<I", data, 16)[0]
    off = 32
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", data, off)
        if cmd == LC_SEGMENT_64:
            nsects = struct.unpack_from("<I", data, off + 64)[0]
            so = off + 72
            for _ in range(nsects):
                sectname = bytes(data[so:so + 16]).split(b"\0")[0].decode("latin1")
                segname = bytes(data[so + 16:so + 32]).split(b"\0")[0].decode("latin1")
                size_ = struct.unpack_from("<Q", data, so + 40)[0]
                offset = struct.unpack_from("<I", data, so + 48)[0]
                yield sectname, segname, offset, size_
                so += 80
        off += size


def retag_platform(data: bytearray) -> int:
    """Return the number of load commands changed."""
    changed = 0
    ncmds = struct.unpack_from("<I", data, 16)[0]
    off = 32
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", data, off)
        if cmd == LC_BUILD_VERSION:
            platform = struct.unpack_from("<I", data, off + 8)[0]
            if platform in (PLATFORM_MACOS, 6):  # macOS or Mac Catalyst
                struct.pack_into("<I", data, off + 8, PLATFORM_IOS)
                struct.pack_into("<I", data, off + 12, IOS_MINOS)
                changed += 1
        elif cmd == LC_VERSION_MIN_MACOSX:
            struct.pack_into("<I", data, off, LC_VERSION_MIN_IPHONEOS)
            struct.pack_into("<I", data, off + 8, IOS_MINOS)
            changed += 1
        off += size
    return changed


def rewrite_dylibs(data: bytearray) -> int:
    changed = 0
    ncmds = struct.unpack_from("<I", data, 16)[0]
    off = 32
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", data, off)
        if cmd in LOAD_CMDS:
            name_off = struct.unpack_from("<I", data, off + 8)[0]
            start = off + name_off
            end = data.index(b"\0", start)
            old = bytes(data[start:end])
            new = DYLIB_REWRITES.get(old)
            if new and len(new) <= len(old):
                data[start:start + len(new)] = new
                for i in range(start + len(new), end):
                    data[i] = 0
                changed += 1
        off += size
    return changed


def patch_text(data: bytearray, verbose: bool = False) -> int:
    patched = 0
    for sectname, segname, offset, size in sections(data):
        if segname != "__TEXT" or sectname not in ("__text", "__text_exec"):
            continue
        for i in range(0, size & ~3, 4):
            p = offset + i
            word = struct.unpack_from("<I", data, p)[0]
            for mask, fixed, xor in UNSCALED_TABLE:
                if (word & mask) == fixed:
                    struct.pack_into("<I", data, p, word ^ xor)
                    patched += 1
                    if verbose:
                        print(f"    {p:#x} {word:#010x} -> {word ^ xor:#010x}")
                    break
            else:
                for mask, fixed, xor in REG_TABLE:
                    if (word & mask) == fixed:
                        struct.pack_into("<I", data, p, word ^ xor)
                        patched += 1
                        if verbose:
                            print(f"    {p:#x} {word:#010x} -> {word ^ xor:#010x}")
                        break
    return patched


def process_thin(path: str, *, patch_cpu: bool, verbose: bool) -> tuple[int, int, int]:
    with open(path, "rb") as f:
        raw = f.read()
    if not is_macho(raw):
        return (0, 0, 0)
    data = bytearray(raw)
    plat = retag_platform(data)
    dylib = rewrite_dylibs(data)
    inst = patch_text(data, verbose) if patch_cpu else 0
    if plat or dylib or inst:
        with open(path, "wb") as f:
            f.write(data)
        ldid_sign(path)
    return (plat, dylib, inst)


def thin_fat(path: str) -> bool:
    """Replace a fat binary with its arm64 slice. Returns True if thinned."""
    with open(path, "rb") as f:
        head = f.read(8)
    if not is_fat(head):
        return False
    lipo = shutil.which("lipo") or "/var/jb/var/mobile/jb-harness/toolchain/bin/lipo"
    tmp = path + ".thin"
    result = subprocess.run([lipo, "-thin", "arm64", path, "-output", tmp],
                            capture_output=True, text=True)
    if result.returncode != 0:
        print(f"  ! lipo failed for {path}: {result.stderr.strip()}", file=sys.stderr)
        return False
    os.replace(tmp, path)
    return True


EXT_RE = re.compile(r"^(?P<stem>.+)\.cpython-\d+-darwin\.so$")


def rename_ext(root: str, suffix: str, verbose: bool = False) -> int:
    """Rename ``*.cpython-3XX-darwin.so`` to the iOS extension suffix.

    CPython only loads suffixes listed in ``importlib.machinery.EXTENSION_SUFFIXES``
    (here ``.cpython-315-arm64-iphoneos.so`` plus ``.abi3.so``). A
    ``-darwin.so`` file is invisible to the importer, so a package with an
    optional C accelerator silently falls back to pure Python. Renaming makes
    the accelerator load.
    """
    renamed = 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            match = EXT_RE.match(name)
            if not match:
                continue
            src = os.path.join(dirpath, name)
            dst = os.path.join(dirpath, f"{match.group('stem')}{suffix}")
            if os.path.exists(dst):
                os.remove(src)
            else:
                os.replace(src, dst)
            renamed += 1
            if verbose:
                print(f"  renamed {os.path.relpath(src, root)}")
    return renamed


def iter_so_files(root: str):
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            if name.endswith(".so"):
                yield os.path.join(dirpath, name)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", help="files or directories to process")
    parser.add_argument("--force", action="store_true",
                        help="patch ARMv8.3 instructions even if the CPU supports them")
    parser.add_argument("--rename-ext", metavar="SUFFIX", default=None,
                        help="rename *.cpython-3XX-darwin.so to SUFFIX "
                             "(e.g. .cpython-315-arm64-iphoneos.so) for directories")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    patch_cpu = args.force or not cpu_has_rcpc()
    if not patch_cpu:
        print("CPU supports RCpc (A12+); leaving atomics as built.")

    # Rename before collecting targets: new names still end in .so, but doing
    # it first keeps the reported paths consistent.
    renamed_total = 0
    for path in args.paths:
        if args.rename_ext and os.path.isdir(path):
            count = rename_ext(path, args.rename_ext, verbose=args.verbose)
            renamed_total += count
    if renamed_total:
        print(f"Renamed {renamed_total} extension module(s) to {args.rename_ext}")

    totals = [0, 0, 0]
    targets: list[str] = []
    for path in args.paths:
        if os.path.isdir(path):
            targets.extend(iter_so_files(path))
        else:
            targets.append(path)

    for path in targets:
        if thin_fat(path):
            print(f"  thinned {path}")
        plat, dylib, inst = process_thin(path, patch_cpu=patch_cpu, verbose=args.verbose)
        if plat or dylib or inst:
            bits = []
            if plat:
                bits.append(f"platform x{plat}")
            if dylib:
                bits.append(f"dylibs x{dylib}")
            if inst:
                bits.append(f"instructions x{inst}")
            print(f"  {os.path.relpath(path)}: {', '.join(bits)}")
        totals[0] += plat
        totals[1] += dylib
        totals[2] += inst

    print(f"Done: {len(targets)} file(s); platform={totals[0]} "
          f"dylibs={totals[1]} instructions={totals[2]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
