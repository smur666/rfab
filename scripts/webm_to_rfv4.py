#!/usr/bin/env python3
"""webm_to_rfv4.py — transparent WebM (VP8/VP9 + alpha) -> Tab5 avatar clip files.

For every input WebM it writes, named by the animation STATE only (avatar prefix
stripped, e.g. elena__copy__idle.webm / neko_voss_idle.webm -> idle):

    <out>/rfv4/<state>.rfv4            RFAV-4 video (docs/rfav4_720p_spec_rev4.md)
    <out>/34k_opus/<state>.34k.opus    34 kbps mono Ogg Opus (what the firmware plays)
    <out>/48k_opus/<state>.48k.opus    48 kbps spare, only with --opus 34,48

i.e. <out> is an avatar folder laid out like the SD card's /avatars/<name>/.

Video path = the rev3 encoder (webm_to_rfav_portrait.py) plus a lossless crop:
  1. ffmpeg decodes the WebM WITH alpha at --fps, rotation baked in (--rotate cw),
  2. each frame is JPEG-encoded full-canvas exactly as rev3 does (mjpeg -q:v 8,
     yuvj420p) and the 1-bit mask is alpha > 128,
  3. each frame is cut to its opaque row band, snapped to 16 rows (= the 4:2:0
     MCU height), in the DCT domain — bit-identical to cropping the rev3 frame
     (shared code: rfav3_to_rfv4.py). Pixel-identical frames become REPEAT,
     fully transparent frames become blank (background only).
The file is then checked with rfv4_check.py.

Examples (PowerShell, from the repo root):
  # a whole avatar folder -> assets\\elena\\rfv4\\*.rfv4 + assets\\elena\\34k_opus\\*.34k.opus
  python scripts\\webm_to_rfv4.py assets\\elena
  # straight into an SD staging tree
  python scripts\\webm_to_rfv4.py assets\\neko_voss -o sd_stage\\avatars\\neko_voss
  # one file, explicit output (the old per-file loop style)
  python scripts\\webm_to_rfv4.py C:\\in\\elena__copy__idle.webm C:\\out\\rfv4\\idle.rfv4
  # options
  python scripts\\webm_to_rfv4.py assets\\elena --ffmpeg C:\\ffmpeg\\ffmpeg.exe --strip-prefix elena__copy__ --opus 34,48
  python scripts\\webm_to_rfv4.py assets\\elena --no-video        (audio only)

Requires: ffmpeg + ffprobe (with libvpx and libopus), pip install jpeglib numpy
"""
import argparse
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
try:
    import numpy as np
    from rfav3_to_rfv4 import ALIGN, SECTOR, HDR, ENTRY, REPEAT, up, band_rows, crop_jpeg, jpeg_dims
    from rfv4_check import check as rfv4_check
except ImportError as e:
    sys.exit(f"{e}\nneeds: pip install jpeglib numpy  (and rfav3_to_rfv4.py / rfv4_check.py next to this script)")

ROTATE = {"none": "", "cw": "transpose=1", "ccw": "transpose=2"}
ORIENT = {"none": 0, "cw": 1, "ccw": 3}  # header stored_orientation N (quarter turns CW)


# ---------------------------------------------------------------- ffmpeg tools
def find_tools(ffmpeg_arg):
    """ffmpeg/ffprobe: --ffmpeg (file or folder), else C:\\ffmpeg, else PATH."""
    exe = ".exe" if os.name == "nt" else ""
    cands = []
    if ffmpeg_arg:
        p = Path(ffmpeg_arg)
        cands.append(p / f"ffmpeg{exe}" if p.is_dir() else p)
    cands += [Path(r"C:\ffmpeg\ffmpeg.exe"), Path(r"C:\ffmpeg\bin\ffmpeg.exe")]
    for c in cands:
        if c.is_file():
            probe = c.with_name(c.name.replace("ffmpeg", "ffprobe"))
            return str(c), str(probe) if probe.is_file() else (shutil.which("ffprobe") or "ffprobe")
    if ffmpeg_arg:
        sys.exit(f"--ffmpeg {ffmpeg_arg}: ffmpeg not found there")
    ff = shutil.which("ffmpeg")
    if not ff:
        sys.exit("ffmpeg not found: pass --ffmpeg C:\\path\\to\\ffmpeg.exe")
    return ff, shutil.which("ffprobe") or "ffprobe"


def run(cmd, verbose=False):
    if verbose:
        print("  >", " ".join(map(str, cmd)))
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"command failed ({r.returncode}): {' '.join(map(str, cmd))}\n{r.stderr[-2000:]}")
    return r


