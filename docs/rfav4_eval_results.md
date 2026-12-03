# RFAV rev4 vs rev3 — Tab5 benchmark results

Measured 2026-12-01 on the Tab5 (COM8), branch `rfav-rev4`, `pio run -e bench` (same settings as the
baseline: `RFAV_BENCH_PASSES=3`, `RFAV_TELEMETRY=0`, director off, 3 full runs per avatar, same SD card and
backgrounds). Baseline: `docs/rfav4_eval_baseline.md`.

The rev4 clips are the rev3 clips converted **losslessly** (`scripts/rfav3_to_rfv4.py`): inside the band the
JPEG DCT coefficients are bit-identical, so the comparison changes the container and render path only.
Clips live at `/avatars/<avatar>/rfv4/<clip>.rfv4`; one firmware plays both formats (`Rfav3::open` accepts
version 3 or 4) and prefers `.rfv4` when present (`config.json` `"format"`: `auto` | `rfv4` | `rfav`, or the
`FORMAT` serial command).

Raw logs (repo root, git-ignored): rev4 elena = `bench_rev4_elena2.log`, rev4 neko_voss = `bench_rev4_run.log`
(its elena section is superseded, see "Bug found"). Per-clip CSV: `docs/bench/rev4_bench.csv`.
Reproduce: `python scripts/bench_report.py --compare <rev3 logs> <rev4 logs>`.

## Headline (frame-weighted over all clips; ms unless noted)

| avatar | fmt | frames | drop | miss | sync err | FT p50 | FT p95 | FT max | dec | iv | composite `c` | c2m | present | SD KB/frame | SD read/frame |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| elena | rev3 | 19,260 | 1 | 0 | 0 | 46.6 | 50.8 | 87.7 | 13.1 | 0.46 | 21.2 | 0.21 | 3.2 | 143 | 25.5 |
| elena | **rev4** | 19,260 | **0** | 0 | 0 | **31.0** | **36.1** | 63.2 | 5.6 | 0.09 | 14.9 | 0.08 | 3.3 | **63** | **14.4** |
| neko_voss | rev3 | 27,522 | 1 | 0 | 0 | 52.0 | 56.4 | 85.7 | 13.1 | 0.46 | 26.6 | 0.21 | 3.2 | 153 | 28.3 |
| neko_voss | **rev4** | 23,247 | **0** | 0 | 0 | **39.4** | **44.8** | 74.9 | 7.6 | 0.11 | 21.0 | 0.11 | 3.2 | **91** | **19.5** |

- **FT p95: −29% (elena), −21% (neko)**; p50 −33% / −24%. Budget is 83 ms (12 fps).
- Worst clip p95: elena `lovestruck` 60.6 ms (rev3 61.7), neko `intro` 70.8 ms (rev3 71.3). These clips
  have full-height frames, and rev4 is **no worse than rev3** on them (within noise), as spec section 7 requires.
- The rev3 boot drop (first intro frame, FT ~86 ms) is gone: rev4 FT max is 63/75 ms.
- Noise floor: the run-to-run spread of a clip's FT p95 is ≤ 1.2 ms (rev4) / ≤ 1.3 ms (rev3). Every clip
  except the two full-height ones improves by 10–37%, far outside the noise.
- SD traffic per frame: −56% / −41%; prefetch read time −44% / −31%. Clip set on the card: 298 → 133 MB
  (elena), 386 → 228 MB (neko).
- Zero sync errors, zero misses. Neko's `rep` = 252 over 3 runs = 27 blank frames per pass
  (`intro` 4, `outro` 23, rendered as restore-only frames) plus Neko `shy`'s single REPEAT frame,
  re-presented with no work 9 times (3 runs x 3 passes) without a single "REPEAT ... drop".

## Where the time went

- **Decode** scales with the band: 13.1 → 5.6 / 7.6 ms.
- **Composite `c`** (restores + band composite + per-batch C2M) drops only 30% / 21%. The opaque-pixel
  writes are the same in both formats, so the saving is the transparent rows (mask scan, skip bits, and
  40 → band/32 per-batch syncs). It is still the largest stage, and the next target (spec 8.3).
- **iv** and trailing **c2m**: 0.46 → 0.1 and 0.21 → 0.1 ms. rev4 invalidates only the decoded band of the
  scratch, and does not invalidate fb (CPU-only, per spec 5.4). The trailing safety C2M covers only the touched rows.
- Present (3.2 ms) and the present-gate wait (~9 ms inside FT) are unchanged by the format.

