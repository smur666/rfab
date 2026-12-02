#!/usr/bin/env python3
"""Convert an RFAV-3 clip (.rfav) to RFAV-4 (.rfv4, docs/rfav4_720p_spec_rev4.md) LOSSLESSLY.

Why convert instead of re-encoding from the WebM: the comparison rev3 vs rev4
must change only the container, not the pixels. RFAV-4 crops each frame to its
opaque row band, aligned to 16 rows = exactly the 4:2:0 JPEG MCU height, so the
band's JPEG is cut out of the rev3 JPEG in the DCT domain: every coefficient and
the quantisation tables are bit-identical (only the Huffman tables are rebuilt,
optimised, as ffmpeg does). The mask band is a byte slice of the rev3 mask.

  rev3 frame:  [mask 115,200 B][JPEG 720x1280]
  rev4 record: [mask rows*90 B][pad 512][JPEG 720xrows][pad 512]   (+ REPEAT / blank frames)

Usage:
  python scripts/rfav3_to_rfv4.py in.rfav out.rfv4 [--no-repeat] [--verify]
  python scripts/rfav3_to_rfv4.py --dir sd_stage/avatars/elena/rfav --out-dir out/elena/rfv4 [--verify]

Requires: pip install jpeglib numpy
"""
import argparse
import os
import struct
import sys
import tempfile
import zlib
from pathlib import Path

try:
    import jpeglib
    import numpy as np
except ImportError:
    sys.exit("needs: pip install jpeglib numpy")

ALIGN = 16      # band_align (rows) = 4:2:0 MCU height
SECTOR = 512
HDR = 64
ENTRY = 16
REPEAT = 0x01   # eflags bit 0


def up(n, a):
    return (n + a - 1) // a * a


def read_rfav3(path):
    b = Path(path).read_bytes()
    magic, ver, w, h, fps, flags, n = struct.unpack_from("<4sHHHBBH", b, 0)
    if magic != b"RFAV" or ver != 3:
        raise ValueError(f"{path}: not RFAV-3 (magic {magic!r} version {ver})")
    if flags & 0x04:
        raise ValueError(f"{path}: 4-bit masks are not supported")
    stride, mbytes = w // 8, w * h // 8
    frames = []
    for i in range(n):
        off, jlen, _, _ = struct.unpack_from("<IIII", b, HDR + ENTRY * i)
        frames.append((b[off:off + mbytes], b[off + mbytes:off + mbytes + jlen]))
    return dict(w=w, h=h, fps=fps, flags=flags, stride=stride, frames=frames)


