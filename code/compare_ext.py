# -*- coding: utf-8 -*-
"""模型（sweep_agg.csv）与 ns-3 扩展实验（ext_agg_*.csv）逐项对比。

只对比 802.15.4 链路（模型 link=802154 / 802154_3hop，ns-3 hops=1 / 3），
设备档取 m4_64、代价档取 mid，与 ns-3 对照程序的硬编码一致。

ns-3 侧跑了两档 RTO（0.2 / 1.0）；模型侧 run_sweep.py 会把 RTO 抬到 R4 下界，
所以这里按方案挑 RTO 最接近的那一档来比，并在输出里标出实际用的 RTO。
"""
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RES = os.path.join(ROOT, "results")
NS3 = os.path.join(ROOT, "ns3-validation", "results")

SCHEMES = ["sym-1r", "hashchain-1r", "puf-2r", "ecc-2r-light", "ecc-2r", "pq-2r"]
LOSSES = ["clean", "p01", "p05", "p10", "p20", "burst"]


def load_model(link):
    out = {}
    with open(os.path.join(RES, "sweep_agg.csv"), newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if (r["link"] == link and r["device"] == "m4_64" and r["mode"] == "mid"):
                out[(r["scheme"], r["loss"], int(r["mac_retries"]))] = r
    return out


def load_ns3(path, hops):
    out = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if int(r["hops"]) == hops:
                out[(r["scheme"], r["loss"], int(r["mac_retries"]))] = r
    return out


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return float("nan")


def pick_rto(model_row, cands):
    """从候选 RTO 里挑最接近模型实际用的那档。"""
    want = f(model_row["rto_mean"])
    return min(cands, key=lambda c: abs(c - want))


def report(link, hops, ns3_files, losses, title):
    model = load_model(link)
    ns3 = {}
    for rto, path in ns3_files.items():
        ns3[rto] = load_ns3(path, hops)

    print("\n" + "=" * 100)
    print(title)
    print("=" * 100)
    hdr = "%-15s %-6s %-4s %8s %10s %10s %8s %10s %10s %8s" % (
        "scheme", "loss", "mac", "ns3RTO", "model_med", "ns3_med", "err%",
        "model_m100", "ns3_m100", "d_m100")
    print(hdr)
    print("-" * 100)
    rows = []
    for sch in SCHEMES:
        for loss in losses:
            for mr in (0, 3):
                key = (sch, loss, mr)
                if key not in model:
                    continue
                m = model[key]
                rto = pick_rto(m, list(ns3.keys()))
                if key not in ns3[rto]:
                    continue
                n = ns3[rto][key]
                mm, nm = f(m["t_median_mean"]) * 1e3, f(n["t_median"]) * 1e3
                err = (mm - nm) / nm * 100 if nm else float("nan")
                m100, n100 = f(m["miss_0.1_mean"]), f(n["miss_0.1"])
                print("%-15s %-6s %-4d %8.3f %10.2f %10.2f %+8.2f %10.4f %10.4f %+8.4f" % (
                    sch, loss, mr, rto, mm, nm, err, m100, n100, m100 - n100))
                rows.append((sch, loss, mr, rto, mm, nm, err, m100, n100, m100 - n100))
    return rows


def main():
    print("模型 vs ns-3 扩展实验（802.15.4, Cortex-M4 @ 64 MHz, mid 档）")

    # 1 跳 burst
    files1 = {
        0.2: os.path.join(NS3, "ext_agg_h1burst_rto0.2.csv"),
        1.0: os.path.join(NS3, "ext_agg_h1burst_rto1.0.csv"),
    }
    r1 = report("802154", 1, files1, ["burst"], "1 跳 burst")

    # 3 跳
    files3 = {
        0.2: os.path.join(NS3, "ext_agg_h3_rto0.2.csv"),
        1.0: os.path.join(NS3, "ext_agg_h3_rto1.0.csv"),
    }
    r3 = report("802154_3hop", 3, files3, LOSSES, "3 跳（clean / iid / burst）")

    # 汇总
    for name, rows in (("1 跳 burst", r1), ("3 跳", r3)):
        errs = [abs(r[6]) for r in rows if r[6] == r[6]]
        dm = [abs(r[9]) for r in rows if r[9] == r[9]]
        if errs:
            print("\n[%s] 完成时间误差: 中位 %.2f%%, 最大 %.2f%%" % (
                name, sorted(errs)[len(errs) // 2], max(errs)))
            print("[%s] miss@100ms 绝对差: 中位 %.4f, 最大 %.4f" % (
                name, sorted(dm)[len(dm) // 2], max(dm)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
