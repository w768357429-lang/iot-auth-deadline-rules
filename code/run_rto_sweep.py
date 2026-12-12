# -*- coding: utf-8 -*-
"""
RTO 扫描：把重传粒度作为一个维度。

两个动机：
  1. RTO 固定为 0.2 s 时，miss@20ms 与 miss@100ms 完全相同（时限轴退化），
     因为一次握手只有两种结局——不丢包（约 9 ms，两档都过）或至少重传一次
     （>= 208 ms，两档都挂）。扫描 RTO 可以检验"时限可满足性由重传粒度与
     时限之比决定、与密码学无关"这条规则。
  2. RTO 还有一个下界：必须覆盖整轮往返传输时间（sim.rto_min_safe）。
     低于下界的行会被标记 rto_ok=False——自建模型不模拟自激重传，这些行会
     低估完成时间，ns-3 的对照见 ns3-validation/NS3-FINDINGS.md 第 3 节。

输出：
  results/rto_summary.csv   每个 (方案, 丢包, mac_retries, RTO, 种子) 一行
  results/rto_agg.csv       按 (方案, 丢包, mac_retries, RTO) 聚合
"""
import argparse
import csv
import os
import random
from multiprocessing import Pool

import params as P
import sim

TRIALS = 500
SEEDS = [20261211, 20261212, 20261213, 20261214, 20261215]
HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(os.path.dirname(HERE), "results")

RTOS = [0.005, 0.010, 0.015, 0.020, 0.050, 0.200, 1.000]
LINK = "802154"
DEVICE = "m4_64"
LOSSES = ["clean", "p01", "p05", "p10", "p20"]

KEYS = ["scheme", "link", "loss", "device", "mac_retries", "mode", "rto"]
METRICS = ["fail_rate", "t_median", "t_p95", "t_p99", "t_mean",
           "crypto_share", "air_share", "wait_share",
           "energy_mj_mean", "attempts_mean", "mac_retx_mean"] + \
          ["miss_%g" % d for d in P.DEADLINES]


def one_config(args):
    scheme, loss, mr, rto, seed = args
    rng = random.Random(seed)
    recs = [sim.simulate_once(scheme, LINK, loss, DEVICE, rng, mode="mid",
                              retrans={"rto": rto}, mac_retries=mr)
            for _ in range(TRIALS)]
    s = sim.summarize(recs)
    need, _ = sim.rto_min_safe(scheme, LINK)
    s.update(scheme=scheme, link=LINK, loss=loss, device=DEVICE, seed=seed,
             mac_retries=mr, mode="mid", rto=rto, rto_min_safe=need,
             rto_ok=int(rto >= need))
    return s


def build_jobs():
    jobs = []
    for scheme in P.SCHEMES:
        for loss in LOSSES:
            for mr in P.MAC_RETRY_LEVELS:
                for rto in RTOS:
                    for seed in SEEDS:
                        jobs.append((scheme, loss, mr, rto, seed))
    return jobs


def aggregate(rows):
    buckets = {}
    for r in rows:
        k = tuple(r[x] for x in KEYS)
        buckets.setdefault(k, []).append(r)

    out = []
    for k, rs in buckets.items():
        row = dict(zip(KEYS, k))
        row["n_seeds"] = len(rs)
        row["rto_min_safe"] = rs[0]["rto_min_safe"]
        row["rto_ok"] = rs[0]["rto_ok"]
        for m in METRICS:
            vals = [r[m] for r in rs if r[m] == r[m]]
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
    ap.add_argument("--procs", type=int, default=12)
    a = ap.parse_args()

    os.makedirs(RESULTS, exist_ok=True)
    jobs = build_jobs()
    print("jobs=%d trials=%d" % (len(jobs), TRIALS))

    with Pool(a.procs) as pool:
        rows = pool.map(one_config, jobs, chunksize=4)

    write_csv(os.path.join(RESULTS, "rto_summary.csv"), rows)
    write_csv(os.path.join(RESULTS, "rto_agg.csv"), aggregate(rows))


if __name__ == "__main__":
    main()
