// ============================================================================
// Build switches for performance instrumentation. Product builds carry none
// of the benchmark code; the defaults keep today's dev behavior.
//
//   RFAV_TELEMETRY (default 1) — the 1 Hz "rfav3: f=... FT=..." serial line
//                     (printf + heap walks once a second on the render task).
//                     Product builds: -DRFAV_TELEMETRY=0.
//   RFAV_BENCH     (default 0) — benchmark mode, [env:bench] in platformio.ini:
//                     the director is OFF and every state's clip of the
//                     active avatar plays RFAV_BENCH_PASSES full passes in
//                     avatar.json order, with per-frame stage times kept in
//                     PSRAM and one "BENCH ..." summary line per clip
//                     (p50/p95/max), printed at the clip switch — outside the
//                     timed path. Parse with scripts/bench_report.py.
//
// Bench line fields (µs unless noted), each as p50/p95/max over the clip's
// frames: ft (frame work: gate+sd+dec+iv+composite+c2m), sdw (player slot
// wait / inline read), dec (HW JPEG), iv (M2C invalidates), c (composite +
// per-batch C2M), c2m (trailing C2M), pres (UI bar + present), sdB (SD bytes
// per frame), rd (prefetch SD read time per frame, batch-amortized).
// ============================================================================
#pragma once

#include <stdint.h>

#ifndef RFAV_TELEMETRY
#define RFAV_TELEMETRY 1
#endif

#ifndef RFAV_BENCH
#define RFAV_BENCH 0
#endif

#if RFAV_BENCH
#ifndef RFAV_BENCH_PASSES
#define RFAV_BENCH_PASSES 3
#endif

namespace bench {

struct Frame {
  uint32_t ft_us, sdw_us, dec_us, iv_us, c_us, c2m_us, pres_us, sd_bytes;
  bool ok;         // makeFrame succeeded (stage fields valid)
  bool presented;  // presented on the grid (false + ok = overrun drop)
};

// playerTask prologue: allocate, start at the current FSM state.
void begin(uint8_t start_state, uint32_t gen, uint32_t sync_errs);
bool active();
// playerTask, once per frame slot (after the present/drop decision).
void frame(const Frame &f);
// prefetch task (core 0): one SD batch read of `nframes` frames for clip
// generation `gen`, `rd_us_per_frame` = batch time / nframes.
void sdRead(uint32_t gen, uint32_t rd_us_per_frame, int nframes);
// playerTask at clip end: count the pass; after the last pass print the
// clip's BENCH line and move on. Returns the state to enter next.
uint8_t clipDone(uint32_t gen, uint8_t cur_state, const char *clip_file,
                 unsigned fmt_version, uint32_t sync_errs);

}  // namespace bench
#endif  // RFAV_BENCH
