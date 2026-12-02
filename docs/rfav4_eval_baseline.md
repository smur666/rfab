# RFAV rev3 baseline — Tab5 benchmark (for the rev4 comparison)

Measured 2026-12-01 on the Tab5 (COM8), `main` @ the bench/telemetry commit, `pio run -e bench`
(`RFAV_BENCH=1`, `RFAV_BENCH_PASSES=3`, `RFAV_TELEMETRY=0`). Director off; every state's clip of the
avatar played 3 full passes in avatar.json order; the bench walked elena -> neko_voss unattended
(config.json + reboot) and restored elena. Same SD card, same backgrounds as the shipped show.

Raw logs: `bench_rev3_run.log`, `bench_rev3_run2.log` (repo root, git-ignored). Per-clip CSV:
`docs/bench/rev3_baseline.csv`. Re-summarise: `python scripts/bench_report.py bench_rev3_run.log bench_rev3_run2.log`.

## Headline (frame-weighted over all clips; ms unless noted)

| avatar | frames | drop | miss | sync err | FT p50 | FT p95 | FT max | dec | iv | composite `c` | c2m | present | SD KB/frame | SD read/frame (prefetch) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| elena | 19,260 | 1 | 0 | 0 | 46.6 | 50.8 | 87.7 | 13.1 | 0.5 | 21.2 | 0.2 | 3.2 | 143 | 25.5 |
| neko_voss | 27,522 | 1 | 0 | 0 | 52.0 | 56.4 | 85.7 | 13.1 | 0.5 | 26.6 | 0.2 | 3.2 | 153 | 28.3 |

Budget is 83 ms/frame (12 fps). The only drops are the first frame after boot (intro, FT ~86 ms).

**Noise floor:** the run-to-run spread of a clip's FT p95 is at most 1.3 ms (elena) and 0.7 ms (neko).
A rev4 change smaller than ~1.5 ms in FT p95 is not distinguishable from noise.

## Where the frame time goes (rev3)

- **Composite `c` (19–34 ms) is the largest stage** and tracks character size (neko > elena;
  `lovestruck`, `cry` and neko `intro` are the largest). It includes the mask scan over all 1,280 rows and
  the 40 per-batch C2M syncs, which rev4 limits to the band; the opaque-pixel writes themselves don't shrink.
- **JPEG decode is a flat ~13 ms** (always 1,280 rows) — rev4 decodes only the band.
- `iv` 0.5, trailing `c2m` 0.2 and present 3.2 ms are small; FT also carries ~9 ms of present-gate
  wait (previous DMA2D copy) that rev4 won't change.
- SD: 136–158 KB and 23–30 ms per frame on the prefetch task (off the FT path, but it sets the SD headroom
  the planned WiFi/mic/TTS workloads share).

## rev4 prediction from the lossless conversion (`scripts/rfav3_to_rfv4.py`)

Every rev3 clip converted to `.rfv4` with bit-identical DCT coefficients inside the band
(`--verify`; `scripts/rfv4_check.py` passes all 40). Files: `assets/rfv4/<avatar>/`.

| avatar | band f (mean) | SD per frame | clip set size |
|---|---|---|---|
| elena | 0.25–0.46 typical (`lovestruck` 0.83, some full-height frames) | ~140 → ~50–80 KB | 298 → 133 MB (−55%) |
| neko_voss | 0.40–0.65 | ~153 → ~80–115 KB | 386 → 228 MB (−41%) |

No REPEAT frames (generated video is never pixel-static); neko `intro`/`outro` have 4/23 blank frames.

## Per-clip baseline (median across runs)