def probe(ffprobe, webm):
    """(video codec, has_audio) of the WebM."""
    r = run([ffprobe, "-v", "error", "-show_entries", "stream=codec_type,codec_name",
             "-of", "csv=p=0", str(webm)])
    vcodec, audio = None, False
    for line in r.stdout.split():
        parts = line.split(",")
        if "video" in parts and vcodec is None:
            vcodec = parts[0] if parts[0] != "video" else parts[1]
        if "audio" in parts:
            audio = True
    return vcodec, audio


# ---------------------------------------------------------------- naming
def state_name(webm, strip_prefixes, avatar):
    """Animation state name from the file name, avatar prefix removed.
    --strip-prefix wins; otherwise the avatar name (--avatar, or the input's folder
    name) is removed along with separators and a 'copy__' marker:
      elena__copy__idle -> idle,  neko_voss_idle -> idle."""
    stem = webm.stem
    for p in strip_prefixes:
        if p and stem.startswith(p):
            return stem[len(p):]
    if strip_prefixes:  # explicit prefixes given and none matched: keep the name
        return stem
    name = stem
    av = avatar or webm.parent.name
    if av and name.lower().startswith(av.lower()):
        name = name[len(av):].lstrip("_-. ")
        if name.lower().startswith("copy__"):
            name = name[6:]
    return name or stem


# ---------------------------------------------------------------- video
def decode_frames(ff, webm, vcodec, work, fps, q, rotate, verbose):
    """RGBA PNGs (rotation baked in) -> full-canvas JPEGs + 1-bit masks (rev3-identical)."""
    frames, jdir = work / "frames", work / "jpeg"
    frames.mkdir()
    jdir.mkdir()
    dec = {"vp8": ["-c:v", "libvpx"], "vp9": ["-c:v", "libvpx-vp9"]}.get(vcodec, [])
    if not dec:
        print(f"  warning: video codec {vcodec!r} — alpha needs VP8/VP9 WebM; mask may be all opaque")
    vf = f"fps={fps}" + ("," + ROTATE[rotate] if ROTATE[rotate] else "")
    run([ff, "-y", *dec, "-i", str(webm), "-vf", vf, "-pix_fmt", "rgba",
         "-start_number", "0", str(frames / "%04d.png")], verbose)
    pngs = sorted(frames.glob("*.png"))
    if not pngs:
        raise RuntimeError("no frames decoded")
    # canvas size from the PNG header (IHDR)
    with open(pngs[0], "rb") as f:
        f.seek(16)
        w, h = struct.unpack(">II", f.read(8))
    if w % 16 or h % ALIGN:
        raise RuntimeError(f"canvas {w}x{h}: width must be a multiple of 16 and height of {ALIGN}")
    # JPEGs: identical command to webm_to_rfav_portrait.py (rev3)
    run([ff, "-y", "-framerate", str(fps), "-i", str(frames / "%04d.png"),
         "-vf", "format=rgb24", "-c:v", "mjpeg", "-q:v", str(q), "-pix_fmt", "yuvj420p",
         "-start_number", "0", str(jdir / "%04d.jpg")], verbose)
    jpegs = sorted(jdir.glob("*.jpg"))
    # masks: alpha plane streamed as raw gray, bit = alpha > 128 (rev3's geq threshold), MSB first
    cmd = [ff, "-v", "error", "-framerate", str(fps), "-i", str(frames / "%04d.png"),
           "-vf", "alphaextract,format=gray", "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"]
    if verbose:
        print("  >", " ".join(cmd))
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    masks, fsz = [], w * h
    while True:
        buf = p.stdout.read(fsz)
        if not buf:
            break
        if len(buf) != fsz:
            raise RuntimeError("short alpha frame from ffmpeg")
        a = np.frombuffer(buf, dtype=np.uint8)
        masks.append(np.packbits(a > 128, bitorder="big").tobytes())
    err = p.stderr.read().decode(errors="replace")
    if p.wait() != 0:
        raise RuntimeError(f"alpha extraction failed:\n{err[-2000:]}")
    if not (len(jpegs) == len(masks) == len(pngs)):
        raise RuntimeError(f"frame count mismatch: png {len(pngs)} jpeg {len(jpegs)} mask {len(masks)}")
    return w, h, [(m, j.read_bytes()) for m, j in zip(masks, jpegs)]


