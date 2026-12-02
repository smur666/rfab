// Benchmark mode — see perf_bench.h. Compiled out entirely unless RFAV_BENCH.
#include "perf_bench.h"

#if RFAV_BENCH
#include <Arduino.h>
#include <esp_heap_caps.h>
#include <esp_system.h>
#include <string.h>
#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <algorithm>

#include "avatar.h"
#include "debug_cmds.h"  // dbg_list_avatars / dbg_set_active (avatar walk)

namespace bench {
namespace {

constexpr int kPasses = RFAV_BENCH_PASSES;
constexpr int kMax = 4096;  // samples per metric per clip (300 frames x 3 passes fits)

enum { M_FT, M_SDW, M_DEC, M_IV, M_C, M_C2M, M_PRES, M_BYTES, M_RD, M_FTD, M_ROWS, M_RR, M_N };
const char *const kName[M_N] = {"ft", "sdw", "dec", "iv", "c", "c2m", "pres", "sdB", "rd",
                                "ftd", "rows", "rr"};

uint32_t *s_v[M_N] = {};
int s_n[M_N] = {};
bool s_ok = false;

// current clip record (spans kPasses clip generations)
uint8_t s_state = 0, s_start = 0;
int s_pass = 0;
uint32_t s_gen0 = 0;  // first clip generation of this record (prefetch samples >= it)
uint32_t s_frames = 0, s_pres = 0, s_drop = 0, s_miss = 0, s_rep = 0, s_ce0 = 0;

// run totals
uint32_t s_run = 1, s_run_clips = 0, s_run_frames = 0, s_run_drop = 0, s_run_miss = 0;
uint32_t s_run_worst_p95 = 0;
int64_t s_run_t0 = 0;

portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;  // M_RD is written from core 0

inline void push(int m, uint32_t v) {
  if (s_n[m] < kMax) s_v[m][s_n[m]++] = v;
}

uint32_t pct(const uint32_t *a, int n, int p) {  // a sorted; nearest-rank
  if (n <= 0) return 0;
  int k = (int)(((int64_t)p * n + 99) / 100) - 1;
  if (k < 0) k = 0;
  if (k >= n) k = n - 1;
  return a[k];
}

void resetRecord(uint32_t gen0, uint32_t ce) {
  portENTER_CRITICAL(&s_mux);
  for (int m = 0; m < M_N; m++) s_n[m] = 0;
  s_gen0 = gen0;
  portEXIT_CRITICAL(&s_mux);
  s_frames = s_pres = s_drop = s_miss = s_rep = 0;
  s_pass = 0;
  s_ce0 = ce;
}

void printRecord(const char *clip_file, unsigned fmt, uint32_t ce) {
  const av::AvatarDef *avd = av::active();
  // snapshot the core-0 metric under the lock, then sort everything at leisure
  portENTER_CRITICAL(&s_mux);
  const int n_rd = s_n[M_RD];
  s_n[M_RD] = 0;  // further samples for this record are ignored (gen moves on)
  s_gen0 = 0xFFFFFFFFu;
  portEXIT_CRITICAL(&s_mux);

  char buf[900];
  int w = snprintf(buf, sizeof(buf),
                   "BENCH run=%lu avatar=%s state=%s clip=%s fmt=v%u passes=%d "
                   "frames=%lu pres=%lu drop=%lu miss=%lu ce=%lu rep=%lu",
                   (unsigned long)s_run, avd->name, avd->states[s_state].name,
                   clip_file, fmt, kPasses, (unsigned long)s_frames,
                   (unsigned long)s_pres, (unsigned long)s_drop,
                   (unsigned long)s_miss, (unsigned long)(ce - s_ce0),
                   (unsigned long)s_rep);
  uint32_t ft_p95 = 0;
  for (int m = 0; m < M_N && w > 0 && w < (int)sizeof(buf); m++) {
    const int n = (m == M_RD) ? n_rd : s_n[m];
    std::sort(s_v[m], s_v[m] + n);
    uint64_t sum = 0;
    for (int k = 0; k < n; k++) sum += s_v[m][k];
    const uint32_t p95 = pct(s_v[m], n, 95);
    if (m == M_FT) ft_p95 = p95;
    w += snprintf(buf + w, sizeof(buf) - w, " %s=%lu/%lu/%lu/%lu", kName[m],
                  (unsigned long)pct(s_v[m], n, 50), (unsigned long)p95,
                  (unsigned long)(n ? s_v[m][n - 1] : 0),
                  (unsigned long)(n ? sum / (uint64_t)n : 0));
  }
  printf("%s\n", buf);
  s_run_clips++;
  s_run_frames += s_frames;
  s_run_drop += s_drop;
  s_run_miss += s_miss;
  if (ft_p95 > s_run_worst_p95) s_run_worst_p95 = ft_p95;
}

}  // namespace

void begin(uint8_t start_state, uint32_t gen, uint32_t sync_errs) {
  for (int m = 0; m < M_N; m++) {
    s_v[m] = (uint32_t *)heap_caps_malloc(kMax * sizeof(uint32_t), MALLOC_CAP_SPIRAM);
    if (!s_v[m]) {
      printf("BENCH disabled — PSRAM alloc failed\n");
      return;
    }
  }
  const av::AvatarDef *avd = av::active();
  s_state = s_start = (start_state < avd->nStates) ? start_state : avd->initial;
  resetRecord(gen, sync_errs);
  s_run_t0 = esp_timer_get_time();
  s_ok = true;
  printf("BENCH begin avatar=%s states=%u passes=%d start=%s (fields: p50/p95/max/mean, us; sdB bytes)\n",
         avd->name, (unsigned)avd->nStates, kPasses, avd->states[s_state].name);
}

bool active() { return s_ok; }

void frame(const Frame &f) {
  if (!s_ok) return;
  s_frames++;
  push(M_FT, f.ft_us);
  if (!f.ok) { s_miss++; return; }
  if (f.presented) { s_pres++; push(M_PRES, f.pres_us); }
  else s_drop++;
  if (f.kind != 0) { s_rep++; return; }  // rev4 REPEAT / blank: no decode work
  push(M_FTD, f.ft_us);
  push(M_SDW, f.sdw_us);
  push(M_DEC, f.dec_us);
  push(M_IV, f.iv_us);
  push(M_C, f.c_us);
  push(M_C2M, f.c2m_us);
  push(M_BYTES, f.sd_bytes);
  push(M_ROWS, f.rows);
  push(M_RR, f.rr);
}

void sdRead(uint32_t gen, uint32_t rd_us_per_frame, int nframes) {
  if (!s_ok) return;
  portENTER_CRITICAL(&s_mux);
  if (gen >= s_gen0)
    for (int k = 0; k < nframes; k++) push(M_RD, rd_us_per_frame);
  portEXIT_CRITICAL(&s_mux);
}

uint8_t clipDone(uint32_t gen, uint8_t cur_state, const char *clip_file,
                 unsigned fmt_version, uint32_t sync_errs) {
  if (!s_ok) return cur_state;
  if (++s_pass < kPasses) return s_state;  // next pass of the same clip
  printRecord(clip_file, fmt_version, sync_errs);
  const av::AvatarDef *avd = av::active();
  uint8_t nxt = (uint8_t)((s_state + 1) % avd->nStates);
  if (nxt == s_start) {
    printf("BENCH run=%lu done avatar=%s clips=%lu frames=%lu drop=%lu miss=%lu "
           "worst_ft_p95=%lu secs=%lu\n",
           (unsigned long)s_run, avd->name, (unsigned long)s_run_clips,
           (unsigned long)s_run_frames, (unsigned long)s_run_drop,
           (unsigned long)s_run_miss, (unsigned long)s_run_worst_p95,
           (unsigned long)((esp_timer_get_time() - s_run_t0) / 1000000));
    s_run++;
    s_run_clips = s_run_frames = s_run_drop = s_run_miss = s_run_worst_p95 = 0;
    s_run_t0 = esp_timer_get_time();
    if (RFAV_BENCH_RUNS > 0 && s_run > RFAV_BENCH_RUNS) {
      // This avatar is done: walk to the next one (sorted), or finish.
      static char names[16][24];
      const int n = dbg_list_avatars(names, 16);
      int at = -1;
      for (int k = 0; k < n; k++)
        if (strcmp(names[k], avd->name) == 0) at = k;
      if (at >= 0 && at + 1 < n) {
        const bool ok = dbg_set_active(names[at + 1]);
        printf("BENCH avatar %s complete (%d runs) — next avatar=%s%s\n", avd->name,
               RFAV_BENCH_RUNS, names[at + 1], ok ? " — rebooting" : " — config write FAILED, stopping");
        if (ok) { fflush(stdout); delay(300); esp_restart(); }
      } else {
        const bool ok = (n > 0 && strcmp(names[0], avd->name) != 0) ? dbg_set_active(names[0]) : true;
        printf("BENCH ALL DONE — last avatar=%s; config.json active=%s%s; normal show resumes\n",
               avd->name, n > 0 ? names[0] : avd->name, ok ? "" : " (restore FAILED)");
      }
      s_ok = false;  // director + FSM take over again (dirTick / clip end check active())
      return cur_state;
    }
  }
  s_state = nxt;
  resetRecord(gen + 1, sync_errs);  // the caller's enterClipForState bumps the gen
  return nxt;
}

}  // namespace bench
#endif  // RFAV_BENCH