| avatar | state | fmt | runs | ft p50 | ft p95 | ft95 spread | ft max | dec | iv | c | c2m | pres | SD KB/fr | rd p50/p95 | drop | miss | ce |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| elena | ahegao | v3 | 3 | 44.5 | 47.7 | 1.3 | 52.4 | 13.2 | 0.5 | 19.3 | 0.2 | 3.2 | 139 | 23.9/27.1 | 0 | 0 | 0 |
| elena | ar15 | v3 | 3 | 48.9 | 53.0 | 0.4 | 58.3 | 13.1 | 0.5 | 23.1 | 0.2 | 3.2 | 146 | 27.0/30.2 | 0 | 0 | 0 |
| elena | gun | v3 | 3 | 49.0 | 54.3 | 0.3 | 57.9 | 13.2 | 0.5 | 23.4 | 0.2 | 3.2 | 146 | 26.8/30.4 | 0 | 0 | 0 |
| elena | happy | v3 | 3 | 45.4 | 49.4 | 0.5 | 55.6 | 13.0 | 0.5 | 20.4 | 0.2 | 3.2 | 138 | 24.7/27.8 | 0 | 0 | 0 |
| elena | heart | v3 | 3 | 46.5 | 51.4 | 1.0 | 55.5 | 13.4 | 0.5 | 20.9 | 0.2 | 3.2 | 144 | 25.9/29.2 | 0 | 0 | 0 |
| elena | idle | v3 | 3 | 44.4 | 48.1 | 0.8 | 55.0 | 12.9 | 0.5 | 19.4 | 0.2 | 3.2 | 138 | 25.1/28.8 | 0 | 0 | 0 |
| elena | intro | v3 | 3 | 47.4 | 51.5 | 0.2 | 87.7 | 13.3 | 0.5 | 22.0 | 0.2 | 3.2 | 139 | 25.8/28.8 | 1 | 0 | 0 |
| elena | look_left | v3 | 3 | 44.3 | 47.8 | 0.8 | 55.9 | 13.2 | 0.5 | 18.7 | 0.2 | 3.2 | 143 | 24.1/27.9 | 0 | 0 | 0 |
| elena | look_left_in | v3 | 3 | 45.1 | 50.6 | 1.2 | 54.0 | 13.8 | 0.5 | 19.5 | 0.2 | 3.3 | 143 | 23.4/27.9 | 0 | 0 | 0 |
| elena | look_left_out | v3 | 3 | 45.2 | 49.4 | 0.7 | 52.6 | 13.8 | 0.5 | 19.5 | 0.2 | 3.3 | 144 | 23.6/28.1 | 0 | 0 | 0 |
| elena | look_right | v3 | 3 | 44.6 | 48.3 | 0.9 | 52.4 | 13.3 | 0.5 | 19.5 | 0.2 | 3.2 | 137 | 23.1/26.7 | 0 | 0 | 0 |
| elena | look_right_in | v3 | 3 | 44.9 | 49.0 | 0.5 | 54.3 | 13.5 | 0.5 | 19.5 | 0.2 | 3.3 | 136 | 23.3/26.8 | 0 | 0 | 0 |
| elena | look_right_out | v3 | 3 | 44.7 | 48.7 | 1.2 | 53.9 | 13.1 | 0.5 | 19.5 | 0.2 | 3.3 | 137 | 23.5/26.9 | 0 | 0 | 0 |
| elena | lovestruck | v3 | 3 | 57.1 | 61.7 | 0.3 | 64.2 | 13.0 | 0.5 | 31.7 | 0.2 | 3.3 | 154 | 28.9/34.6 | 0 | 0 | 0 |
| elena | make_sandwich | v3 | 3 | 47.2 | 51.8 | 0.4 | 59.4 | 13.1 | 0.5 | 21.3 | 0.2 | 3.3 | 144 | 26.0/29.9 | 0 | 0 | 0 |
| elena | outro | v3 | 3 | 47.0 | 51.2 | 0.4 | 59.4 | 13.1 | 0.5 | 21.4 | 0.2 | 3.2 | 142 | 25.6/28.9 | 0 | 0 | 0 |
| elena | speaking | v3 | 3 | 44.6 | 48.4 | 0.6 | 52.8 | 12.8 | 0.5 | 19.6 | 0.2 | 3.3 | 139 | 25.4/29.1 | 0 | 0 | 0 |
| elena | surprised | v3 | 3 | 45.2 | 48.9 | 0.3 | 52.8 | 13.4 | 0.5 | 19.8 | 0.2 | 3.2 | 145 | 24.8/28.8 | 0 | 0 | 0 |
| elena | thinking | v3 | 3 | 45.6 | 49.9 | 0.4 | 55.9 | 13.3 | 0.5 | 20.2 | 0.2 | 3.3 | 144 | 25.2/28.9 | 0 | 0 | 0 |
| elena | yandere | v3 | 3 | 48.0 | 54.6 | 1.0 | 58.5 | 13.1 | 0.5 | 21.9 | 0.2 | 3.3 | 154 | 27.2/31.9 | 0 | 0 | 0 |
| neko_voss | angry | v3 | 4 | 52.1 | 55.5 | 0.5 | 64.0 | 13.3 | 0.5 | 26.2 | 0.2 | 3.2 | 156 | 28.5/31.9 | 0 | 0 | 0 |
| neko_voss | angry_talk | v3 | 4 | 50.2 | 53.8 | 0.5 | 65.4 | 13.3 | 0.5 | 24.8 | 0.2 | 3.3 | 152 | 27.5/30.9 | 0 | 0 | 0 |
| neko_voss | cry | v3 | 4 | 59.8 | 64.5 | 0.2 | 68.5 | 13.1 | 0.5 | 34.4 | 0.2 | 3.2 | 158 | 30.1/36.5 | 0 | 0 | 0 |
| neko_voss | happy | v3 | 4 | 50.4 | 54.0 | 0.2 | 63.8 | 13.3 | 0.5 | 25.1 | 0.2 | 3.2 | 152 | 27.6/30.6 | 0 | 0 | 0 |
| neko_voss | happy_talk | v3 | 3 | 50.7 | 54.3 | 0.4 | 63.6 | 13.2 | 0.5 | 25.4 | 0.2 | 3.3 | 153 | 28.0/31.2 | 0 | 0 | 0 |
| neko_voss | headshake | v3 | 3 | 53.2 | 57.1 | 0.3 | 66.5 | 12.9 | 0.5 | 27.5 | 0.2 | 3.3 | 153 | 29.1/32.4 | 0 | 0 | 0 |
| neko_voss | idle | v3 | 4 | 50.4 | 53.8 | 0.4 | 64.7 | 12.7 | 0.5 | 25.3 | 0.2 | 3.2 | 154 | 29.2/33.6 | 0 | 0 | 0 |
| neko_voss | intro | v3 | 4 | 57.8 | 71.3 | 0.6 | 85.7 | 13.3 | 0.5 | 33.0 | 0.2 | 3.2 | 154 | 28.4/35.2 | 1 | 0 | 0 |
| neko_voss | laugh | v3 | 3 | 52.4 | 56.1 | 0.2 | 69.1 | 13.2 | 0.5 | 26.9 | 0.2 | 3.2 | 153 | 28.3/31.8 | 0 | 0 | 0 |
| neko_voss | look_left_talk | v3 | 3 | 48.2 | 52.1 | 0.4 | 59.6 | 13.5 | 0.5 | 23.0 | 0.2 | 3.3 | 149 | 26.2/29.7 | 0 | 0 | 0 |
| neko_voss | nod | v3 | 3 | 52.3 | 55.9 | 0.3 | 69.2 | 13.1 | 0.5 | 26.8 | 0.2 | 3.2 | 152 | 28.7/31.7 | 0 | 0 | 0 |
| neko_voss | outro | v3 | 4 | 55.0 | 60.4 | 0.3 | 64.8 | 13.2 | 0.5 | 30.0 | 0.2 | 3.2 | 144 | 26.7/32.7 | 0 | 0 | 0 |
| neko_voss | popcorn | v3 | 3 | 53.1 | 56.9 | 0.2 | 69.6 | 13.1 | 0.5 | 27.6 | 0.2 | 3.3 | 155 | 29.1/32.3 | 0 | 0 | 0 |
| neko_voss | sad | v3 | 3 | 50.0 | 53.9 | 0.2 | 62.8 | 13.3 | 0.5 | 24.6 | 0.2 | 3.2 | 153 | 27.5/31.2 | 0 | 0 | 0 |
| neko_voss | sad_talk | v3 | 3 | 49.6 | 53.5 | 0.3 | 64.0 | 13.3 | 0.5 | 24.3 | 0.2 | 3.2 | 152 | 27.2/30.9 | 0 | 0 | 0 |
| neko_voss | shy | v3 | 3 | 52.2 | 56.2 | 0.2 | 67.8 | 12.9 | 0.5 | 26.6 | 0.2 | 3.2 | 152 | 28.6/32.2 | 0 | 0 | 0 |
| neko_voss | speaking | v3 | 4 | 50.5 | 53.7 | 0.2 | 66.7 | 13.0 | 0.5 | 25.4 | 0.2 | 3.3 | 154 | 28.7/33.0 | 0 | 0 | 0 |
| neko_voss | surprised | v3 | 3 | 50.7 | 56.4 | 0.7 | 62.5 | 13.2 | 0.5 | 25.1 | 0.2 | 3.3 | 153 | 27.4/30.5 | 0 | 0 | 0 |
| neko_voss | surprised_talk | v3 | 4 | 51.6 | 56.3 | 0.7 | 65.6 | 13.4 | 0.5 | 26.0 | 0.2 | 3.3 | 154 | 28.0/31.1 | 0 | 0 | 0 |
| neko_voss | thinking | v3 | 4 | 49.7 | 53.7 | 0.2 | 64.5 | 13.1 | 0.5 | 24.2 | 0.2 | 3.2 | 153 | 27.3/30.5 | 0 | 0 | 0 |

(ms; `SD KB/fr` = bytes read per frame; `rd` = prefetch SD read time per frame, batch-amortised.)

## Notes for the rev4 runs

- Run rev3 and rev4 **in one firmware and one session** (reader picks the format by magic/version) and
  compare with `python scripts/bench_report.py --compare rev3.log rev4.log`.
- Opening/closing COM8 resets the Tab5 (USB-CDC DTR/RTS). A monitor that dies mid-run restarts the bench
  from run 1 of the configured avatar; per-clip lines stay valid, the report just gets more samples.
- `lovestruck` (elena) and neko `intro` contain full-height frames: they are the spec's worst-case
  (no-regression) check.
