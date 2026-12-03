// ============================================================================
// Serial debug commands (host -> Tab5, same line channel as UPLOAD/SET_WIFI;
// dispatched from the file-transfer rx task on core 1 — never the render path).
//
//   AVATARS                  -> AVATARS active=<name> available=<a>,<b>,...
//   AVATAR <name>            -> AVATAR_OK ...  then reboots into <name>
//   AVATAR <name> norestart  -> AVATAR_OK ...  (takes effect on the next boot)
//   REBOOT                   -> REBOOT_OK      then esp_restart()
//
// AVATAR rewrites /avatars/config.json ("active", keeping any "bg" override)
// — the S132 control plane avatar.cpp reads at boot — so a switch needs no
// reflash and no SD-card shuffle. One avatar per boot (av::load() runs once),
// hence the reboot. A bad pick can't wedge the device: av::load() falls back
// to the candidate list / built-in Elena exactly as before.
//
// Host side: scripts/tab5_cmd.py (stop the serial monitor first).
// ============================================================================
#pragma once

// Returns true if `line` was a debug command (handled + replied to).
bool dbg_command(const char *line);

// Shared with the benchmark (bench.cpp) — it walks every avatar unattended.
// Avatars on the SD (dirs with an avatar.json), sorted by name; returns count.
int dbg_list_avatars(char names[][24], int max);
// Point /avatars/config.json at `name` (keeps any "bg" override). No reboot.
bool dbg_set_active(const char *name);
