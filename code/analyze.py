# -*- coding: utf-8 -*-
"""从聚合结果里读出关键切片，打印成表。

主切片默认用 mac_retries=3（802.15.4 默认），并同时打印 mac_retries=0 的对照，
因为"重传发生在哪一层"是本文结论的一部分。
"""
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
AGG = os.path.join(os.path.dirname(HERE), "results", "sweep_agg.csv")

SCHEMES = ["sym-1r", "hashchain-1r", "puf-2r", "ecc-2r-light", "ecc-2r", "pq-2r"]
LOSSES = ["clean", "p01", "p05", "p10", "p20", "burst"]


def load(path=AGG):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return float("nan")


def pick(rows, scheme, link, loss, device, mr):
    for r in rows:
        if (r["scheme"] == scheme and r["link"] == link and r["loss"] == loss
                and r["device"] == device and int(r["mac_retries"]) == mr):
            return r
    return None


def table(rows, link, device, losses, mr=3):
    print("\n=== link=%s  device=%s  mac_retries=%d ===" % (link, device, mr))
    print("%-14s %-7s %10s %10s %8s %8s %8s %7s %9s %9s %8s" % (
        "scheme", "loss", "t_med(ms)", "t_p99(ms)", "crypto%", "air%", "wait%",
        "fail%", "miss@20", "miss@100", "macRetx"))
    for scheme in SCHEMES:
        for loss in losses:
            r = pick(rows, scheme, link, loss, device, mr)
            if not r:
                continue
            print("%-14s %-7s %10.2f %10.2f %8.1f %8.1f %8.1f %7.2f %9.4f %9.4f %8.2f" % (
                scheme, loss,
                f(r["t_median_mean"]) * 1e3,
                f(r["t_p99_mean"]) * 1e3,
                f(r["crypto_share_mean"]) * 100,
                f(r["air_share_mean"]) * 100,
                f(r["wait_share_mean"]) * 100,
                f(r["fail_rate_mean"]) * 100,
                f(r["miss_0.02_mean"]),
                f(r["miss_0.1_mean"]),
                f(r["mac_retx_mean_mean"]),
            ))


def layer_effect(rows, link, device, losses):
    """MAC 重传开/关对尾部的影响。"""
    print("\n=== 重传层效应：link=%s device=%s ===" % (link, device))
    print("%-14s %-7s | %10s %10s | %10s %10s" % (
        "scheme", "loss", "p99 mac=0", "p99 mac=3", "m@100 mac=0", "m@100 mac=3"))
    for scheme in SCHEMES:
        for loss in losses:
            a = pick(rows, scheme, link, loss, device, 0)
            b = pick(rows, scheme, link, loss, device, 3)
            if not a or not b:
                continue
            print("%-14s %-7s | %10.1f %10.1f | %10.4f %10.4f" % (
                scheme, loss,
                f(a["t_p99_mean"]) * 1e3, f(b["t_p99_mean"]) * 1e3,
                f(a["miss_0.1_mean"]), f(b["miss_0.1_mean"]),
            ))


def rto_bound(rows, link, device):
    """每个方案在该链路上的 RTO 下界，以及是否被默认 RTO 触发。"""
    import sim
    print("\n=== RTO 下界（整轮往返传输时间 x %.2f）：link=%s ===" % (sim.RTO_SAFETY, link))
    print("%-14s %12s %12s %10s" % ("scheme", "下界(ms)", "默认RTO(ms)", "是否自激"))
    for scheme in SCHEMES:
        need, _ = sim.rto_min_safe(scheme, link)
        print("%-14s %12.1f %12.1f %10s" % (
            scheme, need * 1e3, 200.0, "是" if need > 0.2 else "否"))


if __name__ == "__main__":
    rows = load()
    table(rows, "802154", "m4_64", LOSSES, mr=3)
    table(rows, "802154", "m4_64", LOSSES, mr=0)
    layer_effect(rows, "802154", "m4_64", ["p05", "p10", "p20"])
    rto_bound(rows, "802154", "m4_64")
    table(rows, "lora_sf7", "m4_64", LOSSES, mr=3)
    table(rows, "nbiot", "m4_64", LOSSES, mr=3)
