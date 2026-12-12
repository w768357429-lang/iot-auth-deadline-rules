#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""聚合 ns-3 对照实验输出（ake_*.csv，可多个种子文件一起池化）。

输入列：scheme, loss, mac_retries, trial, ok, duration_s, app_tx, mac_tx
输出列与自建仿真器的 sweep_agg.csv 对齐，便于逐项比对。
失败（ok=0）的握手在违约率里按违约计。

用法：
    python3 analyze_ns3.py out.csv ake_rto0.2_s*.csv
"""
import csv
import math
import os
import sys
from collections import defaultdict

DEADLINES = [0.003, 0.020, 0.100, 1.000]


def quantile(xs, q):
    if not xs:
        return float("nan")
    xs = sorted(xs)
    if len(xs) == 1:
        return xs[0]
    pos = q * (len(xs) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(xs) - 1)
    w = pos - lo
    return xs[lo] * (1 - w) + xs[hi] * w


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 1
    outpath = sys.argv[1]
    paths = sys.argv[2:]

    buckets = defaultdict(list)
    for path in paths:
        with open(path, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                key = (r["scheme"], r["loss"], int(r["mac_retries"]))
                buckets[key].append(r)

    out = []
    for key in sorted(buckets):
        scheme, loss, mr = key
        rs = buckets[key]
        n = len(rs)
        durs = [float(r["duration_s"]) for r in rs if int(r["ok"]) == 1]
        fail = sum(1 for r in rs if int(r["ok"]) == 0)
        row = {
            "scheme": scheme,
            "loss": loss,
            "mac_retries": mr,
            "n": n,
            "fail_rate": fail / n,
            "t_median": quantile(durs, 0.50),
            "t_p95": quantile(durs, 0.95),
            "t_p99": quantile(durs, 0.99),
            "t_mean": sum(durs) / len(durs) if durs else float("nan"),
            "app_tx_mean": sum(int(r["app_tx"]) for r in rs) / n,
            "mac_tx_mean": sum(int(r["mac_tx"]) for r in rs) / n,
        }
        # 违约率：失败计为违约
        for d in DEADLINES:
            miss = sum(1 for r in rs
                       if int(r["ok"]) == 0 or float(r["duration_s"]) > d)
            row["miss_%g" % d] = miss / n
        out.append(row)

    with open(outpath, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0].keys()))
        w.writeheader()
        for r in out:
            w.writerow(r)
    print("wrote %s  rows=%d  files=%d" % (outpath, len(out), len(paths)))

    print("\n%-14s %-6s %-4s %6s %8s %10s %10s %9s %9s %8s" % (
        "scheme", "loss", "mac", "n", "fail%", "t_med(ms)", "t_p99(ms)",
        "miss@20", "miss@100", "mac_tx"))
    for scheme in ["sym-1r", "hashchain-1r", "puf-2r", "ecc-2r-light",
                   "ecc-2r", "pq-2r"]:
        for loss in ["clean", "p01", "p05", "p10", "p20"]:
            for mr in [0, 3]:
                hit = [r for r in out if r["scheme"] == scheme
                       and r["loss"] == loss and r["mac_retries"] == mr]
                if not hit:
                    continue
                r = hit[0]
                print("%-14s %-6s %-4d %6d %8.2f %10.2f %10.2f %9.4f %9.4f %8.2f" % (
                    scheme, loss, mr, r["n"], r["fail_rate"] * 100,
                    r["t_median"] * 1e3, r["t_p99"] * 1e3,
                    r["miss_0.02"], r["miss_0.1"], r["mac_tx_mean"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
