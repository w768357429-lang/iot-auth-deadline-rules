# -*- coding: utf-8 -*-
"""matched-mean 对照：隔离「丢包相关性」与「平均丢包率」。

背景（投稿前红队评审 R1#3 / R2#3）：原稿只比较 i.i.d. 0.20 与 Gilbert-Elliott
0.24，两个变量同时变化，十三倍差距无法归因于相关性。本脚本补齐四档：

    p20    i.i.d. 平均 0.20      （已有，重新跑一遍以保证同批口径）
    ge20   GE    平均 0.20      （新增，p_bad 0.58）
    iid24  i.i.d. 平均 0.24      （新增）
    burst  GE    平均 0.24      （已有，p_bad 0.70）

固定 link=802154、device=m4_64、mode=mid，覆盖 6 方案 × 2 链路层重传档 × 5 seed，
每 seed 500 次握手，与主扫描同口径。

输出：
  results/matched_mean_summary.csv   逐 seed
  results/matched_mean_agg.csv       按 (scheme, loss, mac_retries) 聚合，含
                                     seed 级 95% t 区间与观测事件数
"""
import csv
import math
import os
import random
import sys
from multiprocessing import Pool

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import params as P          # noqa: E402
import sim                  # noqa: E402

RESULTS = os.path.join(os.path.dirname(HERE), "results")
TRIALS = 500
SEEDS = [20261211, 20261212, 20261213, 20261214, 20261215]
LOSSES = ["p20", "ge20", "iid24", "burst"]
LINK = "802154"
DEVICE = "m4_64"
MODE = "mid"
MACS = [0, 3]
T95_DF4 = 2.7764451051977987     # t_{0.975, df=4}


def one_config(args):
    scheme, loss, mac, seed = args
    rng = random.Random(seed)
    rto_used = P.RETRANS["rto"]
    need, _ = sim.rto_min_safe(scheme, LINK)
    rt = None
    if need > rto_used:
        rto_used = need
        rt = dict(rto=need)
    recs = [sim.simulate_once(scheme, LINK, loss, DEVICE, rng, mode=MODE,
                              retrans=rt, mac_retries=mac)
            for _ in range(TRIALS)]
    s = sim.summarize(recs)
    s.update(scheme=scheme, link=LINK, loss=loss, device=DEVICE,
             mac_retries=mac, seed=seed, mode=MODE, rto=rto_used)
    # 事件数：违约次数（按 100 ms 时限），口径与 sim.summarize 的 miss 一致
    # —— 握手彻底失败也计为违约。
    s["miss_0.1_events"] = sum(1 for r in recs
                               if r["failed"] or r["t_total"] > 0.100)
    return s


def ci(vals):
    n = len(vals)
    if n < 2:
        return float("nan"), float("nan")
    mu = sum(vals) / n
    sd = (sum((v - mu) ** 2 for v in vals) / (n - 1)) ** 0.5
    half = T95_DF4 * sd / math.sqrt(n)
    return mu, half


def main():
    jobs = [(s, l, m, sd) for s in P.SCHEMES for l in LOSSES
            for m in MACS for sd in SEEDS]
    print("jobs=%d trials=%d" % (len(jobs), TRIALS))
    with Pool(12) as pool:
        rows = pool.map(one_config, jobs, chunksize=4)

    cols = list(rows[0].keys())
    with open(os.path.join(RESULTS, "matched_mean_summary.csv"), "w",
              newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    print("wrote matched_mean_summary.csv rows=%d" % len(rows))

    # ---- 聚合 ----
    buckets = {}
    for r in rows:
        buckets.setdefault((r["scheme"], r["loss"], r["mac_retries"]), []).append(r)

    out = []
    for (scheme, loss, mac), rs in sorted(buckets.items()):
        row = dict(scheme=scheme, loss=loss, mac_retries=mac,
                   link=LINK, device=DEVICE, mode=MODE, n_seeds=len(rs),
                   trials_per_seed=TRIALS)
        for m in ["t_median", "t_p99", "miss_0.1", "fail_rate", "attempts_mean"]:
            vals = [float(r[m]) for r in rs]
            mu, half = ci(vals)
            row[m + "_mean"] = mu
            row[m + "_ci95_half"] = half
            row[m + "_min"] = min(vals)
            row[m + "_max"] = max(vals)
        row["miss_0.1_events"] = sum(int(r["miss_0.1_events"]) for r in rs)
        row["miss_0.1_total"] = sum(int(r["n"]) for r in rs)
        out.append(row)

    with open(os.path.join(RESULTS, "matched_mean_agg.csv"), "w",
              newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    print("wrote matched_mean_agg.csv rows=%d" % len(out))

    # ---- 控制台摘要：sym-1r 与 pq-2r ----
    print("\n%-14s %-6s %-4s %10s %10s %12s %10s" %
          ("scheme", "loss", "mac", "miss_mean", "ci95_half", "events", "p99_ms"))
    for r in out:
        if r["scheme"] in ("sym-1r", "pq-2r"):
            print("%-14s %-6s %-4s %10.4f %10.4f %6d/%-5d %10.1f" %
                  (r["scheme"], r["loss"], r["mac_retries"],
                   r["miss_0.1_mean"], r["miss_0.1_ci95_half"],
                   r["miss_0.1_events"], r["miss_0.1_total"],
                   r["t_p99_mean"] * 1e3))
    return 0


if __name__ == "__main__":
    sys.exit(main())
