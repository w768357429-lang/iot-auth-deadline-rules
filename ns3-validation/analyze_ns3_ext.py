#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""聚合扩展版 ns-3 对照实验输出（ext_*.csv，可多个种子文件一起池化）。

输入列：scheme, loss, hops, mac_retries, trial, ok, duration_s, app_tx, mac_tx, mac_tx_all
输出列与自建仿真器的 sweep_agg.csv 对齐，便于逐项比对。
失败（ok=0）的握手在违约率里按违约计。

用法：
    python3 analyze_ns3_ext.py out.csv ext_h1burst_rto1.0_s*.csv
"""
import csv
import math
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
                key = (r["scheme"], r["loss"], int(r["hops"]), int(r["mac_retries"]))
                buckets[key].append(r)

    out = []
    for key in sorted(buckets):
        scheme, loss, hops, mr = key
        rs = buckets[key]
        n = len(rs)
        durs = [float(r["duration_s"]) for r in rs if int(r["ok"]) == 1]
        fail = sum(1 for r in rs if int(r["ok"]) == 0)
        row = {
            "scheme": scheme,
            "loss": loss,
            "hops": hops,
            "mac_retries": mr,
            "n": n,
            "fail_rate": fail / n,
            "t_median": quantile(durs, 0.50),
            "t_p95": quantile(durs, 0.95),
            "t_p99": quantile(durs, 0.99),
            "t_mean": sum(durs) / len(durs) if durs else float("nan"),
            "app_tx_mean": sum(int(r["app_tx"]) for r in rs) / n,
            "mac_tx_mean": sum(int(r["mac_tx"]) for r in rs) / n,
            "mac_tx_all_mean": sum(int(r["mac_tx_all"]) for r in rs) / n,
        }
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