def band_rows(mask, w, h):
    """[first, end) of the opaque rows, snapped out to ALIGN; (0, 0) if blank."""
    rows = np.frombuffer(mask, dtype=np.uint8).reshape(h, w // 8).any(axis=1)
    idx = np.flatnonzero(rows)
    if idx.size == 0:
        return 0, 0
    return int(idx[0]) // ALIGN * ALIGN, up(int(idx[-1]) + 1, ALIGN)


def crop_jpeg(jpeg, first, end, tmp):
    """Lossless DCT-domain row crop. Requires baseline 4:2:0 (Y 2x2, Cb/Cr 1x1)."""
    src, dst = tmp / "in.jpg", tmp / "out.jpg"
    src.write_bytes(jpeg)
    im = jpeglib.read_dct(str(src))
    samp = [list(map(int, r)) for r in im.samp_factor]
    if samp != [[2, 2], [1, 1], [1, 1]]:
        raise ValueError(f"expected 4:2:0 sampling, got {samp}")
    im.Y = im.Y[first // 8:end // 8].copy()
    im.Cb = im.Cb[first // 16:end // 16].copy()
    im.Cr = im.Cr[first // 16:end // 16].copy()
    im.height = end - first
    im.write_dct(str(dst), flags=["+OPTIMIZE_CODING"])
    return dst.read_bytes()


def jpeg_dims(j):
    i = 2
    while i < len(j) - 9:
        if j[i] != 0xFF:
            break
        m = j[i + 1]
        L = struct.unpack(">H", j[i + 2:i + 4])[0]
        if m in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", j[i + 5:i + 9])
            return w, h
        i += 2 + L
    return None


def convert(src, dst, use_repeat=True, verify=False, quiet=False):
    r3 = read_rfav3(src)
    w, h, stride = r3["w"], r3["h"], r3["stride"]
    if w % 16 or h % ALIGN:
        raise ValueError("canvas must be a multiple of 16")
    n = len(r3["frames"])
    table, records = [], []
    stats = dict(rows=[], repeat=0, blank=0, rev3_bytes=0, rev4_bytes=0)
    data_off = up(HDR + n * ENTRY, SECTOR)
    pos = data_off
    prev = None
    with tempfile.TemporaryDirectory(prefix="rfv4_") as td:
        tmp = Path(td)
        for i, (mask, jpeg) in enumerate(r3["frames"]):
            stats["rev3_bytes"] += len(mask) + len(jpeg)
            if use_repeat and i > 0 and prev == (mask, jpeg):
                table.append((0, 0, 0, REPEAT << 24, 0))
                stats["repeat"] += 1
                continue
            prev = (mask, jpeg)
            first, end = band_rows(mask, w, h)
            rows = end - first
            if rows == 0:
                table.append((0, 0, 0, 0, 0))  # blank: background only
                stats["blank"] += 1
                stats["rows"].append(0)
                continue
            mband = mask[first * stride:end * stride]
            jband = crop_jpeg(jpeg, first, end, tmp)
            if jpeg_dims(jband) != (w, rows):
                raise ValueError(f"frame {i}: cropped JPEG dims {jpeg_dims(jband)} != {w}x{rows}")
            if len(jband) >= 1 << 24:
                raise ValueError(f"frame {i}: JPEG too large")
            rec = mband + bytes(up(len(mband), SECTOR) - len(mband)) + jband + bytes(up(len(jband), SECTOR) - len(jband))
            crc = zlib.crc32(mband + jband) & 0xFFFFFFFF
            table.append((pos // SECTOR, first, rows, len(jband), crc))
            records.append(rec)
            pos += len(rec)
            stats["rows"].append(rows)
            stats["rev4_bytes"] += len(rec)
            if verify:
                tv = tmp / "v.jpg"
                tv.write_bytes(jband); a = jpeglib.read_dct(str(tv))
                tv.write_bytes(jpeg);  b = jpeglib.read_dct(str(tv))
                ok = (np.array_equal(a.Y, b.Y[first // 8:end // 8]) and
                      np.array_equal(a.Cb, b.Cb[first // 16:end // 16]) and
                      np.array_equal(a.Cr, b.Cr[first // 16:end // 16]) and
                      np.array_equal(a.qt, b.qt))
                if not ok:
                    raise ValueError(f"frame {i}: DCT coefficients differ after crop")

    content = [e for e in table if e[2] > 0]
    max_rows = max((e[2] for e in content), default=0)
    max_mask = max((up(e[2] * stride, SECTOR) for e in content), default=0)
    max_jpeg = max((up(e[3] & 0xFFFFFF, SECTOR) for e in content), default=0)
    max_rec = max((len(r) for r in records), default=0)
    hdr = bytearray(HDR)
    struct.pack_into("<4sHHHBBHBB", hdr, 0, b"RFAV", 4, w, h, r3["fps"],
                     (r3["flags"] & 0x01) | 0x02, n, ALIGN, 1)  # loop|has_mask; orientation N=1 (CW)
    struct.pack_into("<IIII", hdr, 16, HDR, data_off, pos - data_off, 0)
    struct.pack_into("<HHIII", hdr, 32, max_rows, 0, max_mask, max_jpeg, max_rec)
    struct.pack_into("<I", hdr, 28, zlib.crc32(bytes(hdr)) & 0xFFFFFFFF)
    with open(dst, "wb") as f:
        f.write(hdr)
        for sector, first, rows, len_flags, crc in table:
            f.write(struct.pack("<IHHII", sector, first, rows, len_flags, crc))
        f.write(bytes(data_off - f.tell()))
        for rec in records:
            f.write(rec)
    rows = stats["rows"]
    s = dict(frames=n, content=len(content), repeat=stats["repeat"], blank=stats["blank"],
             f_mean=(sum(rows) / len(rows) / h) if rows else 0.0,
             f_max=max_rows / h, rev3_bytes=stats["rev3_bytes"], rev4_bytes=stats["rev4_bytes"],
             rev3_file=os.path.getsize(src), rev4_file=os.path.getsize(dst))
    if not quiet:
        print(f"{Path(src).name} -> {Path(dst).name}: {n} frames ({s['repeat']} REPEAT, {s['blank']} blank) "
              f"band f mean {s['f_mean']:.2f} max {s['f_max']:.2f}; per-frame SD bytes "
              f"{s['rev3_bytes'] / n / 1024:.0f} -> {s['rev4_bytes'] / max(1, s['content']) / 1024:.0f} KB; "
              f"file {s['rev3_file'] / 1048576:.1f} -> {s['rev4_file'] / 1048576:.1f} MB")
    return s


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", nargs="?")
    ap.add_argument("dst", nargs="?")
    ap.add_argument("--dir", help="convert every .rfav in this folder")
    ap.add_argument("--out-dir", help="output folder for --dir")
    ap.add_argument("--no-repeat", action="store_true", help="never emit REPEAT frames")
    ap.add_argument("--verify", action="store_true", help="check every band's DCT coefficients against rev3")
    a = ap.parse_args()
    if a.dir:
        out = Path(a.out_dir or a.dir)
        out.mkdir(parents=True, exist_ok=True)
        tot = dict(rev3_file=0, rev4_file=0)
        for p in sorted(Path(a.dir).glob("*.rfav")):
            s = convert(p, out / (p.stem + ".rfv4"), not a.no_repeat, a.verify)
            for k in tot:
                tot[k] += s[k]
        print(f"total {tot['rev3_file'] / 1048576:.1f} MB -> {tot['rev4_file'] / 1048576:.1f} MB")
    elif a.src and a.dst:
        convert(a.src, a.dst, not a.no_repeat, a.verify)
    else:
        ap.error("give SRC DST, or --dir")


if __name__ == "__main__":
    main()