## 24 fps outlook

At 24 fps the budget is 41.7 ms. Elena's rev4 FT p95 (36.1) plus present (3.3) fits with ~2 ms to spare
on banded clips. `lovestruck`, and Neko (44.8) generally, do not. 24 fps would need the composite work
(spec 8.3: partial present, a faster mask path) before it is realistic.

## Per-clip comparison (median across runs)

| avatar | state | ft p50 | ft p95 | Δ p95 | noise (max spread) | decoded-frame ft p50/p95 | band rows | dec | iv | c | c2m | SD KB/fr | rd p50 | drop/miss |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| elena | ahegao | 44.5→26.7 | 47.7→30.1 | -37% | 1.3 | 44.5/47.7→26.7/30.1 | 320 | -64% | -87% | -37% | -73% | 139→49 | -52% | 0/0→0/0 |
| elena | ar15 | 48.9→36.1 | 53.0→40.9 | -23% | 0.4 | 48.9/53.0→36.1/40.9 | 562 | -50% | -75% | -22% | -48% | 146→77 | -35% | 0/0→0/0 |
| elena | gun | 49.0→35.7 | 54.3→44.7 | -18% | 0.3 | 49.0/54.3→35.7/44.7 | 594 | -46% | -74% | -24% | -46% | 146→81 | -34% | 0/0→0/0 |
| elena | happy | 45.4→29.2 | 49.4→33.9 | -31% | 0.5 | 45.4/49.4→29.2/33.9 | 402 | -61% | -83% | -32% | -64% | 138→56 | -47% | 0/0→0/0 |
| elena | heart | 46.5→29.0 | 51.4→35.1 | -32% | 1.0 | 46.5/51.4→29.0/35.1 | 390 | -62% | -83% | -35% | -66% | 144→59 | -46% | 0/0→0/0 |
| elena | idle | 44.4→27.4 | 48.1→31.2 | -35% | 0.8 | 44.4/48.1→27.4/31.2 | 356 | -62% | -85% | -36% | -69% | 138→52 | -46% | 0/0→0/0 |
| elena | intro | 47.4→30.7 | 51.5→35.5 | -31% | 0.2 | 47.4/51.5→30.7/35.5 | 419 | -60% | -82% | -31% | -63% | 139→59 | -46% | 1/0→0/0 |
| elena | look_left | 44.3→33.2 | 47.8→38.8 | -19% | 1.2 | 44.3/47.8→33.2/38.8 | 586 | -51% | -72% | -24% | -40% | 143→76 | -43% | 0/0→0/0 |
| elena | look_left_in | 45.1→35.1 | 50.6→38.4 | -24% | 1.2 | 45.1/50.6→35.1/38.4 | 694 | -44% | -71% | -23% | -40% | 143→87 | -37% | 0/0→0/0 |
| elena | look_left_out | 45.2→27.0 | 49.4→30.8 | -38% | 0.7 | 45.2/49.4→27.0/30.8 | 337 | -65% | -86% | -36% | -71% | 144→53 | -50% | 0/0→0/0 |
| elena | look_right | 44.6→26.8 | 48.3→30.4 | -37% | 0.9 | 44.6/48.3→26.8/30.4 | 322 | -65% | -87% | -36% | -72% | 137→48 | -57% | 0/0→0/0 |
| elena | look_right_in | 44.9→26.9 | 49.0→30.9 | -37% | 0.5 | 44.9/49.0→26.9/30.9 | 325 | -66% | -87% | -35% | -72% | 136→48 | -55% | 0/0→0/0 |
| elena | look_right_out | 44.7→27.3 | 48.7→30.9 | -36% | 1.2 | 44.7/48.7→27.3/30.9 | 330 | -64% | -86% | -35% | -72% | 137→49 | -57% | 0/0→0/0 |
| elena | lovestruck | 57.1→55.2 | 61.7→60.6 | -2% | 0.3 | 57.1/61.7→55.2/60.6 | 1063 | -15% | -53% | -3% | -1% | 154→134 | -5% | 0/0→0/0 |
| elena | make_sandwich | 47.2→29.4 | 51.8→34.5 | -33% | 0.4 | 47.2/51.8→29.4/34.5 | 365 | -63% | -85% | -33% | -68% | 144→56 | -48% | 0/0→0/0 |
| elena | outro | 47.0→30.3 | 51.2→35.2 | -31% | 0.4 | 47.0/51.2→30.3/35.2 | 400 | -62% | -83% | -31% | -63% | 142→58 | -49% | 0/0→0/0 |
| elena | speaking | 44.6→27.9 | 48.4→31.5 | -35% | 0.6 | 44.6/48.4→27.9/31.5 | 367 | -60% | -85% | -35% | -69% | 139→53 | -45% | 0/0→0/0 |
| elena | surprised | 45.2→28.4 | 48.9→33.3 | -32% | 0.5 | 45.2/48.9→28.4/33.3 | 373 | -62% | -85% | -34% | -69% | 145→58 | -48% | 0/0→0/0 |
| elena | thinking | 45.6→27.1 | 49.9→31.8 | -36% | 0.5 | 45.6/49.9→27.1/31.8 | 318 | -65% | -87% | -38% | -73% | 144→51 | -50% | 0/0→0/0 |
| elena | yandere | 48.0→30.5 | 54.6→40.8 | -25% | 1.0 | 48.0/54.6→30.5/40.8 | 414 | -60% | -83% | -31% | -66% | 154→67 | -48% | 0/0→0/0 |
| neko_voss | angry | 52.1→40.8 | 55.5→44.7 | -19% | 0.5 | 52.1/55.5→40.8/44.7 | 675 | -38% | -73% | -18% | -42% | 156→98 | -28% | 0/0→0/0 |
| neko_voss | angry_talk | 50.2→35.9 | 53.8→39.9 | -26% | 0.5 | 50.2/53.8→35.9/39.9 | 548 | -47% | -79% | -26% | -55% | 152→82 | -33% | 0/0→0/0 |
| neko_voss | cry | 59.8→52.8 | 64.5→58.1 | -10% | 0.6 | 59.8/64.5→52.8/58.1 | 828 | -31% | -64% | -9% | -24% | 158→115 | -21% | 0/0→0/0 |
| neko_voss | happy | 50.4→36.9 | 54.0→40.9 | -24% | 0.2 | 50.4/54.0→36.9/40.9 | 581 | -45% | -77% | -24% | -51% | 152→85 | -32% | 0/0→0/0 |
| neko_voss | happy_talk | 50.7→38.2 | 54.3→41.2 | -24% | 0.4 | 50.7/54.3→38.2/41.2 | 618 | -42% | -76% | -23% | -49% | 153→90 | -31% | 0/0→0/0 |
| neko_voss | headshake | 53.2→40.2 | 57.1→46.1 | -19% | 0.7 | 53.2/57.1→40.2/46.1 | 620 | -40% | -75% | -22% | -47% | 153→91 | -30% | 0/0→0/0 |
| neko_voss | idle | 50.4→38.0 | 53.8→40.7 | -24% | 0.4 | 50.4/53.8→38.0/40.7 | 621 | -41% | -76% | -24% | -49% | 154→91 | -30% | 0/0→0/0 |
| neko_voss | intro | 57.8→47.6 | 71.3→70.8 | -1% (within noise) | 0.6 | 57.8/71.3→49.1/70.9 | 841 | -30% | -70% | -11% | -35% | 154→113 | -23% | 1/0→0/0 |
| neko_voss | laugh | 52.4→39.7 | 56.1→43.4 | -23% | 0.3 | 52.4/56.1→39.7/43.4 | 609 | -43% | -76% | -21% | -49% | 153→89 | -32% | 0/0→0/0 |
| neko_voss | look_left_talk | 48.2→34.2 | 52.1→37.8 | -27% | 0.4 | 48.2/52.1→34.2/37.8 | 536 | -52% | -78% | -28% | -52% | 149→79 | -38% | 0/0→0/0 |
| neko_voss | nod | 52.3→39.7 | 55.9→42.9 | -23% | 0.3 | 52.3/55.9→39.7/42.9 | 614 | -42% | -76% | -22% | -48% | 152→89 | -33% | 0/0→0/0 |
| neko_voss | outro | 55.0→42.8 | 60.4→50.6 | -16% | 0.3 | 55.0/60.4→44.7/51.0 | 666 | -43% | -73% | -14% | -41% | 144→91 | -30% | 0/0→0/0 |
| neko_voss | popcorn | 53.1→40.4 | 56.9→44.0 | -23% | 0.4 | 53.1/56.9→40.4/44.0 | 611 | -42% | -76% | -21% | -48% | 155→92 | -33% | 0/0→0/0 |
| neko_voss | sad | 50.0→35.8 | 53.9→41.5 | -23% | 0.2 | 50.0/53.9→35.8/41.5 | 553 | -47% | -79% | -25% | -55% | 153→84 | -34% | 0/0→0/0 |
| neko_voss | sad_talk | 49.6→35.4 | 53.5→40.4 | -24% | 0.5 | 49.6/53.5→35.4/40.4 | 536 | -49% | -80% | -26% | -58% | 152→81 | -37% | 0/0→0/0 |
| neko_voss | shy | 52.2→38.4 | 56.2→43.5 | -23% | 0.3 | 52.2/56.2→38.5/43.6 | 555 | -47% | -77% | -23% | -50% | 152→83 | -35% | 0/0→0/0 |
| neko_voss | speaking | 50.5→38.0 | 53.7→41.0 | -24% | 0.5 | 50.5/53.7→38.0/41.0 | 619 | -42% | -76% | -23% | -49% | 154→91 | -29% | 0/0→0/0 |
| neko_voss | surprised | 50.7→37.5 | 56.4→45.3 | -20% | 0.8 | 50.7/56.4→37.5/45.3 | 596 | -44% | -76% | -23% | -49% | 153→88 | -33% | 0/0→0/0 |
| neko_voss | surprised_talk | 51.6→41.7 | 56.3→49.2 | -13% | 0.7 | 51.6/56.3→41.7/49.2 | 754 | -36% | -71% | -16% | -38% | 154→104 | -24% | 0/0→0/0 |
| neko_voss | thinking | 49.7→34.7 | 53.7→40.0 | -25% | 0.3 | 49.7/53.7→34.7/40.0 | 515 | -50% | -80% | -27% | -59% | 153→80 | -36% | 0/0→0/0 |

