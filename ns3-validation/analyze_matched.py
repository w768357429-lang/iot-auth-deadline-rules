#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""matched-mean 对照的 ns-3 侧聚合：逐 seed 统计 + seed 级 95% t 区间 + 事件数。

输入：ext_mm_rto<RTO>_s<SEED>.csv
列：scheme, loss, hops, mac_retries, trial, ok, duration_s, app_tx, mac_tx, mac_tx_all
口径与 sim.py summarize 一致：ok=0（握手失败）也计为时限违约。

输出：
  ns3_matched_mean_summary.csv  逐 (scheme, loss, mac, seed)
  ns3_matched_mean_agg.csv      按 (scheme, loss, mac) 聚合，含 ci95_half 与事件数

用法：
    python3 analyze_matched.py <outdir> ext_mm_rto1.0_s*.csv
"""
import csv
import math
import os
import re
import sys
from collections import defaultdict

DEADLINE = 0.100
T95_DF4 = 2.7764451051977987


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


def ci(vals):
    n = len(vals)
    if n < 2:
        return float("nan"), float("nan")
    mu = sum(vals) / n
    sd = (sum((v - mu) ** 2 for v in vals) / (n - 1)) ** 0.5
    return mu, T95_DF4 * sd / math.sqrt(n)


def main():
    outdir = sys.argv[1]
    files = sys.argv[2:]
    per = {}          # (scheme, loss, mac, seed) -> dict
    for path in files:
        m = re.search(r"_s(\d+)\.csv$", os.path.basename(path))
        if not m:
            sys.exit("cannot parse seed from %s" % path)
        seed = int(m.group(1))
        buckets = defaultdict(list)
        with open(path, newline="") as f:
            for row in csv.DictReader(f):
                key = (row["scheme"], row["loss"], int(row["mac_retries"]), seed)
                buckets[key].append((int(row["ok"]), float(row["duration_s"])))
        for key, recs in buckets.items():
            n = len(recs)
            times = sorted(d for ok, d in recs if ok == 1)
            miss = sum(1 for ok, d in recs if ok == 0 or d > DEADLINE)
            per[key] = dict(
                scheme=key[0], loss=key[1], mac_retries=key[2], seed=key[3],
                n=n, miss_0p1=miss / n, miss_0p1_events=miss,
                fail_rate=sum(1 for ok, _ in recs if ok == 0) / n,
                t_median=quantile(times, 0.50),
                t_p99=quantile(times, 0.99),
            )

    rows = list(per.values())
    rows.sort(key=lambda r: (r["scheme"], r["loss"], r["mac_retries"], r["seed"]))
    with open(os.path.join(outdir, "ns3_matched_mean_summary.csv"), "w",
              newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    agg = defaultdict(list)
    for r in rows:
        agg[(r["scheme"], r["loss"], r["mac_retries"])].append(r)

    out = []
    for (scheme, loss, mac), rs in sorted(agg.items()):
        row = dict(scheme=scheme, loss=loss, mac_retries=mac, n_seeds=len(rs))
        for metric in ("miss_0p1", "t_median", "t_p99", "fail_rate"):
            mu, half = ci([r[metric] for r in rs])
            row[metric + "_mean"] = mu
            row[metric + "_ci95_half"] = half
        row["miss_0p1_events"] = sum(r["miss_0p1_events"] for r in rs)
        row["miss_0p1_total"] = sum(r["n"] for r in rs)
        out.append(row)

    with open(os.path.join(outdir, "ns3_matched_mean_agg.csv"), "w",
              newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)

    print("%-14s %-6s %-4s %10s %10s %12s %10s" %
          ("scheme", "loss", "mac", "miss_mean", "ci95_half", "events", "p99_ms"))
    for r in out:
        if r["scheme"] in ("sym-1r", "hashchain-1r", "puf-2r"):
            print("%-14s %-6s %-4s %10.4f %10.4f %6d/%-5d %10.1f" %
                  (r["scheme"], r["loss"], r["mac_retries"],
                   r["miss_0p1_mean"], r["miss_0p1_ci95_half"],
                   r["miss_0p1_events"], r["miss_0p1_total"],
                   r["t_p99_mean"] * 1e3))
    print("wrote ns3_matched_mean_{summary,agg}.csv rows=%d/%d" %
          (len(rows), len(out)))


if __name__ == "__main__":
    main()
