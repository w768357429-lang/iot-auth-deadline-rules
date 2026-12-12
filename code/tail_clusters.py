# -*- coding: utf-8 -*-
"""R2（式 1 的尾部公式）的分簇验证。

正文声称「按重传次数分簇后，预测簇心与实测簇心每轮相差恒定 1.9 ms」。这个数字
原先只存在于分析脚本的内存里，没有落到结果文件，因此无法复核。本脚本把它重跑
一遍并写成 results/tail_clusters.csv，供数字溯源表引用。

只对「单轮」方案分簇：sym-1r 与 hashchain-1r。多轮方案的 n_attempts 是跨轮累计的，
不能直接当作「第一个轮的重传次数」。

总规模：2 方案 × 4 丢包档 × 2 链路层设置 × 5 seed × 250 次 = 20 000 次握手。
"""
import csv
import os
import random
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import params as P          # noqa: E402
import sim                  # noqa: E402

OUT = os.path.join(ROOT, "results", "tail_clusters.csv")

SCHEMES = ["sym-1r", "hashchain-1r"]
LOSSES = ["p05", "p10", "p20", "clean"]
MACS = [0, 3]
SEEDS = [20261211, 20261212, 20261213, 20261214, 20261215]
N_PER = 250
RTO = 1.0
LINK = "802154"
DEV = "m4_64"
MIN_N = 10          # 簇内样本少于这个数就不参与统计


def t_clean(scheme):
    msgs = P.SCHEMES[scheme]["messages"]
    t = sum(sim.msg_tx_time(m["bytes"], P.LINKS[LINK]) for m in msgs)
    cyc = sim._cycles(P.SCHEMES[scheme]["messages"][0]["ops_dev"])
    cyc += sim._cycles(P.SCHEMES[scheme]["messages"][1]["ops_dev"]) if len(msgs) > 1 else 0
    return t + cyc / P.DEVICES[DEV]["f_cpu"]


def t_retx(scheme):
    msgs = P.SCHEMES[scheme]["messages"]
    tot = 0.0
    for m in msgs:
        extra = m["bytes"] + sim.APP_HDR
        if extra <= 0:
            continue
        for f in list(sim._frames(m["bytes"], P.LINKS[LINK]))[1:]:
            _ = f
        tot += sim.msg_tx_time(m["bytes"], P.LINKS[LINK])
    return tot


def main():
    rows = []
    total = 0
    failed = 0
    for scheme in SCHEMES:
        tc = t_clean(scheme)
        tr = t_retx(scheme)
        for loss in LOSSES:
            for mac in MACS:
                bins = {}
                for seed in SEEDS:
                    rng = random.Random(seed)
                    for _ in range(N_PER):
                        r = sim.simulate_once(scheme, LINK, loss, DEV, rng,
                                              retrans=dict(rto=RTO), mac_retries=mac)
                        total += 1
                        if r["failed"]:
                            failed += 1
                            continue
                        bins.setdefault(r["n_attempts"], []).append(r["t_total"])
                for att, vals in sorted(bins.items()):
                    k = att - 1
                    mean = statistics.fmean(vals)
                    pred = tc + k * tr + RTO * (2 ** k - 1)
                    resid = (mean - pred) * 1e3
                    rows.append(dict(scheme=scheme, loss=loss, mac_retries=mac,
                                     k=k, n=len(vals),
                                     t_cluster_mean_ms="%.6f" % (mean * 1e3),
                                     t_pred_ms="%.6f" % (pred * 1e3),
                                     residual_ms="%.4f" % resid,
                                     resid_per_k_ms=("%.4f" % (resid / k)) if k else "",
                                     t_clean_ms="%.6f" % (tc * 1e3),
                                     t_retx_ms="%.6f" % (tr * 1e3),
                                     rto="%.2f" % RTO, link=LINK, device=DEV))
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    good = [r for r in rows if r["k"] <= 4 and r["n"] >= MIN_N]
    vals = [float(r["resid_per_k_ms"]) for r in good if r["k"] >= 1]
    meta_path = os.path.join(ROOT, "results", "tail_clusters_meta.csv")
    with open(meta_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["handshakes_run", "failed", "clusters_used",
                                          "resid_per_k_mean", "resid_per_k_min",
                                          "resid_per_k_max", "scheme", "loss_levels",
                                          "mac_levels", "seeds", "n_per_seed", "rto",
                                          "link", "device"])
        w.writeheader()
        w.writerow(dict(handshakes_run=total, failed=failed,
                        clusters_used=len(vals),
                        resid_per_k_mean="%.4f" % statistics.fmean(vals),
                        resid_per_k_min="%.4f" % min(vals),
                        resid_per_k_max="%.4f" % max(vals),
                        scheme="|".join(SCHEMES), loss_levels="|".join(LOSSES),
                        mac_levels="|".join(str(m) for m in MACS),
                        seeds="|".join(str(s) for s in SEEDS), n_per_seed=N_PER,
                        rto="%.2f" % RTO, link=LINK, device=DEV))

    print("wrote", OUT)
    print("wrote", meta_path)
    print("handshakes =", total, " clusters(n>=%d, k<=4) = %d" % (MIN_N, len(good)))
    print("resid/k：min %.3f  max %.3f  mean %.3f  (n=%d)"
          % (min(vals), max(vals), statistics.fmean(vals), len(vals)))
    big = max(good, key=lambda r: abs(float(r["resid_per_k_ms"])) if r["k"] else 0)
    print("最大 |resid/k| 出现在 %s loss=%s mac=%s k=%s n=%s -> %+.3f ms"
          % (big["scheme"], big["loss"], big["mac_retries"], big["k"], big["n"],
             float(big["resid_per_k_ms"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