def write_rfv4(frames, w, h, fps, loop, orient, dst, use_repeat, work):
    """Pack (mask, full JPEG) frames into an RFAV-4 file. Same layout as rfav3_to_rfv4.py."""
    stride, n = w // 8, len(frames)
    if not 1 <= n <= 4096:
        raise RuntimeError(f"{n} frames (RFAV-4 allows 1..4096)")
    table, records = [], []
    data_off = up(HDR + n * ENTRY, SECTOR)
    pos, prev = data_off, None
    st = dict(rows=[], repeat=0, blank=0, full_bytes=0)
    tmp = work / "crop"
    tmp.mkdir(exist_ok=True)
    for i, (mask, jpeg) in enumerate(frames):
        st["full_bytes"] += len(mask) + len(jpeg)
        if use_repeat and i > 0 and prev == (mask, jpeg):
            table.append((0, 0, 0, REPEAT << 24, 0))
            st["repeat"] += 1
            continue
        prev = (mask, jpeg)
        first, end = band_rows(mask, w, h)
        rows = end - first
        if rows == 0:
            table.append((0, 0, 0, 0, 0))
            st["blank"] += 1
            st["rows"].append(0)
            continue
        mband = mask[first * stride:end * stride]
        jband = crop_jpeg(jpeg, first, end, tmp)
        if jpeg_dims(jband) != (w, rows):
            raise RuntimeError(f"frame {i}: cropped JPEG is {jpeg_dims(jband)}, want {w}x{rows}")
        rec = (mband + bytes(up(len(mband), SECTOR) - len(mband)) +
               jband + bytes(up(len(jband), SECTOR) - len(jband)))
        table.append((pos // SECTOR, first, rows, len(jband), zlib.crc32(mband + jband) & 0xFFFFFFFF))
        records.append(rec)
        pos += len(rec)
        st["rows"].append(rows)
    content = [e for e in table if e[2] > 0]
    hdr = bytearray(HDR)
    struct.pack_into("<4sHHHBBHBB", hdr, 0, b"RFAV", 4, w, h, fps,
                     (0x01 if loop else 0) | 0x02, n, ALIGN, orient)  # loop | has_mask (1-bit)
    struct.pack_into("<IIII", hdr, 16, HDR, data_off, pos - data_off, 0)
    struct.pack_into("<HHIII", hdr, 32, max((e[2] for e in content), default=0), 0,
                     max((up(e[2] * stride, SECTOR) for e in content), default=0),
                     max((up(e[3] & 0xFFFFFF, SECTOR) for e in content), default=0),
                     max((len(r) for r in records), default=0))
    struct.pack_into("<I", hdr, 28, zlib.crc32(bytes(hdr)) & 0xFFFFFFFF)
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_suffix(dst.suffix + ".part")
    with open(part, "wb") as f:
        f.write(hdr)
        for e in table:
            f.write(struct.pack("<IHHII", *e))
        f.write(bytes(data_off - f.tell()))
        for r in records:
            f.write(r)
    os.replace(part, dst)
    rows = st["rows"]
    return dict(frames=n, repeat=st["repeat"], blank=st["blank"],
                f_mean=sum(rows) / len(rows) / h if rows else 0.0,
                f_max=max(rows, default=0) / h, full_mb=st["full_bytes"] / 1048576,
                mb=dst.stat().st_size / 1048576)


# ---------------------------------------------------------------- audio
def encode_opus(ff, webm, dst, kbps, verbose):
    """Mono Ogg Opus, settings of webm_to_opus_mono.py (VBR, compression 10, 'audio')."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part.opus")
    run([ff, "-y", "-i", str(webm), "-vn", "-ac", "1", "-ar", "48000", "-c:a", "libopus",
         "-b:a", f"{kbps}k", "-vbr", "on", "-compression_level", "10", "-application", "audio",
         str(part)], verbose)
    os.replace(part, dst)
    return dst.stat().st_size


# ---------------------------------------------------------------- driver
def collect_inputs(paths):
    out = []
    for p in map(Path, paths):
        if p.is_dir():
            out += sorted(x for x in p.iterdir() if x.suffix.lower() == ".webm")
        elif p.suffix.lower() == ".webm" and p.is_file():
            out.append(p)
        elif any(ch in str(p) for ch in "*?"):
            out += sorted(Path(p.parent).glob(p.name))
        else:
            sys.exit(f"not a .webm file or folder: {p}")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+",
                    help="WebM files and/or folders of WebMs. With exactly one WebM, a final "
                         "argument ending in .rfv4 is the output file (old per-file style).")
    ap.add_argument("-o", "--out", type=Path,
                    help="avatar output folder (gets rfv4/, 34k_opus/ ...). Default: the input's folder")
    ap.add_argument("--ffmpeg", help="ffmpeg.exe (or its folder); ffprobe is taken from the same folder. "
                                     "Default: C:\\ffmpeg\\ffmpeg.exe, then PATH")
    ap.add_argument("--strip-prefix", action="append", default=[], metavar="PREFIX",
                    help="remove PREFIX from output names (repeatable). Default: auto-strip the "
                         "avatar name (--avatar or the input folder name) and 'copy__'")
    ap.add_argument("--avatar", help="avatar name used for the auto-strip (default: input folder name)")
    ap.add_argument("--opus", default="34",
                    help="Opus bitrates in kbps, comma list: 34 (default), 34,48, or none")
    ap.add_argument("--no-video", action="store_true", help="audio only")
    ap.add_argument("--fps", type=int, default=12)
    ap.add_argument("--q", type=int, default=8, help="JPEG quality, ffmpeg -q:v (default 8 = shipped clips)")
    ap.add_argument("--rotate", choices=list(ROTATE), default="cw",
                    help="rotation baked in for the 720x1280 portrait panel (default cw)")
    ap.add_argument("--no-loop", action="store_true", help="clear the header loop flag")
    ap.add_argument("--no-repeat", action="store_true", help="never emit REPEAT frames")
    ap.add_argument("--skip-existing", action="store_true", help="skip outputs that already exist")
    ap.add_argument("-v", "--verbose", action="store_true", help="print the ffmpeg commands")
    a = ap.parse_args()

    explicit = None
    if len(a.inputs) == 2 and a.inputs[1].lower().endswith(".rfv4"):
        explicit = Path(a.inputs[1])
        a.inputs = a.inputs[:1]
    webms = collect_inputs(a.inputs)
    if not webms:
        sys.exit("no .webm inputs found")
    rates = [] if a.opus.strip().lower() in ("", "none", "0") else [int(x) for x in a.opus.split(",")]
    ff, ffprobe = find_tools(a.ffmpeg)
    print(f"ffmpeg: {ff}")

    names = {}
    for w in webms:
        n = state_name(w, a.strip_prefix, a.avatar)
        if n in names:
            sys.exit(f"two inputs map to the same state '{n}': {names[n].name}, {w.name}")
        names[n] = w

    failed, t_all = [], time.time()
    for state, webm in names.items():
        t0 = time.time()
        if explicit:
            rfv4 = explicit
            base = explicit.parent.parent if explicit.parent.name.lower() == "rfv4" else explicit.parent
        else:
            base = a.out or webm.parent
            rfv4 = base / "rfv4" / f"{state}.rfv4"
        print(f"{webm.name} -> {state}")
        try:
            vcodec, has_audio = probe(ffprobe, webm)
            if not a.no_video:
                if a.skip_existing and rfv4.exists():
                    print(f"  video: {rfv4} exists, skipped")
                else:
                    with tempfile.TemporaryDirectory(prefix="rfv4_") as td:
                        work = Path(td)
                        w, h, frames = decode_frames(ff, webm, vcodec, work, a.fps, a.q, a.rotate, a.verbose)
                        s = write_rfv4(frames, w, h, a.fps, not a.no_loop, ORIENT[a.rotate], rfv4,
                                       not a.no_repeat, work)
                    errs, _ = rfv4_check(rfv4)
                    if errs:
                        raise RuntimeError(f"{rfv4.name} failed the RFAV-4 check: " + "; ".join(errs[:5]))
                    print(f"  video: {rfv4}  {s['frames']} frames {w}x{h} @{a.fps} "
                          f"({s['repeat']} REPEAT, {s['blank']} blank), band mean {s['f_mean']:.2f} "
                          f"max {s['f_max']:.2f}, {s['full_mb']:.1f} MB full-frame -> {s['mb']:.1f} MB")
            for kbps in rates:
                op = base / f"{kbps}k_opus" / f"{state}.{kbps}k.opus"
                if not has_audio:
                    print(f"  audio: no audio track in {webm.name} — {op.name} not written (clip plays silent)")
                    break
                if a.skip_existing and op.exists():
                    print(f"  audio: {op} exists, skipped")
                    continue
                sz = encode_opus(ff, webm, op, kbps, a.verbose)
                print(f"  audio: {op}  ({sz / 1024:.0f} KB)")
        except Exception as e:  # keep going with the rest of the batch
            print(f"  FAILED: {e}")
            failed.append(webm.name)
        print(f"  ({time.time() - t0:.0f} s)")
    print(f"\n{len(names) - len(failed)}/{len(names)} done in {time.time() - t_all:.0f} s")
    if failed:
        print("failed: " + ", ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
