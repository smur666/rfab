#!/usr/bin/env python3
"""Send one debug command to the Tab5 over USB serial and print its reply.

Commands (receiver: src/debug_cmds.cpp, dispatched by the file-transfer task):
    AVATARS                  list avatars on the SD + the active one
    AVATAR <name>            write /avatars/config.json and reboot into <name>
    AVATAR <name> norestart  write config.json only (next boot)
    REBOOT                   restart the Tab5

Usage (STOP the serial monitor first — the port is shared):
    python scripts/tab5_cmd.py --port COM8 AVATARS
    python scripts/tab5_cmd.py --port COM8 AVATAR neko_voss
"""
import argparse
import sys
import time

try:
    import serial
except ImportError:
    sys.exit("pyserial is required: pip install pyserial")

REPLIES = ("AVATARS", "AVATAR_", "AVATAR ", "REBOOT", "ft: (line ignored")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", required=True, help="e.g. COM8")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--timeout", type=float, default=5.0, help="seconds to wait for the reply")
    ap.add_argument("command", nargs="+", help="e.g. AVATAR neko_voss")
    args = ap.parse_args()
    line = " ".join(args.command).strip()

    with serial.Serial(args.port, args.baud, timeout=0.2) as ser:
        time.sleep(0.2)
        ser.reset_input_buffer()
        ser.write((line + "\n").encode("utf-8"))
        ser.flush()
        deadline = time.monotonic() + args.timeout
        got = False
        while time.monotonic() < deadline:
            raw = ser.readline()
            if not raw:
                continue
            s = raw.decode("utf-8", errors="replace").strip()
            if s.startswith(REPLIES):  # skip interleaved player telemetry
                print(s)
                got = True
                if "ERR" in s or s.startswith(("AVATARS ", "REBOOT")) or "next boot" in s:
                    break
                if s.startswith("AVATAR_OK") and "norestart" not in line:
                    break  # the device reboots now
        if not got:
            sys.exit(f"no reply to {line!r} within {args.timeout:.0f} s "
                     "(is the monitor still holding the port?)")


if __name__ == "__main__":
    main()
