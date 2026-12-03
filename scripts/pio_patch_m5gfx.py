# PlatformIO pre-build hook (platformio.ini: extra_scripts = pre:scripts/pio_patch_m5gfx.py)
#
# Runs scripts/patch_m5gfx.py before every build, so every env's own M5GFX copy
# (.pio/libdeps/<env>/M5GFX@...) carries the rfab double-buffer present path and
# the rfab_poc_* hooks main.cpp links against. Without it a new env (e.g.
# [env:bench]) or a libdeps re-fetch fails to link with
# "undefined reference to rfab_poc_waitpresent". patch_m5gfx.py is idempotent
# (identical copies are skipped), so this costs a few hash checks per build.
Import("env")  # noqa: F821 (SCons global)

import subprocess
from pathlib import Path

script = Path(env.subst("$PROJECT_DIR")) / "scripts" / "patch_m5gfx.py"  # noqa: F821
r = subprocess.run([env.subst("$PYTHONEXE"), str(script)],  # noqa: F821
                   capture_output=True, text=True)
out = (r.stdout + r.stderr).strip()
if r.returncode != 0:
    print("pio_patch_m5gfx: WARNING —", out or f"exit {r.returncode}")
elif "PATCHING" in out:
    print("pio_patch_m5gfx:", out)
