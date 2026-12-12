# -*- coding: utf-8 -*-
"""
参数扫描：方案族 x 链路 x 丢包 x 设备 x 种子。

输出：
  results/sweep_summary.csv   每个 (配置, 种子) 一行
  results/sweep_agg.csv       按配置聚合（跨种子 mean/std）
用法：
  python run_sweep.py            # 主扫描
  python run_sweep.py --mode lo  # 敏感性：原语代价取下界
  python run_sweep.py --mode hi  # 敏感性：原语代价取上界
"""
import argparse
import csv
import os
import random
import sys
from multiprocessing import Pool

import params as P
import sim

TRIALS = 500
SEEDS = [20261211, 20261212, 20261213, 20261214, 20261215]
HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(os.path.dirname(HERE), "results")


def one_config(args):
    scheme, link, loss, device, mac_retries, seed, mode, rto_safe = args
    rng = random.Random(seed)
    rt = None
    rto_used = P.RETRANS["rto"]
    if rto_safe:
        # 分片握手的 RTO 必须覆盖整轮往返传输时间，否则自激重传（见 sim.rto_min_safe）
        need, _ = sim.rto_min_safe(scheme, link)
        if need > rto_used:
            rto_used = need
            rt = dict(rto=need)
    recs = [sim.simulate_once(scheme, link, loss, device, rng,
                              mode=mode, retrans=rt, mac_retries=mac_retries)
            for _ in range(TRIALS)]
    s = sim.summarize(recs)
    s.update(scheme=scheme, link=link, loss=loss, device=device,
             mac_retries=mac_retries, seed=seed, mode=mode, rto=rto_used)
    return s


def build_jobs(mode, rto_safe=True):
    jobs = []
    for scheme in P.SCHEMES:
        for link in P.LINKS:
            for loss in P.LOSS:
                for device in P.DEVICES:
                    for mr in P.MAC_RETRY_LEVELS:
                        for seed in SEEDS:
                            jobs.append((scheme, link, loss, device, mr, seed,
                                         mode, rto_safe))
    return jobs


def aggregate(rows):
    keys = ["scheme", "link", "loss", "device", "mac_retries", "mode"]
    metrics = ["fail_rate", "t_median", "t_p95", "t_p99", "t_mean",
               "crypto_share", "air_share", "wait_share",
               "energy_mj_mean", "attempts_mean", "mac_retx_mean", "rto"] + \
              ["miss_%g" % d for d in P.DEADLINES]
    buckets = {}
    for r in rows:
        k = tuple(r[x] for x in keys)
        buckets.setdefault(k, []).append(r)

    out = []
    for k, rs in buckets.items():
        row = dict(zip(keys, k))
        row["n_seeds"] = len(rs)
        for m in metrics:
            vals = [r[m] for r in rs if r[m] == r[m]]  # 去掉 NaN
            if not vals:
                row[m + "_mean"] = float("nan")
                row[m + "_std"] = float("nan")
                continue
            mu = sum(vals) / len(vals)
            var = sum((v - mu) ** 2 for v in vals) / max(1, len(vals) - 1)
            row[m + "_mean"] = mu
            row[m + "_std"] = var ** 0.5
        out.append(row)
    return out


def write_csv(path, rows):
    if not rows:
        return
    cols = list(rows[0].keys())
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow(r)
    print("wrote", path, "rows=%d" % len(rows))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="mid", choices=["mid", "lo", "hi"])
    ap.add_argument("--procs", type=int, default=12)
    ap.add_argument("--no-rto-safe", action="store_true",
                    help="不按整轮往返传输时间抬 RTO（用于复现自激重传）")
    a = ap.parse_args()

    os.makedirs(RESULTS, exist_ok=True)
    rto_safe = not a.no_rto_safe
    jobs = build_jobs(a.mode, rto_safe)
    print("jobs=%d trials=%d mode=%s rto_safe=%s" %
          (len(jobs), TRIALS, a.mode, rto_safe))

    with Pool(a.procs) as pool:
        rows = pool.map(one_config, jobs, chunksize=4)

    suffix = "" if a.mode == "mid" else "_" + a.mode
    write_csv(os.path.join(RESULTS, "sweep_summary%s.csv" % suffix), rows)
    write_csv(os.path.join(RESULTS, "sweep_agg%s.csv" % suffix), aggregate(rows))


if __name__ == "__main__":
    main()
