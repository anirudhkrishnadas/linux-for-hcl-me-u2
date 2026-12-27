#!/usr/bin/env python3
"""Builds the start-up file (uImage_recovery) for the HCL ME U2 from the tablet's own firmware.

  python build.py UPDATE_ZIP UIMAGE_RECOVERY OUT [--font FONT.ttf]

UPDATE_ZIP       HCL's update.zip (boot.img in it holds the 2.6.34 kernel)
UIMAGE_RECOVERY  HCL's own uImage_recovery (gives init, adbd, ueventd.rc and a static busybox)
OUT              the file to write

The kernel is not changed. Only the small file system inside it is exchanged, in place, for ours.
The numbers under "this firmware" fit one firmware version; the program stops if yours is different.
Needs Python 3 with Pillow, and 7-Zip (7z) in the PATH.
"""

import argparse
import gzip
import lzma
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib
from PIL import Image, ImageDraw, ImageFont

# --- this firmware: where the packed file system sits inside the unpacked kernels
OFF, LEN = 176128, 1975688  # in boot.img
REC_OFF, REC_LEN = 180224, 1532284  # in uImage_recovery
MOST = 0x800000  # the start-up program loads at most 8 MB
HERE = os.path.dirname(os.path.abspath(__file__))


def unpack(u):
    """uImage -> kernel: 64 bytes of header, then LZMA."""
    if u[:4] != b"\x27\x05\x19\x56":
        sys.exit("not a uImage")
    return lzma.LZMADecompressor(format=lzma.FORMAT_ALONE).decompress(u[64:])


def parse(b):
    """cpio "newc" archive -> [(name, mode, data, device)]."""
    o = 0
    r = []
    while b[o : o + 6] == b"070701":
        h = [int(b[o + 6 + i * 8 : o + 14 + i * 8], 16) for i in range(13)]
        n = b[o + 110 : o + 110 + h[11] - 1].decode()
        p = (o + 110 + h[11] + 3) & ~3
        d = b[p : p + h[6]]
        o = (p + h[6] + 3) & ~3
        if n == "TRAILER!!!":
            break
        r.append((n, h[1], d, (h[9], h[10])))
    return r


def archive(files):
    """[(name, mode, data, device)] -> cpio "newc" archive."""
    out = bytearray()
    for i, (n, m, d, rd) in enumerate(files + [("TRAILER!!!", 0, b"", (0, 0))], 1):
        nm = n.encode() + b"\0"
        h = [i if m else 0, m, 0, 0, 1, 1354950000, len(d), 0, 0, rd[0], rd[1], len(nm), 0]
        out += b"070701" + b"".join(b"%08X" % x for x in h) + nm
        out += bytes(-len(out) % 4)
        out += d
        out += bytes(-len(out) % 4)
    return out


