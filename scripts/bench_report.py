#!/usr/bin/env python3
"""Summarise / compare Tab5 benchmark runs (the BENCH lines from `pio run -e bench`).

Each clip produces one line (src/bench.cpp):
  BENCH run=1 avatar=elena state=idle clip=idle.rfav fmt=v3 passes=3 frames=717
        pres=717 drop=0 miss=0 ce=0 ft=p50/p95/max/mean sdw=... dec=... iv=...
        c=... c2m=... pres=... sdB=... rd=...
(times in us, sdB in bytes). Any monitor prefix before "BENCH" is ignored.

Usage:
  python scripts/bench_report.py rev3.log                     # per-clip summary over all runs
  python scripts/bench_report.py rev3.log --csv rev3.csv      # + every BENCH line as a CSV row
  python scripts/bench_report.py --compare rev3.log rev4.log  # A vs B per clip, delta %

Summary columns are the MEDIAN across runs of each per-run statistic; `ft95 spread`
is max - min of the per-run ft p95 (the run-to-run noise floor: a rev4 gain
smaller than this is not a gain).
"""
import argparse
import csv
import re
import statistics
import sys
from collections import defaultdict

METRICS = ["ft", "sdw", "dec", "iv", "c", "c2m", "pres", "sdB", "rd", "ftd", "rows", "rr"]
STATS = ["p50", "p95", "max", "mean"]
COUNTS = ["frames", "pres", "drop", "miss", "ce", "rep"]
LINE = re.compile(r"BENCH run=(\d+) avatar=(\S+) state=(\S+) clip=(\S+) fmt=(\S+) passes=(\d+) (.*)")


def parse(path):
    rows = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for raw in f:
            i = raw.find("BENCH run=")
            if i < 0 or " done " in raw:
                continue
            m = LINE.match(raw[i:].strip())
            if not m:
                continue
            row = {"log": path, "run": int(m[1]), "avatar": m[2], "state": m[3],
                   "clip": m[4], "fmt": m[5], "passes": int(m[6])}
            counts_seen = set()
            for tok in m[7].split():
                k, _, v = tok.partition("=")
                if "/" in v:  # metric p50/p95/max/mean
                    for s, x in zip(STATS, v.split("/")):
                        row[f"{k}_{s}"] = int(x)
                elif k in COUNTS and k not in counts_seen:  # first 'pres=' is the count
                    row[k] = int(v)
                    counts_seen.add(k)
            rows.append(row)
    if not rows:
        sys.exit(f"{path}: no BENCH lines found")
    return rows


def summarise(rows):
    by = defaultdict(list)
    for r in rows:
        by[(r["avatar"], r["state"])].append(r)
    out = {}
    for key, rs in by.items():
        med = lambda f: statistics.median(r.get(f, 0) for r in rs)
        p95s = [r.get("ft_p95", 0) for r in rs]
        out[key] = {
            "runs": len(rs), "fmt": rs[0]["fmt"], "clip": rs[0]["clip"],
            "ft50": med("ft_p50"), "ft95": med("ft_p95"), "ftmax": max(r.get("ft_max", 0) for r in rs),
            "ft95_spread": max(p95s) - min(p95s),
            # decoded-frame FT (rev4 REPEAT frames excluded); rev3 logs have no ftd = ft
            "ftd50": med("ftd_p50") if "ftd_p50" in rs[0] else med("ft_p50"),
            "ftd95": med("ftd_p95") if "ftd_p95" in rs[0] else med("ft_p95"),
            "rows": med("rows_mean") if "rows_mean" in rs[0] else 1280,
            "rr": med("rr_mean") if "rr_mean" in rs[0] else 0,
            "rep": sum(r.get("rep", 0) for r in rs),
            "dec50": med("dec_p50"), "iv50": med("iv_p50"), "c50": med("c_p50"),
            "c2m50": med("c2m_p50"), "pres50": med("pres_p50"),
            "sdB": med("sdB_mean"), "rd50": med("rd_p50"), "rd95": med("rd_p95"),
            "drop": sum(r.get("drop", 0) for r in rs), "miss": sum(r.get("miss", 0) for r in rs),
            "ce": sum(r.get("ce", 0) for r in rs),
        }
    return out


