# avatar.json — v1.0.0 (SD per-avatar state machine + director script)

One file per avatar model: `/avatars/<name>/avatar.json` on the Tab5's microSD
card (FAT, case-insensitive). The firmware loads it at boot (ArduinoJson,
`src/avatar.cpp`), validates it, and drives the animation FSM + director +
paths from it. Missing/invalid file -> built-in fallback avatar (the device
never wedges). **Hard cap: 12,288 bytes** (the loader's read buffer) — write it
compact (`scripts/avatar_json.py` does; Elena is ~7.5 KB compact).

New avatars are not written by hand: see [Building a new avatar](#building-a-new-avatar).

## Top level

```jsonc
{
  "version": "1.0.0",                       // schema version (exact match required)
  "name":  "elena",                         // model id == SD folder name
  "bg":    "reality_fabricator_portrait_bg90.jpg",  // background file name (see "bg" below)
  "state_machine": { ... },                 // embedded companion_anim_fsm v1.0.0 object
  "script":      [ ... ],                   // director rows (ordered)
  "tuning":      { "idle_min_ms": 4000, "look_hold_ms": 5000 },
  "meta":        { "generator": "avatar_json.py", "generated": "2026-12-02",
                   "fps": 12, "clip_format": "rfv4" }   // OPTIONAL, informational
}
```

- **Paths are derived from `name`** (fixed layout, not per-file):
  - clips: `/avatars/<name>/rfv4/<clip>.rfv4` (RFAV-4, preferred), else
    `/avatars/<name>/rfav/<clip>.rfav` (RFAV-3). Both 720x1280, 12 fps, 1-bit
    mask. The player looks for the `.rfv4` first on every clip switch
    (`main.cpp setClipByName`), so an avatar may ship rfv4 only, rfav only, or
    both. `config.json` `"format"` can force one (below).
  - audio: `/avatars/<name>/34k_opus/<clip>.34k.opus` (Ogg Opus, 34 kbps, mono,
    48 kHz; missing = the clip plays silent, logged once).
  - bg: first file found of
    1. `/avatars/<config.json bg>` (override, if set),
    2. `/avatars/<bg>`,
    3. `/avatars/<name>/<bg>` (the self-contained layout packages use),
    4. `/avatars/<name>/background.jpg`,
    5. firmware fallbacks.

    Must be a **baseline** JPEG (the P4 hardware decoder rejects progressive),
    720x1280 (drawn directly) or 1280x720 (rotated once at boot).
- **`tuning`** = conventional pacing defaults. Row-level `dwell_ms` is
  authoritative; the loader falls back to 4000 / 5000 when absent.
- **`meta`** (optional) and any other unknown keys are ignored by the firmware.

## config.json — top-level control file (S132, data-driven avatar swap)

`/avatars/config.json` (FAT, **<= 512 B**, optional) selects the active model,
can override the background, and can pin the clip format — no renames, no
recompile, no code change:

```jsonc
{
  "version": "1.0.0",
  "active": "neko_voss",                              // model id == /avatars/<name> folder
  "bg":     "reality_fabricator_portrait_bg90.jpg",   // OPTIONAL: bg file at /avatars/<bg>
  "format": "auto"                                    // OPTIONAL: auto (default) | rfv4 | rfav
}
```

Boot-time load order (first success wins, `avatar.cpp`):

1. `config.json` present and `"active"` names a model whose `avatar.json`
   parses + validates -> that model is active (boot line
   `avatar: <name> (sd, config) — N states / …`).
2. Otherwise the candidate list, in order: `elena`, `neko_voss` (the
   pre-S132 default — with `config.json` absent behavior is unchanged).
   **Any other avatar is only reachable through `"active"`.**
3. Otherwise the built-in Elena (`avatar_elena.h`) — the device never wedges.

- `"bg"` (optional) becomes the FIRST background candidate
   (`/avatars/<value>`), ahead of the avatar's own `bg` value; a missing
   override file simply falls through to the next candidate (rev3 spec 7.1).
- `"format"` (optional): `auto` and `rfv4` play `rfv4/<clip>.rfv4` when it
   exists, else the `.rfav`; `rfav` always plays the `.rfav` (A/B testing).
   Also settable over USB serial: `FORMAT auto|rfv4|rfav` (writes this file, reboots).
- Value safety: `active`/`bg` are used to build an `/avatars/<value>` path,
  so the loader rejects `/`, `\` and leading `.` and caps the lengths
  (active 32 B, bg 48 B).
- Read with a function-static 512 B buffer + `StaticJsonDocument` (never on
  the 8 KB task stack — the S127 stack rule); a missing/unreadable/unparseable
  file is ignored silently (pre-S132 behavior).
- **Swap to another model:** set `"active"` to the model's folder name (or
  delete `config.json` to fall back to the elena-first candidate list), or over
  USB serial: `AVATAR <name>` (`scripts/tab5_cmd.py`; writes this file, reboots).
  **Add a new model:** copy `/avatars/<name>/` onto the card and set
  `"active":"<name>"` — no code, no recompile (the package does both).

## state_machine (embedded object, companion_anim_fsm v1.0.0)

Same schema as `assets/state_machine.json` (elena's file embeds it VERBATIM):

- `initial`, `terminal[]`, `default_state` — all must name existing states.
- `states`: `{ <name>: { clip, loop, interruptible, auto_return,
  priority?, gaze?, role?, on_finish?, terminal?, frames?, duration_ms?, audio? } }`
  - `clip` = file stem (no `.rfv4` / `.rfav`).
  - `loop: true` -> clip exhausted replays in place (no event).
  - `auto_return: true` -> one-shot; fires `<name>.finished` at clip end and
    must transition back to idle.
  - `on_finish` (intro only) -> state entered when the (non-looping) initial
    clip ends, via `<initial>.finished` + guard `clip_end`.
  - `frames`, `duration_ms`, `audio` — **informational** clip facts written by
    `scripts/avatar_json.py` from the encoded files (frame count, length at the
    clip's fps, whether a `.34k.opus` exists). The firmware ignores them (it
    reads the real frame count from the clip header); they are for tools, the
    director author and the rfab.ai side, and are refreshed on every run.
  - `gaze`, `role`, `interruptible`, `priority` — informational (the firmware
    reads `priority` only for logging).
- `transitions`: `[{ from, to, event, guard? }]`
  - `from: "*"` = any state except the initial, the terminal, and the state itself.
  - `guard`: `clip_end` (event only honored at clip exhaustion) |
    `<name>.still_held` | `<name>.released` (gaze hold-state checks) |
    `not_terminal` (outro edge).
- `invariants` (validated):
  1. `intro` never repeats within a session (session restart re-enters it only).
  2. every non-terminal, non-looping state has a path back to idle.
  3. `outro` is absorbing (no transitions out).

### Event vocabulary

`play:<clip>` (one-shots, from `*`), `speech.start`/`speech.end`,
`think.start`/`think.end`, `look_<l|r>.pressed`/`.released` (+ the gaze
`_in.finished`/`_out.finished` + `cancel` chain where the avatar has gaze
clips), `<clip>.finished` (internal, at clip end for auto_return states),
`outro` (to terminal), `cancel` (gaze aborts -> idle).
External sources (WiFi, later) post the SAME strings via the event queue —
drained ahead of the script.

## script (director rows)

Ordered list; the engine walks it top to bottom, one active row at a time.
Rows fire SCRIPTED events (the S112 director, data-driven).

```jsonc
{ "event": "play:happy", "dwell_ms": 4000 }                        // anchor = idle
{ "event": "speech.end", "dwell_ms": 4000, "after_state": "speaking" }
{ "event": "look_left.released", "dwell_ms": 5000, "after_state": "look_left_in" }
```

- **anchor** = `after_state` if present, else `"idle"`.
- **Due rule:** the engine has been in the anchor state for >= `dwell_ms`.
  (The engine stamps an enter timestamp on EVERY state entry —
  `enterClipForState`/`g_fsm_enter_ms` — so "in the anchor for dwell_ms" is
  exact. A row is only *checked* while the engine sits in the anchor, so
  external interruptions can't fire rows early; on rejection the row retries
  next tick and only advances when the FSM ACCEPTS the event — identical to
  firmware `dirTick`.)
- Row kinds and their anchors, matching the firmware 1:1:
  | row | anchor | firmware equivalent |
  |---|---|---|
  | `play:<x>`, presses, `speech.start`, `think.start`, `outro` | `idle` | dirTick default branch (`kIdleMinMs` rows) |
  | `look_l/r.released` | `look_l/r_in` (entered at the press tick) | `lookReleaseDueNow()` — span = press->release = dwell (`kLookHoldMs`); the `_in` clip (2.17/2.67 s) plays inside the span, hold gets the rest |
  | `speech.end` | `speaking` | `g_speech_start_ms` + `kSpeechMs` (entry into Speaking == start tick) |
  | `think.end` | `thinking` | `g_think_start_ms` + `kThinkMs` (S121: 10000 = full 9.9 s clip) |
- **Session wrap:** the last row is `outro`; when the outro clip ends the
  engine bumps the session counter and re-enters `initial` (script index
  resets) — the show restarts forever.

## Firmware limits (`src/avatar.h`) — exceeding them breaks the avatar

| item | limit | consequence |
|---|---|---|
| file size | 12,288 B | longer file is cut -> parse error -> built-in fallback |
| states | 24 | rejected |
| transitions | 48 | rejected |
| script rows | 32 | rejected |
| `name` | 23 chars | rejected if empty / has `/` `\` |
| `bg` | 47 chars | truncated -> bg not found |
| state name, `clip`, `event`, `guard` | **23 chars each** | **silently truncated** — the event never matches, the state never fires or never returns |

The 23-char string limit is the one that bites: a one-shot's end event is
`<name>.finished`, so **one-shot state names are at most 14 characters**
(`surprised_talk` is exactly 14); `play:<name>` caps any played state at 18.
`avatar_json.py` checks every one of these.

## Validation (loader -> fall back to built-in avatar on ANY failure)

1. `version == "1.0.0"`; `name` non-empty, valid SD-dir chars.
2. `state_machine` present; `initial`/`terminal[]`/`default_state` exist.
3. every `from`/`to`/`on_finish`/`after_state` (incl. `"*"` expansion) names a state;
   every `play:<x>` row's `<x>` is a state; every `clip` non-empty.
4. no state is both `auto_return` and `loop`; `terminal` states have no outgoing
   transitions; every non-terminal state can reach idle.
5. `script` non-empty, ends in `outro`, dwells are ints in [1, 300000].
6. On-device clip coverage (LOG-ONLY): every state's clip — `rfv4/<clip>.rfv4`,
   else `rfav/<clip>.rfav` — opens, parses (RFAV-4 or RFAV-3) and is 720x1280.
   Failures are logged per clip and the show continues (a missing clip renders
   the bg); the boot log ends with `avatar: clips — N rfv4, N rfav, N missing`.

`scripts/avatar_json.py` runs all of the above plus the limits table before it
writes anything, and treats rule 6 as an error. The same rules were checked
against the firmware's own `parseAndValidate()` compiled on the host.

## Building a new avatar

Source: one transparent WebM (VP8/VP9 + alpha, 1280x720 landscape) per
animation state, named `<avatar>_<state>.webm` or `<avatar>__copy__<state>.webm`
(the avatar prefix is stripped — output files are named by state only).

Required states: **`intro`**, **`idle`** (loops), **`outro`**. Names with a role:

| clip names | generated as |
|---|---|
| `intro` | initial state, plays once -> idle |
| `idle` | looping default state |
| `outro` | terminal; the director's last row |
| `speaking` / `thinking` | loops entered by `speech.start` / `think.start`, left by `.end` |
| `look_<dir>_in` + `look_<dir>` + `look_<dir>_out` (all three) | gaze chain: `look_<dir>.pressed` / `.released`, hold loop, `cancel` |
| anything else | one-shot (`play:<name>`), returns to idle — name <= 14 chars |

Pipeline (both scripts in `scripts/`; need ffmpeg with libvpx + libopus, and
`pip install jpeglib numpy`):

```
python scripts/webm_to_rfv4.py  work/aria                         # -> work/aria/rfv4/*.rfv4, 34k_opus/*.34k.opus
python scripts/avatar_json.py    work/aria --bg aria_bg.jpg --package dist/
```

- `webm_to_rfv4.py` encodes every WebM (rev3-identical JPEGs, lossless band crop,
  checked against the RFAV-4 spec) and the 34 kbps mono Opus audio.
- `avatar_json.py` — no `avatar.json` yet: generates the state machine from the
  clip names (table above) plus a director script that plays every state once
  (`--order` sets the one-shot order; `think.end` dwell = the thinking clip's
  length; gaze release = max(look_hold_ms, `_in` clip + 1 s)). Existing
  `avatar.json`: keeps the hand-authored machine and script, refreshes only
  `frames` / `duration_ms` / `audio`. `--new` regenerates (old file -> `.bak`),
  `--check` validates without writing. The background is copied if it already
  conforms, else converted (scale + centre-crop to 720x1280 or 1280x720,
  baseline JPEG).
- `--package DIR` writes `DIR/<name>_avatar.zip`:

  ```
  avatars/config.json                  {"version":"1.0.0","active":"<name>"}  (omit: --no-activate)
  avatars/<name>/avatar.json
  avatars/<name>/<bg>.jpg
  avatars/<name>/rfv4/<state>.rfv4     only the clips a state uses
  avatars/<name>/34k_opus/<state>.34k.opus
  README.txt                           install instructions for the end user
  ```

  Stored uncompressed (the clips are already JPEG; zipping them again only costs time).

### Installing on a Tab5 (end user)

**Fastest — the card from a PC:** power the Tab5 off, take out the microSD card,
copy the archive's `avatars` folder to the card root (merge with the existing
`avatars` folder), put the card back, power on. The included `config.json`
makes the new avatar active; it replaces the card's `config.json` (re-add a
`"bg"` / `"format"` override afterwards if one was set).

**Over USB serial, no card removal:** the firmware's `UPLOAD <sd_path> <size>`
command (`src/file_transfer.cpp`, host `scripts/upload_flash.py`) writes files
to the card, then `AVATAR <name>` activates it. Practical only for small updates:
a full avatar is ~130-230 MB of clips, about an hour over the serial link.

## Files

- `/avatars/config.json` on SD — the control file above.
- `assets/avatar_elena.json` — Elena (20 states / 38 transitions / 18 rows;
  `state_machine` = `assets/state_machine.json` verbatim; S121 dwells:
  idle 4000, gaze span 5000, speech 4000, think 10000). `avatar_json.py`
  regenerates the same 20 states and 38 transitions from her clip names.
- `assets/avatar_neko_voss.json` — Neko Voss (20 states / 36 transitions / 20 rows;
  no gaze chains — `look_left_talk` is a plain one-shot; `think.end` dwell 10000 =
  its 120-frame/10.00 s silent thinking clip; one-shots: angry, angry_talk, cry,
  happy, happy_talk, headshake, laugh, look_left_talk, nod, popcorn, sad,
  sad_talk, shy, surprised, surprised_talk; audio only on cry/headshake/laugh/
  nod/popcorn/shy — the rest silent by design).
- `scripts/webm_to_rfv4.py` — WebM -> `.rfv4` + `.34k.opus` (new content).
- `scripts/avatar_json.py` — avatar.json generate / refresh / validate / package.
- `scripts/rfav3_to_rfv4.py`, `scripts/rfv4_check.py` — rev3 -> rev4 converter, RFAV-4 validator.
- `tools/s122_avatar_json.py` — the original hand-tables builder for elena +
  neko_voss (superseded by `avatar_json.py`; kept for history).