## Bug found during the run (fixed)

`setClipByName` first checked for the `.rfv4` with `SD_MMC.exists()`. That call **opens** the file, and the SD
mount allows 5 open files. At a clip switch, the player (File + raw fd), the prefetch (File + raw fd) and
the audio can hold all 5. The check then failed with `ENFILE` ("Too many open files in system") and the
player **silently fell back to the `.rfav`**: elena `make_sandwich` in runs 2–3 and one `speaking` pass. The
fix uses `stat()`, which needs no file handle, and closes the player's own handles before the lookup.
Elena was re-run with the fix (`bench_rev4_elena2.log`): no ENFILE and no `.rfav` opens in 60 clip switches.
Neko never hit it and its data is unaffected.

## Implementation notes (firmware)

- `src/rfav3.h/.cpp`: v4 header and table validation (spec 5.2/9: band alignment, REPEAT rules, record
  bounds vs the data region and header maxima, header CRC). Per-frame `RfFrame` (first row, rows, kind,
  anchor, mask bytes). `readBatchV4` reads one aligned transfer per batch of consecutive records;
  REPEAT/blank frames ride along without SD traffic.
- `src/main.cpp` `renderV4()`: decode the band into `fr_fb` at the band's row offset, then invalidate only the
  band. It restores bg into rows the previous frame covered and this one does not (`g_dirty0/1`; restored skip
  bits set), composites the band in 32-row batches with per-batch C2M, then a safety C2M over the touched rows.
  REPEAT re-presents fb with no work when fb holds the anchor, otherwise it is a miss. The decode runs
  before any fb write, so a failed decode leaves fb intact. The rev3 path is unchanged.
- Bench: `rep=` count plus `ftd` (decoded-frame FT), `rows` (band rows) and `rr` (restored rows) metrics.
- Host test of the reader against real `.rfv4` files (batch and single-frame paths, per-record CRC,
  synthetic REPEAT/blank/gap file, frame-0 REPEAT rejected) caught one batch-sizing bug before the flash.

## Verdict

Worth integrating. It cuts SD bandwidth by 40–56% (the shared resource the WiFi/mic/TTS workloads compete
for), card space by 41–55%, and frame time by 21–29% at p95. It has no regressions on full-height clips,
zero drops, and needs one reader for both formats. Open items before shipping:
1. A visual check on the panel: band edges, clip switches between tall and short bands, and the status chip
   over restored rows. The bench only sees timings and sync errors.
2. ~~An encoder for new content~~ — `scripts/webm_to_rfv4.py` (+ `scripts/avatar_json.py` for avatar.json
   and the end-user package; see `docs/avatar_json_spec.md`).
3. ~~A device test of the REPEAT path~~ — done after all: Neko `shy` has one REPEAT frame and it
   played 9 times in the bench with no drop (corrected 2026-12-02; the first write-up missed it).
