#!/usr/bin/env python3
"""Validate an RFAV-4 (.rfv4) file against docs/rfav4_720p_spec_rev4.md, independently of the writer.

Checks the header (magic/version/dims/flags/CRC/offsets), every frame-table entry
(section 2.2 + the section 5.2 open-time checks + section 9 "reader must reject"),
header maxima, back-to-back records, frame CRCs and JPEG dimensions.
With --rfav it also checks the clip against its RFAV-3 source: mask band identical
to the rev3 mask rows, and no opaque pixel outside the band.

Usage:
  python scripts/rfv4_check.py clip.rfv4 [--rfav clip.rfav]
  python scripts/rfv4_check.py --dir out/elena/rfv4 [--rfav-dir sd_stage/avatars/elena/rfav]
"""
import argparse
import struct
import sys
import zlib
from pathlib import Path


def up(n, a):
    return (n + a - 1) // a * a


def jpeg_dims(j):
    i = 2
    while i < len(j) - 9 and j[i] == 0xFF:
        m = j[i + 1]
        L = struct.unpack(">H", j[i + 2:i + 4])[0]
        if m in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", j[i + 5:i + 9])
            return w, h
        i += 2 + L
    return None


def rev3_masks(p):
    b = Path(p).read_bytes()
    n, = struct.unpack_from("<H", b, 12)
    w, h = struct.unpack_from("<HH", b, 6)
    mb = w * h // 8
    return [b[o:o + mb] for o, _, _, _ in (struct.unpack_from("<IIII", b, 64 + 16 * i) for i in range(n))]


def check(path, rfav=None):
    b = Path(path).read_bytes()
    err = []
    magic, ver, W, H, fps, fl, N, A, orient = struct.unpack_from("<4sHHHBBHBB", b, 0)
    tbo, dofs, dsz, crc = struct.unpack_from("<IIII", b, 16)
    maxrows, _, mmask, mjpeg, mrec = struct.unpack_from("<HHIII", b, 32)
    h = bytearray(b[:64]); struct.pack_into("<I", h, 28, 0)
    if magic != b"RFAV" or ver != 4: err.append("bad magic/version")
    if W % 16 or A < 16 or H % A: err.append("bad canvas/band_align")
    if not fl & 2: err.append("has_mask clear")
    if fl & 4: err.append("4-bit mask (POC players reject)")
    if not 1 <= N <= 4096 or not 1 <= fps <= 60: err.append("frame_count/fps out of range")
    if crc and zlib.crc32(bytes(h)) & 0xFFFFFFFF != crc: err.append("header CRC mismatch")
    if tbo != 64 or dofs % 512 or dofs < 64 + N * 16: err.append("bad table/data offsets")
    if orient & 0xF0: err.append("stored_orientation reserved bits set")
    masks = rev3_masks(rfav) if rfav else None
    if masks is not None and len(masks) != N: err.append(f"frame count {N} != rev3 {len(masks)}")
    stride = W // 8
    prev_end = dofs
    content = 0
    for i in range(N):
        sec, first, rows, lf, fcrc = struct.unpack_from("<IHHII", b, 64 + 16 * i)
        jl, ef = lf & 0xFFFFFF, lf >> 24
        if ef & ~1: err.append(f"{i}: reserved eflags set")
        if ef & 1:
            if i == 0 or sec or first or rows or jl: err.append(f"{i}: invalid REPEAT")
            continue
        if first % A or rows % A or first + rows > H: err.append(f"{i}: band misaligned/out of canvas")
        if (rows == 0) != (jl == 0): err.append(f"{i}: row_count/jpeg_len blank rule")
        if rows == 0:
            if masks and any(masks[i]): err.append(f"{i}: blank frame but rev3 has opaque pixels")
            continue
        content += 1
        mlen = rows * stride
        rl = up(mlen, 512) + up(jl, 512)
        off = sec * 512
        if off < dofs or off + rl > dofs + dsz: err.append(f"{i}: record outside data region")
        if rows > maxrows or rl > mrec or up(mlen, 512) > mmask or up(jl, 512) > mjpeg:
            err.append(f"{i}: exceeds header maxima")
        if off != prev_end: err.append(f"{i}: record not back-to-back (writer SHOULD)")
        prev_end = off + rl
        m = b[off:off + mlen]
        j = b[off + up(mlen, 512):off + up(mlen, 512) + jl]
        if fcrc and zlib.crc32(m + j) & 0xFFFFFFFF != fcrc: err.append(f"{i}: frame CRC mismatch")
        if jpeg_dims(j) != (W, rows): err.append(f"{i}: JPEG dims {jpeg_dims(j)} != {W}x{rows}")
        if masks:
            m3 = masks[i]
            if m3[first * stride:(first + rows) * stride] != m: err.append(f"{i}: mask band != rev3 rows")
            if any(m3[:first * stride]) or any(m3[(first + rows) * stride:]):
                err.append(f"{i}: opaque pixel outside band")
    if prev_end != dofs + dsz: err.append("frame_data_size mismatch")
    return err, dict(frames=N, content=content, max_band_rows=maxrows, max_record=mrec, bytes=len(b))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="?")
    ap.add_argument("--rfav", help="RFAV-3 source of FILE")
    ap.add_argument("--dir", help="check every .rfv4 here")
    ap.add_argument("--rfav-dir", help="RFAV-3 sources for --dir (matched by name)")
    a = ap.parse_args()
    jobs = []
    if a.dir:
        for p in sorted(Path(a.dir).glob("*.rfv4")):
            src = Path(a.rfav_dir) / (p.stem + ".rfav") if a.rfav_dir else None
            jobs.append((p, src if src and src.exists() else None))
    elif a.file:
        jobs.append((Path(a.file), a.rfav))
    else:
        ap.error("give FILE or --dir")
    bad = 0
    for p, src in jobs:
        err, info = check(p, src)
        bad += bool(err)
        print(f"{p.name}: {'VALID' if not err else 'INVALID'} {info}" + ("" if not err else "\n  " + "\n  ".join(err[:10])))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