def ms(us):
    return f"{us / 1000:.1f}"


def print_summary(s, title):
    print(f"\n## {title}\n")
    print("| avatar | state | fmt | runs | ft p50 | ft p95 | ft95 spread | ft max | dec | iv | c | c2m | pres | SD KB/fr | rd p50/p95 | drop | miss | ce |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for (av, st), v in sorted(s.items()):
        print(f"| {av} | {st} | {v['fmt']} | {v['runs']} | {ms(v['ft50'])} | {ms(v['ft95'])} | {ms(v['ft95_spread'])} "
              f"| {ms(v['ftmax'])} | {ms(v['dec50'])} | {ms(v['iv50'])} | {ms(v['c50'])} | {ms(v['c2m50'])} "
              f"| {ms(v['pres50'])} | {v['sdB'] / 1024:.0f} | {ms(v['rd50'])}/{ms(v['rd95'])} "
              f"| {v['drop']} | {v['miss']} | {v['ce']} |")
    print("\n(times in ms; per-run statistic, median across runs)")


def pct(a, b):
    return "—" if not a else f"{(b - a) / a * 100:+.0f}%"


def print_compare(a, b, la, lb):
    print(f"\n## {la} → {lb}\n")
    print("| avatar | state | ft p50 | ft p95 | Δ p95 | noise (max spread) | decoded-frame ft p50/p95 | band rows | dec | iv | c | c2m | SD KB/fr | rd p50 | drop/miss |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for key in sorted(set(a) & set(b)):
        x, y = a[key], b[key]
        noise = max(x["ft95_spread"], y["ft95_spread"])
        flag = "" if abs(y["ft95"] - x["ft95"]) > noise else " (within noise)"
        print(f"| {key[0]} | {key[1]} | {ms(x['ft50'])}→{ms(y['ft50'])} | {ms(x['ft95'])}→{ms(y['ft95'])} "
              f"| {pct(x['ft95'], y['ft95'])}{flag} | {ms(noise)} "
              f"| {ms(x['ftd50'])}/{ms(x['ftd95'])}→{ms(y['ftd50'])}/{ms(y['ftd95'])} | {y['rows']:.0f} "
              f"| {pct(x['dec50'], y['dec50'])} "
              f"| {pct(x['iv50'], y['iv50'])} | {pct(x['c50'], y['c50'])} | {pct(x['c2m50'], y['c2m50'])} "
              f"| {x['sdB'] / 1024:.0f}→{y['sdB'] / 1024:.0f} | {pct(x['rd50'], y['rd50'])} "
              f"| {x['drop']}/{x['miss']}→{y['drop']}/{y['miss']} |")
    only = sorted(set(a) ^ set(b))
    if only:
        print(f"\n(not in both logs: {', '.join(f'{k[0]}/{k[1]}' for k in only)})")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("logs", nargs="*", help="monitor log(s) with BENCH lines")
    ap.add_argument("--csv", help="write every BENCH line as a CSV row")
    ap.add_argument("--compare", nargs=2, metavar=("A_LOG", "B_LOG"), help="baseline log, candidate log")
    args = ap.parse_args()
    if args.compare:
        a, b = (parse(p) for p in args.compare)
        print_compare(summarise(a), summarise(b), args.compare[0], args.compare[1])
        return
    if not args.logs:
        ap.error("give at least one log (or --compare A B)")
    rows = [r for p in args.logs for r in parse(p)]
    print_summary(summarise(rows), ", ".join(args.logs))
    if args.csv:
        fields = ["log", "run", "avatar", "state", "clip", "fmt", "passes"] + COUNTS + \
                 [f"{m}_{s}" for m in METRICS for s in STATS]
        with open(args.csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        print(f"\nwrote {len(rows)} rows -> {args.csv}")


if __name__ == "__main__":
    main()