def pictures(font):
    """The still pictures for the start, as raw BGRA pixels packed with gzip."""
    F = lambda s: ImageFont.truetype(font, s) if font else ImageFont.load_default()
    for name, bg, t1, t2 in (
        ("starting", (12, 18, 32), "for the HCL ME U2", "Starting..."),
        ("problem", (150, 20, 20), "Could not start", "Check that the SD card is in, then try again"),
        ("spare", (12, 18, 32), "Spare system", "The main one did not start"),
    ):
        im = Image.new("RGB", (800, 480), bg)
        d = ImageDraw.Draw(im)
        d.text((40, 40), "Unofficial Linux", font=F(54), fill="white")
        d.text((40, 150), t1, font=F(48), fill="white")
        d.text((40, 225), t2, font=F(30), fill="white")
        r, g, b = im.split()
        yield "img/%s.gz" % name, gzip.compress(
            Image.merge("RGBA", (b, g, r, Image.new("L", im.size, 255))).tobytes(), 9
        )


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("update_zip")
    p.add_argument("uimage_recovery")
    p.add_argument("out")
    p.add_argument("--font")
    a = p.parse_args()
    if os.path.exists(a.out):
        sys.exit("That file exists already: " + a.out)
    if os.path.basename(a.out).lower() == "u-boot-aml-ucl.bin":
        sys.exit("Never use that name: the tablet would write the file over its own start-up program.")
    z7 = shutil.which("7z") or shutil.which("7za") or sys.exit("7-Zip (7z) was not found")
    with zipfile.ZipFile(a.update_zip) as z:
        boot = z.read("boot.img")
    raw = bytearray(unpack(boot))
    orig = bytes(raw)
    rec = unpack(open(a.uimage_recovery, "rb").read())
    if (
        raw[OFF : OFF + 6] != b"070701"
        or raw[OFF - 8 : OFF] != bytes(8)
        or rec[REC_OFF : REC_OFF + 6] != b"070701"
    ):
        sys.exit(
            "This is a different firmware version: the file system is not where it was expected. "
            "Nothing was written."
        )
    rec = {n.lstrip("/"): d for n, m, d, r in parse(rec[REC_OFF : REC_OFF + REC_LEN])}
    own = lambda n: open(os.path.join(HERE, n), "rb").read().replace(b"\r\n", b"\n")
    files = []

    def add(n, m, d=b"", rd=(0, 0)):
        files.append((n, m, d, rd))

    for x in "bin sbin dev proc sys tmp sd alp img data system system/bin".split():
        add(x, 0o40755)
    add("dev/console", 0o20600, rd=(5, 1))
    add("dev/null", 0o20666, rd=(1, 3))
    add("init", 0o100755, rec["init"])
    add("sbin/ueventd", 0o120777, b"../init")
    add("sbin/adbd", 0o100755, rec["sbin/adbd"])
    add("ueventd.rc", 0o100644, rec["ueventd.rc"])
    add("bin/busybox", 0o100755, rec["sbin/busybox"])
    add("system/bin/sh", 0o120777, b"/bin/busybox")
    for x in (
        "sh cat ls cp mv rm mkdir mount umount ps dmesg echo sync sleep insmod lsmod gunzip tar top "
        "free df chmod ln head tail grep find kill md5sum"
    ).split():
        add("bin/" + x, 0o120777, b"busybox")
    for x in ("init.rc", "default.prop", "boot.sh", "rescue.sh"):
        add(x, 0o100644, own(x))
    for n, d in pictures(a.font):
        add(n, 0o100644, d)
    out = archive(files)
    print("file system: %d of %d bytes" % (len(out), LEN))
    if len(out) > LEN:
        sys.exit("Too big. It has to fit in the space of the old one.")
    raw[OFF : OFF + LEN] = out + bytes(LEN - len(out))
    # 7-Zip, because Python's LZMA adds an end marker that this U-Boot does not expect
    with tempfile.TemporaryDirectory() as t:
        k = os.path.join(t, "k")
        open(k, "wb").write(raw)
        subprocess.run(
            [z7, "a", "-t7z", "-mf=off", "-mhc=off", "-mmt=1", "-m0=lzma:d=23:lc=3:lp=0:pb=2", k + ".7z", k],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        z = open(k + ".7z", "rb").read()
    c = bytes([0x5D]) + struct.pack("<IQ", 1 << 23, len(raw)) + z[32 : 32 + struct.unpack("<Q", z[12:20])[0]]
    now = int(time.time())
    hdr = lambda hc: struct.pack(
        ">7I4B32s",
        0x27051956,
        hc,
        now,
        len(c),
        0x80008000,
        0x80008000,
        zlib.crc32(c),
        5,
        2,
        2,
        3,
        b"Linux-2.6.34",
    )
    u = hdr(zlib.crc32(hdr(0))) + c
    b = unpack(u)
    g = {n: d for n, m, d, r in parse(b[OFF : OFF + LEN])}
    for what, ok in (
        ("same kind of image", u[28:32] == boot[28:32]),
        ("kernel unchanged", b[:OFF] == orig[:OFF] and b[OFF + LEN :] == orig[OFF + LEN :]),
        ("all files inside", len(g) == len(files)),
        ("small enough", len(u) < MOST),
    ):
        if not ok:
            sys.exit("CHECK FAILED: " + what + ". Nothing was written.")
        print("ok:", what)
    open(a.out, "wb").write(u)
    print("written:", a.out, len(u), "bytes")


if __name__ == "__main__":
    main()
