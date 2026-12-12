# -*- coding: utf-8 -*-
"""seed 级 95% t 区间与观测事件数（回应红队评审 R1#4 / R2#5）。

口径见 STATISTICAL_PROTOCOL.yaml：
  experimental_unit = seed（20261211-20261215，n=5，df=4）
  CI = mean ± t_{0.975,4} · sd / sqrt(n)
  事件数 = Σ round(miss × n_seed)，失败握手同样计为违约（与 sim.summarize 一致）

输入：results/sweep_summary.csv（逐 seed）
输出：results/sweep_ci.csv

用法：python code/ci_stats.py
"""
import csv
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(os.path.dirname(HERE), "results")
T95_DF4 = 2.7764451051977987
KEYS = ["scheme", "link", "loss", "device", "mac_retries", "mode"]
METRICS = ["miss_0.1", "t_median", "t_p99", "fail_rate"]


def ci(vals):
    n = len(vals)
    mu = sum(vals) / n
    if n < 2:
        return mu, float("nan")
    sd = (sum((v - mu) ** 2 for v in vals) / (n - 1)) ** 0.5
    return mu, T95_DF4 * sd / math.sqrt(n)


def main():
    src = os.path.join(RESULTS, "sweep_summary.csv")
    buckets = {}
    with open(src, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            k = tuple(r[x] for x in KEYS)
            buckets.setdefault(k, []).append(r)

    out = []
    for k, rs in sorted(buckets.items()):
        row = dict(zip(KEYS, k))
        row["n_seeds"] = len(rs)
        n_total = sum(int(r["n"]) for r in rs)
        row["n_total"] = n_total
        for m in METRICS:
            vals = [float(r[m]) for r in rs if r[m] not in ("", "nan")]
            if not vals:
                continue
            mu, half = ci(vals)
            row[m + "_mean"] = mu
            row[m + "_ci95_half"] = half
            row[m + "_min"] = min(vals)
            row[m + "_max"] = max(vals)
        miss = [float(r["miss_0.1"]) for r in rs]
        row["miss_0.1_events"] = sum(int(round(float(r["miss_0.1"]) * int(r["n"])))
                                     for r in rs)
        out.append(row)

    dst = os.path.join(RESULTS, "sweep_ci.csv")
    with open(dst, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    print("wrote", dst, "rows=%d" % len(out))

    # 控制台：正文引用最多的低概率点
    print("\n%-14s %-6s %-8s %-4s %9s %9s %10s %9s" %
          ("scheme", "link", "loss", "mac", "miss", "ci95", "events", "p99_ms"))
    for r in out:
        if (r["scheme"] == "sym-1r" and r["link"] == "802154"
                and r["device"] == "m4_64" and r["mode"] == "mid"
                and r["loss"] in ("clean", "p05", "p20", "burst")):
            print("%-14s %-6s %-8s %-4s %9.4f %9.4f %5d/%-4d %9.1f" %
                  (r["scheme"], r["link"], r["loss"], r["mac_retries"],
                   r["miss_0.1_mean"], r["miss_0.1_ci95_half"],
                   r["miss_0.1_events"], r["n_total"],
                   r["t_p99_mean"] * 1e3))


if __name__ == "__main__":
    main()
