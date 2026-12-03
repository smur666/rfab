#!/usr/bin/env python3
"""Send one debug command to the Tab5 over USB serial and print its reply.

Commands (receiver: src/debug_cmds.cpp, dispatched by the file-transfer task):
    AVATARS                  list avatars on the SD + the active one
    AVATAR <name>            write /avatars/config.json and reboot into <name>
    AVATAR <name> norestart  write config.json only (next boot)
    FORMAT auto|rfv4|rfav    clip format to play (config.json "format") and reboot
    REBOOT                   restart the Tab5
    SET_WIFI <ssid> [<pass>] WiFi credentials -> NVS (bare SET_WIFI clears)
    SET_TOKEN <hex>          rfab.ai device token -> NVS (living-avatar build; never echoed)

Usage (STOP the serial monitor first — the port is shared):
    python scripts/tab5_cmd.py --port COM8 AVATARS
    python scripts/tab5_cmd.py --port COM8 AVATAR elena

Opening the port can reset the Tab5 (USB-CDC DTR/RTS). The script opens with
DTR/RTS held low to avoid that; if the device resets anyway (boot output seen),
it waits for the boot to go quiet and sends the command again.
"""
import argparse
import sys
import time

try:
    import serial
except ImportError:
    sys.exit("pyserial is required: pip install pyserial")

REPLIES = ("AVATARS", "AVATAR_", "AVATAR ", "FORMAT_", "REBOOT", "TOKEN_", "WIFI_", "ft: (line ignored")
# lines that mean the Tab5 is (re)booting
BOOT_MARKS = ("ESP-ROM:", "rst:", "boot:", "heap[setup", "avatar:", "sd:")


def open_port(port, baud):
    ser = serial.Serial()
    ser.port = port
    ser.baudrate = baud
    ser.timeout = 0.2
    ser.dtr = False  # set BEFORE open: no reset pulse on open
    ser.rts = False
    ser.open()
    return ser


def send(ser, line):
    ser.reset_input_buffer()
    ser.write((line + "\n").encode("utf-8"))
    ser.flush()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", required=True, help="e.g. COM8")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--timeout", type=float, default=5.0, help="seconds to wait for the reply")
    ap.add_argument("--boot-wait", type=float, default=30.0,
                    help="max seconds to wait for a reset-on-open boot to settle (default 30)")
    ap.add_argument("--quiet", type=float, default=2.0,
                    help="seconds of serial silence that count as 'boot finished' (default 2)")
    ap.add_argument("command", nargs="+", help="e.g. AVATAR elena")
    args = ap.parse_args()
    line = " ".join(args.command).strip()

    with open_port(args.port, args.baud) as ser:
        time.sleep(0.3)
        send(ser, line)
        sent_at = time.monotonic()
        deadline = sent_at + args.timeout
        booting = False
        resent = False
        last_rx = time.monotonic()
        got = False
        while True:
            now = time.monotonic()
            if got and now >= deadline:
                break
            if not got and now >= deadline:
                if booting and not resent:
                    # the open reset the Tab5: wait until its boot output goes quiet
                    boot_end = sent_at + args.boot_wait
                    while time.monotonic() < boot_end and time.monotonic() - last_rx < args.quiet:
                        if ser.readline():
                            last_rx = time.monotonic()
                    print(f"(Tab5 reset on open — boot settled, re-sending {line!r})")
                    send(ser, line)
                    resent = True
                    deadline = time.monotonic() + args.timeout
                    continue
                break
            raw = ser.readline()
            if not raw:
                continue
            last_rx = time.monotonic()
            s = raw.decode("utf-8", errors="replace").strip()
            if not got and s.startswith(BOOT_MARKS):
                booting = True
                deadline = max(deadline, time.monotonic() + args.quiet)  # keep listening through the boot
            if s.startswith(REPLIES):  # skip interleaved player telemetry
                print(s)
                got = True
                if ("ERR" in s or s.startswith(("AVATARS ", "REBOOT", "TOKEN_OK", "WIFI_OK"))
                        or "next boot" in s):
                    break
                if s.startswith(("AVATAR_OK", "FORMAT_OK")) and "norestart" not in line:
                    break  # the device reboots now
        if not got:
            hint = ("the Tab5 reset on open and did not answer after its boot"
                    if booting else "is a serial monitor still holding the port?")
            sys.exit(f"no reply to {line!r} ({hint})")


if __name__ == "__main__":
    main()
