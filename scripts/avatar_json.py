#!/usr/bin/env python3
"""avatar_json.py — assemble, validate and package a Tab5 avatar.

Run it on the folder webm_to_rfv4.py produced:

    <avatar>/rfv4/<state>.rfv4            (required — one per animation state)
    <avatar>/34k_opus/<state>.34k.opus    (optional — states without one play silent)

and it writes <avatar>/avatar.json (spec: docs/avatar_json_spec.md):

  * NEW avatar (no avatar.json yet, or --new): a state machine is generated from
    the clip names — intro -> idle (loop) ... outro (terminal); speaking/thinking
    as loops driven by speech.*/think.*; look_<dir>_in + look_<dir> +
    look_<dir>_out as a gaze chain; every other clip a one-shot that returns to
    idle. Plus a director script that plays each of them once and ends in outro.
  * EXISTING avatar.json: the state machine and script you authored are kept;
    only the per-state clip facts (frames, duration_ms, audio) are refreshed.

Either way the result is checked against every rule the firmware loader enforces
(src/avatar.cpp) — a file that passes here loads on the device.

--package builds what an end user receives: a zip whose top folder is `avatars/`
(copy it to the SD card root):

    avatars/config.json                   makes the new avatar active (omit: --no-activate)
    avatars/<name>/avatar.json
    avatars/<name>/<bg>.jpg               background (720x1280 or 1280x720 baseline JPEG)
    avatars/<name>/rfv4/*.rfv4
    avatars/<name>/34k_opus/*.34k.opus

Examples:
  python scripts/webm_to_rfv4.py  assets/aria                       # encode clips
  python scripts/avatar_json.py    assets/aria --bg aria_bg.jpg      # avatar.json
  python scripts/avatar_json.py    assets/aria --bg aria_bg.jpg --package dist/
  python scripts/avatar_json.py    assets/elena                      # refresh an existing one

No third-party packages; --bg conversion of a non-conforming image needs ffmpeg.
"""
import argparse
import datetime
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

# ---- firmware limits (src/avatar.h / avatar.cpp) — keep in sync ----------------
MAX_STATES, MAX_TRANS, MAX_ROWS = 24, 48, 32
MAX_STR = 23            # char[24] fields: state name, clip, event, guard
MAX_NAME = 23           # AvatarDef.name[24]
MAX_BG = 47             # AvatarDef.bg[48]
MAX_JSON = 12288        # avatar.cpp kMaxJson (read cap)
DWELL_MIN, DWELL_MAX = 1, 300000
FIXED_EVENTS = {"speech.start", "speech.end", "think.start", "think.end", "outro", "cancel"}

# ---- defaults (main.cpp S121 pacing, the shipped avatars) -----------------------
IDLE_MIN_MS = 4000      # gap in idle before the next director row
LOOK_HOLD_MS = 5000     # gaze press -> release
SPEECH_MS = 4000        # speaking dwell in the showcase script


# ================================================================ clip facts
def read_clip(path):
    """(frames, fps, version) from an .rfv4 / .rfav header (same offsets in v3 and v4)."""
    with open(path, "rb") as f:
        h = f.read(16)
    if len(h) < 16 or h[:4] != b"RFAV":
        raise ValueError(f"{path.name}: not an RFAV clip")
    ver, w, hh, fps, _flags, n = struct.unpack_from("<HHHBBH", h, 4)
    if (w, hh) != (720, 1280):
        raise ValueError(f"{path.name}: {w}x{hh}, the Tab5 needs 720x1280")
    if not fps or not n:
        raise ValueError(f"{path.name}: fps {fps} / {n} frames")
    return n, fps, ver


def scan_clips(folder):
    """{state: dict(frames, fps, duration_ms, audio, fmt, path)} from rfv4/ (else rfav/)."""
    clips = {}
    for sub, ext in (("rfv4", ".rfv4"), ("rfav", ".rfav")):
        d = folder / sub
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*" + ext)):
            if p.stem in clips:
                continue  # rfv4 wins over rfav (the player's order)
            n, fps, ver = read_clip(p)
            clips[p.stem] = dict(frames=n, fps=fps, duration_ms=round(n * 1000 / fps),
                                 fmt=sub, path=p)
    for name, c in clips.items():
        op = folder / "34k_opus" / f"{name}.34k.opus"
        c["audio"] = op.is_file()
        c["opus"] = op if c["audio"] else None
    return clips


