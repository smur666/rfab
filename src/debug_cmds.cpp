// Serial debug commands — see debug_cmds.h.
#include "debug_cmds.h"

#include <Arduino.h>
#include <SD_MMC.h>
#include <esp_system.h>
#include <string.h>

#include "avatar.h"

namespace {

constexpr const char *kConfig = "/avatars/config.json";
constexpr const char *kConfigTmp = "/avatars/config.tmp";

// Same rule avatar.cpp applies to config.json "active": no separators, no
// hidden names, fits AvatarDef::name.
bool validName(const char *n, size_t len) {
  if (len == 0 || len >= 24 || n[0] == '.') return false;
  for (size_t i = 0; i < len; i++) {
    const char c = n[i];
    if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
          (c >= '0' && c <= '9') || c == '_' || c == '-'))
      return false;
  }
  return true;
}

bool sdReady() { return SD_MMC.totalBytes() != 0; }

void cmdAvatars() {
  if (!sdReady()) { printf("AVATARS_ERR sd_not_ready\n"); return; }
  File dir = SD_MMC.open("/avatars");
  if (!dir || !dir.isDirectory()) { printf("AVATARS_ERR no_avatars_dir\n"); return; }
  char list[256] = {0};
  size_t used = 0;
  int n = 0;
  for (File e = dir.openNextFile(); e; e = dir.openNextFile()) {
    if (!e.isDirectory()) { e.close(); continue; }
    const char *name = strrchr(e.name(), '/');
    name = name ? name + 1 : e.name();
    char path[64];
    snprintf(path, sizeof(path), "/avatars/%s/avatar.json", name);
    const bool ok = strlen(name) < 24 && SD_MMC.exists(path);
    if (ok) {
      const int w = snprintf(list + used, sizeof(list) - used, "%s%s",
                             n ? "," : "", name);
      if (w > 0 && used + (size_t)w < sizeof(list)) { used += (size_t)w; n++; }
    }
    e.close();
  }
  dir.close();
  printf("AVATARS active=%s%s available=%s\n", av::activeName(),
         av::fromSd() ? "" : "(built-in)", n ? list : "(none)");
}

// Write /avatars/config.json = {"version":"1.0.0","active":<name>[,"bg":<bg>]}
// via a temp file, so a failed write never leaves a truncated config behind.
bool writeConfig(const char *name) {
  char json[160];
  const char *bg = av::configBg();
  const int len = (bg && bg[0])
      ? snprintf(json, sizeof(json),
                 "{\"version\":\"1.0.0\",\"active\":\"%s\",\"bg\":\"%s\"}\n", name, bg)
      : snprintf(json, sizeof(json),
                 "{\"version\":\"1.0.0\",\"active\":\"%s\"}\n", name);
  if (len <= 0 || (size_t)len >= sizeof(json)) return false;
  File t = SD_MMC.open(kConfigTmp, "w");
  if (!t) return false;
  const size_t w = t.write((const uint8_t *)json, (size_t)len);
  t.close();
  if (w != (size_t)len) { SD_MMC.remove(kConfigTmp); return false; }
  if (SD_MMC.exists(kConfig) && !SD_MMC.remove(kConfig)) { SD_MMC.remove(kConfigTmp); return false; }
  return SD_MMC.rename(kConfigTmp, kConfig);
}

void rebootSoon(const char *why) {
  printf("%s — rebooting\n", why);
  fflush(stdout);
  delay(300);  // let the reply drain over CDC
  esp_restart();
}

void cmdAvatar(const char *args) {
  while (*args == ' ') args++;
  const char *sp = strchr(args, ' ');
  const size_t nlen = sp ? (size_t)(sp - args) : strlen(args);
  bool restart = true;
  if (sp) {
    const char *opt = sp;
    while (*opt == ' ') opt++;
    if (strcmp(opt, "norestart") == 0) restart = false;
    else if (*opt) { printf("AVATAR_ERR bad_option (use: AVATAR <name> [norestart])\n"); return; }
  }
  if (!validName(args, nlen)) { printf("AVATAR_ERR bad_name\n"); return; }
  char name[24];
  memcpy(name, args, nlen);
  name[nlen] = 0;
  if (!sdReady()) { printf("AVATAR_ERR sd_not_ready\n"); return; }
  char path[64];
  snprintf(path, sizeof(path), "/avatars/%s/avatar.json", name);
  if (!SD_MMC.exists(path)) { printf("AVATAR_ERR not_found %s\n", path); return; }
  if (!writeConfig(name)) { printf("AVATAR_ERR config_write_failed\n"); return; }
  printf("AVATAR_OK %s — /avatars/config.json written (was %s)\n", name, av::activeName());
  if (restart) rebootSoon("AVATAR");
  else printf("AVATAR %s takes effect on the next boot\n", name);
}

}  // namespace

bool dbg_command(const char *line) {
  if (strcmp(line, "AVATARS") == 0) { cmdAvatars(); return true; }
  if (strncmp(line, "AVATAR ", 7) == 0) { cmdAvatar(line + 7); return true; }
  if (strcmp(line, "REBOOT") == 0) { printf("REBOOT_OK\n"); rebootSoon("REBOOT"); return true; }
  return false;
}