# ================================================================ scaffold
def classify(names):
    """Split clip names into roles for the generated state machine."""
    names = set(names)
    gaze = []
    for n in sorted(names):
        if n.startswith("look_") and n.endswith("_in"):
            base = n[:-3]
            if base in names and base + "_out" in names:
                gaze.append(base)
    gaze_states = {g + s for g in gaze for s in ("_in", "", "_out")}
    special = {"intro", "idle", "outro", "speaking", "thinking"}
    oneshots = sorted(names - gaze_states - special)
    return gaze, oneshots


def scaffold(name, bg, clips, a):
    names = set(clips)
    missing = [s for s in ("intro", "idle", "outro") if s not in names]
    if missing:
        raise SystemExit("a new avatar needs clips named " + ", ".join(missing) +
                         " (rfv4/<state>.rfv4) — every avatar needs intro, idle and outro clips; "
                         "rename the source WebMs and re-run webm_to_rfv4.py")
    gaze, oneshots = classify(names)
    if a.order:
        order = [x.strip() for x in a.order.split(",") if x.strip()]
        bad = [x for x in order if x not in oneshots]
        if bad:
            raise SystemExit(f"--order names that are not one-shot clips: {', '.join(bad)}")
        oneshots = order + [x for x in oneshots if x not in order]

    st, tr = {}, []
    st["intro"] = {"clip": "intro", "loop": False, "interruptible": False,
                   "auto_return": False, "on_finish": "idle"}
    st["idle"] = {"clip": "idle", "loop": True, "interruptible": True,
                  "auto_return": False, "priority": 0}
    for g in gaze:
        side = g[len("look_"):]
        st[g + "_in"] = {"clip": g + "_in", "loop": False, "interruptible": True,
                         "auto_return": True, "priority": 50, "gaze": side, "role": "transition"}
        st[g] = {"clip": g, "loop": True, "interruptible": True, "auto_return": False,
                 "priority": 50, "gaze": side, "role": "hold"}
        st[g + "_out"] = {"clip": g + "_out", "loop": False, "interruptible": True,
                          "auto_return": True, "priority": 50, "gaze": side, "role": "transition"}
    for n in oneshots:
        st[n] = {"clip": n, "loop": False, "interruptible": True, "auto_return": True, "priority": 20}
    if "speaking" in names:
        st["speaking"] = {"clip": "speaking", "loop": True, "interruptible": True,
                          "auto_return": False, "priority": 30}
    if "thinking" in names:
        st["thinking"] = {"clip": "thinking", "loop": True, "interruptible": True,
                          "auto_return": False, "priority": 25}
    st["outro"] = {"clip": "outro", "loop": False, "interruptible": False,
                   "auto_return": False, "terminal": True, "priority": 100}

    tr.append({"from": "intro", "to": "idle", "event": "intro.finished", "guard": "clip_end"})
    for g in gaze:
        tr.append({"from": "idle", "to": g + "_in", "event": g + ".pressed"})
    for g in gaze:
        tr += [
            {"from": g + "_in", "to": g, "event": g + "_in.finished", "guard": g + ".still_held"},
            {"from": g + "_in", "to": g + "_out", "event": g + "_in.finished", "guard": g + ".released"},
            {"from": g + "_in", "to": "idle", "event": "cancel"},
            {"from": g, "to": g + "_out", "event": g + ".released"},
            {"from": g, "to": "idle", "event": "cancel"},
            {"from": g + "_out", "to": "idle", "event": g + "_out.finished", "guard": "clip_end"},
        ]
    for n in oneshots:
        tr.append({"from": "*", "to": n, "event": "play:" + n})
    if "speaking" in st:
        tr.append({"from": "*", "to": "speaking", "event": "speech.start"})
    if "thinking" in st:
        tr.append({"from": "*", "to": "thinking", "event": "think.start"})
    for n in oneshots:
        tr.append({"from": n, "to": "idle", "event": n + ".finished", "guard": "clip_end"})
    if "speaking" in st:
        tr.append({"from": "speaking", "to": "idle", "event": "speech.end"})
    if "thinking" in st:
        tr.append({"from": "thinking", "to": "idle", "event": "think.end"})
    tr.append({"from": "*", "to": "outro", "event": "outro", "guard": "not_terminal"})

    # director script: every one-shot once, each gaze, speech, think, then outro
    E = a.idle_ms
    rows = [{"event": "play:" + n, "dwell_ms": E} for n in oneshots]
    for g in gaze:
        hold = max(a.look_hold_ms, clips[g + "_in"]["duration_ms"] + 1000)
        rows += [{"event": g + ".pressed", "dwell_ms": E},
                 {"event": g + ".released", "dwell_ms": hold, "after_state": g + "_in"}]
    if "speaking" in st:
        rows += [{"event": "speech.start", "dwell_ms": E},
                 {"event": "speech.end", "dwell_ms": a.speech_ms, "after_state": "speaking"}]
    if "thinking" in st:
        # play the whole thinking clip once (S121: think.end dwell = clip length)
        think = -(-clips["thinking"]["duration_ms"] // 100) * 100
        rows += [{"event": "think.start", "dwell_ms": E},
                 {"event": "think.end", "dwell_ms": think, "after_state": "thinking"}]
    rows.append({"event": "outro", "dwell_ms": E})
    if len(rows) > MAX_ROWS:
        cut = len(rows) - MAX_ROWS
        drop = [r["event"] for r in rows[:cut]]
        print(f"  note: the firmware allows {MAX_ROWS} script rows — the showcase skips "
              f"{', '.join(drop)} (still playable via their play: events)")
        rows = rows[cut:]

    desc = ("Generated by avatar_json.py. intro plays once, then idle loops. One-shot states "
            "interrupt idle and auto-return to idle." +
            (" Gaze looks use a 3-stage in/hold/out chain." if gaze else "") +
            (" speaking/thinking loop until their .end events." if ("speaking" in st or "thinking" in st) else "") +
            " outro is terminal.")
    return {
        "version": "1.0.0",
        "name": name,
        "bg": bg,
        "state_machine": {
            "name": "companion_anim_fsm",
            "version": "1.0.0",
            "description": desc,
            "initial": "intro",
            "terminal": ["outro"],
            "default_state": "idle",
            "states": st,
            "transitions": tr,
        },
        "script": rows,
        "tuning": {"idle_min_ms": a.idle_ms, "look_hold_ms": a.look_hold_ms},
    }


# ================================================================ metadata
def refresh_meta(av, clips):
    for s in av["state_machine"]["states"].values():
        c = clips.get(s.get("clip"))
        for k in ("frames", "duration_ms", "audio"):
            s.pop(k, None)
        if c:
            s["frames"], s["duration_ms"], s["audio"] = c["frames"], c["duration_ms"], c["audio"]
    fps = sorted({c["fps"] for c in clips.values()})
    fmts = sorted({c["fmt"] for c in clips.values()})
    av["meta"] = {"generator": "avatar_json.py",
                  "generated": datetime.date.today().isoformat(),
                  "fps": fps[0] if len(fps) == 1 else fps,
                  "clip_format": fmts[0] if len(fmts) == 1 else fmts}


# ================================================================ validation
def validate(av, clips):
    """(errors, warnings). Errors = the firmware rejects the file (built-in fallback), or
    silently truncates a char[24] field so a state/event never matches."""
    E, W = [], []

    def s_ok(what, v):
        if not isinstance(v, str) or not v:
            E.append(f"{what}: missing")
        elif len(v) > MAX_STR:
            E.append(f"{what} '{v}' is {len(v)} chars (firmware max {MAX_STR})")

    if av.get("version") != "1.0.0":
        E.append('version must be "1.0.0"')
    name = av.get("name", "")
    if not name or len(name) > MAX_NAME or any(ch in name for ch in "/\\") or name.startswith("."):
        E.append(f"name '{name}': 1..{MAX_NAME} chars, no / \\ or leading '.'")
    elif not all(ch.isalnum() or ch in "_-" for ch in name):
        W.append(f"name '{name}': stick to letters, digits, _ and - (it is a folder name on FAT)")
    bg = av.get("bg", "")
    if not bg or len(bg) > MAX_BG or any(ch in bg for ch in "/\\"):
        E.append(f"bg '{bg}': a file name of 1..{MAX_BG} chars")
    sm = av.get("state_machine") or {}
    st = sm.get("states") or {}
    if not st:
        E.append("state_machine.states missing/empty")
        return E, W
    if len(st) > MAX_STATES:
        E.append(f"{len(st)} states (firmware max {MAX_STATES})")
    for n, s in st.items():
        s_ok(f"state name", n)
        s_ok(f"state '{n}' clip", s.get("clip"))
        if s.get("loop") and s.get("auto_return"):
            E.append(f"state '{n}' is both loop and auto_return")
        of = s.get("on_finish")
        if of and of not in st:
            E.append(f"state '{n}' on_finish '{of}' is not a state")
        if s.get("auto_return"):
            s_ok(f"state '{n}': its end event", n + ".finished")
    init, dflt = sm.get("initial"), sm.get("default_state")
    if init not in st:
        E.append(f"initial '{init}' is not a state")
    if dflt not in st:
        E.append(f"default_state '{dflt}' is not a state")
    terms = set(sm.get("terminal", []))
    for t in terms:
        if t not in st:
            E.append(f"terminal '{t}' is not a state")
    trs = sm.get("transitions") or []
    if not trs:
        E.append("transitions missing")
    if len(trs) > MAX_TRANS:
        E.append(f"{len(trs)} transitions (firmware max {MAX_TRANS})")
    vocab = set()
    for i, t in enumerate(trs):
        f, to, ev = t.get("from"), t.get("to"), t.get("event")
        if f != "*" and f not in st:
            E.append(f"transition {i}: from '{f}' is not a state")
        if to not in st:
            E.append(f"transition {i}: to '{to}' is not a state")
        if f in terms:
            E.append(f"transition {i} leaves terminal state '{f}'")
        s_ok(f"transition {i} event", ev)
        if t.get("guard"):
            s_ok(f"transition {i} guard", t["guard"])
        if isinstance(ev, str) and ev.startswith("play:") and ev[5:] not in st:
            E.append(f"transition {i}: {ev} — no such state")
        vocab.add(ev)
    rows = av.get("script") or []
    if not rows:
        E.append("script missing/empty")
    if len(rows) > MAX_ROWS:
        E.append(f"{len(rows)} script rows (firmware max {MAX_ROWS})")
    for i, r in enumerate(rows):
        ev = r.get("event")
        s_ok(f"script row {i} event", ev)
        dw = r.get("dwell_ms")
        if not isinstance(dw, int) or isinstance(dw, bool) or not DWELL_MIN <= dw <= DWELL_MAX:
            E.append(f"script row {i}: dwell_ms must be an integer {DWELL_MIN}..{DWELL_MAX}")
        if isinstance(ev, str) and ev.startswith("play:") and ev[5:] not in st:
            E.append(f"script row {i}: {ev} — no such state")
        elif ev not in vocab and ev not in FIXED_EVENTS:
            W.append(f"script row {i}: event '{ev}' matches no transition (the row will never fire)")
        aft = r.get("after_state")
        if aft and aft not in st:
            E.append(f"script row {i}: after_state '{aft}' is not a state")
    if rows and rows[-1].get("event") != "outro":
        E.append("script must end with an 'outro' row")
    # rule 4: every non-terminal state reaches idle (guards ignored; '*' expands)
    if dflt in st and init in st:
        nexts = {}
        for n in st:
            out = set()
            for t in trs:
                if t.get("from") == n:
                    out.add(t.get("to"))
                elif t.get("from") == "*" and n != init and n not in terms and t.get("to") != n:
                    out.add(t.get("to"))
            nexts[n] = out
        for n in st:
            if n in terms or n == dflt:
                continue
            seen, todo, ok = {n}, [n], False
            while todo and not ok:
                for v in nexts[todo.pop()]:
                    if v == dflt:
                        ok = True
                        break
                    if v in st and v not in seen:
                        seen.add(v)
                        todo.append(v)
            if not ok:
                E.append(f"state '{n}' cannot reach '{dflt}'")
    # clip coverage (rule 6 — the device only logs these; here they are errors)
    used = {s.get("clip") for s in st.values()}
    for n, s in st.items():
        if s.get("clip") not in clips:
            E.append(f"state '{n}': clip '{s.get('clip')}' has no rfv4/{s.get('clip')}.rfv4 (or rfav/)")
    for c in sorted(set(clips) - used):
        W.append(f"clip '{c}' is not used by any state (not packaged)")
    return E, W


def dumps(av):
    """Compact JSON, one state / transition / row per line: readable, well under 12 KB."""
    sm = av["state_machine"]
    c = lambda o: json.dumps(o, ensure_ascii=False, separators=(",", ":"))
    head = {k: v for k, v in sm.items() if k not in ("states", "transitions")}
    lines = ["{", f' "version":{c(av["version"])},"name":{c(av["name"])},"bg":{c(av["bg"])},',
             ' "state_machine":{' + c(head)[1:-1] + ',', '  "states":{']
    items = list(sm["states"].items())
    lines += [f'   {c(k)}:{c(v)}' + ("," if i < len(items) - 1 else "") for i, (k, v) in enumerate(items)]
    lines.append("  },")
    lines.append('  "transitions":[')
    lines += ["   " + c(t) + ("," if i < len(sm["transitions"]) - 1 else "")
              for i, t in enumerate(sm["transitions"])]
    lines.append("  ]},")
    lines.append(' "script":[')
    lines += ["  " + c(r) + ("," if i < len(av["script"]) - 1 else "") for i, r in enumerate(av["script"])]
    lines.append(" ],")
    rest = {k: v for k, v in av.items() if k not in ("version", "name", "bg", "state_machine", "script")}
    lines.append(" " + c(rest)[1:-1])
    lines.append("}")
    out = "\n".join(lines) + "\n"
    json.loads(out)  # self-check
    return out


# ================================================================ background
def jpeg_info(p):
    """(width, height, baseline?) of a JPEG, or None if it isn't one."""
    b = Path(p).read_bytes()
    if b[:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 9 < len(b):
        if b[i] != 0xFF:
            return None
        m = b[i + 1]
        if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
            i += 2
            continue
        L = struct.unpack(">H", b[i + 2:i + 4])[0]
        if m in (0xC0, 0xC1, 0xC2, 0xC3):
            h, w = struct.unpack(">HH", b[i + 5:i + 9])
            return w, h, m in (0xC0, 0xC1)
        i += 2 + L
    return None


def prepare_bg(src, dst, ffmpeg):
    """Copy a conforming background, or convert it (720x1280 / 1280x720 baseline JPEG)."""
    info = jpeg_info(src)
    if info and info[:2] in ((720, 1280), (1280, 720)) and info[2]:
        shutil.copyfile(src, dst)
        return f"{info[0]}x{info[1]} baseline JPEG, copied"
    ff = ffmpeg or shutil.which("ffmpeg") or (r"C:\ffmpeg\ffmpeg.exe" if os.path.isfile(r"C:\ffmpeg\ffmpeg.exe") else None)
    if not ff:
        raise SystemExit(f"background {src} must be a baseline JPEG, 720x1280 or 1280x720 "
                         "(the hardware decoder rejects anything else) — or install ffmpeg / pass "
                         "--ffmpeg so it can be converted")
    # pick landscape vs portrait from the source aspect; scale to cover + centre crop
    pr = subprocess.run([ff, "-hide_banner", "-i", str(src)], capture_output=True, text=True)
    m = re.search(r", (\d{2,5})x(\d{2,5})", pr.stderr)
    w, h = (int(m.group(1)), int(m.group(2))) if m else (1280, 720)
    tw, th = (1280, 720) if w >= h else (720, 1280)
    vf = f"scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},format=yuvj420p"
    cmd = [ff, "-y", "-v", "error", "-i", str(src), "-vf", vf, "-frames:v", "1",
           "-c:v", "mjpeg", "-q:v", "3", str(dst)]
    rr = subprocess.run(cmd, capture_output=True, text=True)
    if rr.returncode != 0:
        raise SystemExit(f"background conversion failed:\n{rr.stderr[-1500:]}")
    return f"{w}x{h} -> {tw}x{th} baseline JPEG (converted)"


# ================================================================ package
README = """Tab5 avatar: {name}
====================

Install (fastest): copy the `avatars` folder from this archive to the ROOT of the
Tab5's microSD card (merge with the existing `avatars` folder), put the card back
and power-cycle the Tab5.

{activate}
Files:
  avatars/{name}/avatar.json        state machine + director script
  avatars/{name}/{bg}
                                    background
  avatars/{name}/rfv4/*.rfv4        {n_clips} animation clips (RFAV-4)
  avatars/{name}/34k_opus/*.opus    {n_audio} audio tracks (clips without one play silent)

Switch back to another avatar: edit avatars/config.json on the card, e.g.
  {{"version":"1.0.0","active":"elena"}}
Requires Tab5 firmware with RFAV-4 support.
"""


def package(av, folder, clips, bg_file, out, activate):
    name = av["name"]
    used = sorted({s["clip"] for s in av["state_machine"]["states"].values()})
    out = Path(out)
    zpath = out if out.suffix.lower() == ".zip" else out / f"{name}_avatar.zip"
    zpath.parent.mkdir(parents=True, exist_ok=True)
    n_audio = 0
    tmp = zpath.with_name(zpath.name + ".part")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as z:  # clips are already compressed
        root = f"avatars/{name}/"
        z.writestr(root + "avatar.json", dumps(av))
        z.write(bg_file, root + av["bg"])
        for c in used:
            z.write(clips[c]["path"], root + f"{clips[c]['fmt']}/{c}.{clips[c]['fmt']}")
            if clips[c]["audio"]:
                z.write(clips[c]["opus"], root + f"34k_opus/{c}.34k.opus")
                n_audio += 1
        if activate:
            z.writestr("avatars/config.json", json.dumps({"version": "1.0.0", "active": name}) + "\n")
        act = ("This archive includes avatars/config.json, which makes '{0}' the active avatar\n"
               "(it replaces any config.json already on the card).\n").format(name) if activate else (
               "This archive does NOT change the active avatar. To switch, set avatars/config.json to\n"
               '  {{"version":"1.0.0","active":"{0}"}}\n'.format(name))
        z.writestr("README.txt", README.format(name=name, bg=av["bg"], n_clips=len(used),
                                               n_audio=n_audio, activate=act))
    os.replace(tmp, zpath)
    return zpath, len(used), n_audio


# ================================================================ main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", type=Path, help="avatar folder (contains rfv4/, 34k_opus/)")
    ap.add_argument("--name", help="avatar name (default: the folder name)")
    ap.add_argument("--bg", type=Path, help="background image; stored next to avatar.json. "
                    "Default: the bg already named in avatar.json, else <folder>/background.jpg")
    ap.add_argument("--new", action="store_true",
                    help="regenerate the state machine + script even if avatar.json exists "
                         "(the old file is kept as avatar.json.bak)")
    ap.add_argument("--order", help="comma list: director order of one-shot clips (rest follow alphabetically)")
    ap.add_argument("--idle-ms", type=int, default=IDLE_MIN_MS, help="idle gap between director rows")
    ap.add_argument("--look-hold-ms", type=int, default=LOOK_HOLD_MS)
    ap.add_argument("--speech-ms", type=int, default=SPEECH_MS)
    ap.add_argument("--package", metavar="DIR_OR_ZIP",
                    help="also build the end-user archive (avatars/ tree for the SD card root)")
    ap.add_argument("--no-activate", action="store_true",
                    help="package without avatars/config.json (does not switch the active avatar)")
    ap.add_argument("--ffmpeg", help="ffmpeg.exe for background conversion")
    ap.add_argument("--check", action="store_true", help="validate only, write nothing")
    a = ap.parse_args()

    folder = a.folder.resolve()
    if not folder.is_dir():
        sys.exit(f"not a folder: {folder}")
    clips = scan_clips(folder)
    if not clips:
        sys.exit(f"no clips in {folder}\\rfv4 (run webm_to_rfv4.py first)")
    jpath = folder / "avatar.json"
    name = a.name or folder.name

    existing = None
    if jpath.is_file() and not a.new:
        existing = json.loads(jpath.read_text(encoding="utf-8"))
        if a.name and existing.get("name") != a.name:
            existing["name"] = a.name
        name = existing.get("name", name)

    # background
    if a.bg:
        bg_name = a.bg.stem + ".jpg"
    elif existing:
        bg_name = existing.get("bg", "background.jpg")
    else:
        bg_name = "background.jpg"
    bg_src = a.bg or (folder / bg_name)

    if existing:
        av = existing
        av["bg"] = bg_name
        mode = "updated (state machine + script kept)"
    else:
        av = scaffold(name, bg_name, clips, a)
        mode = "generated (new state machine + script)"
    refresh_meta(av, clips)
    errs, warns = validate(av, clips)
    text = dumps(av)
    if len(text.encode()) > MAX_JSON:
        errs.append(f"avatar.json is {len(text.encode())} B (firmware reads at most {MAX_JSON})")

    st = av["state_machine"]["states"]
    print(f"{name}: {len(st)} states, {len(av['state_machine']['transitions'])} transitions, "
          f"{len(av['script'])} script rows, {len(text.encode())} B")
    for n, s in st.items():
        c = clips.get(s["clip"], {})
        kind = "loop" if s.get("loop") else ("terminal" if s.get("terminal") else
                ("one-shot" if s.get("auto_return") else "once"))
        print(f"  {n:<16} {kind:<9} {c.get('frames', '?'):>4} fr {c.get('duration_ms', 0) / 1000:6.2f} s"
              f"  {'audio' if c.get('audio') else 'silent'}  [{c.get('fmt', 'MISSING')}]")
    for w in warns:
        print("  warning: " + w)
    if errs:
        for e in errs:
            print("  ERROR: " + e)
        sys.exit("not written — fix the errors above: on the device this avatar would be rejected "
                 "(built-in Elena plays) or, for over-long names, load with states that never fire")
    if a.check:
        print("valid (--check: nothing written)")
        return

    if jpath.is_file() and a.new:
        shutil.copyfile(jpath, jpath.with_suffix(".json.bak"))
    jpath.write_text(text, encoding="utf-8", newline="\n")
    print(f"avatar.json {mode}: {jpath}")

    bg_out = folder / bg_name
    if a.bg and a.bg.resolve() != bg_out.resolve():
        print("background: " + prepare_bg(a.bg, bg_out, a.ffmpeg))
    elif bg_out.is_file():
        info = jpeg_info(bg_out)
        if not (info and info[:2] in ((720, 1280), (1280, 720)) and info[2]):
            conv = folder / (bg_out.stem + ".conv.jpg")
            print("background: " + prepare_bg(bg_out, conv, a.ffmpeg))
            os.replace(conv, bg_out)
    else:
        print(f"  warning: no background file {bg_out.name} in the folder — pass --bg image.jpg "
              "(the device falls back to its built-in background)")
    if a.package:
        if not bg_out.is_file():
            sys.exit("--package needs the background: pass --bg image.jpg")
        z, n, na = package(av, folder, clips, bg_out, a.package, not a.no_activate)
        print(f"package: {z}  ({n} clips, {na} audio, {z.stat().st_size / 1048576:.1f} MB)"
              + ("" if a.no_activate else " — includes config.json (activates it)"))
        print("  install: copy its 'avatars' folder to the SD card root, then power-cycle the Tab5")


if __name__ == "__main__":
    main()
