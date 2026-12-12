# -*- coding: utf-8 -*-
"""生成多链路 R4（RTO 下界）表与附录用的完整多链路汇总。

R4 下界由 sim.rto_min_safe() 给出，与 run_sweep.py 里把 RTO 抬到下界的逻辑一致。
表里同时给出该下界对应的"触界消息对"，方便在附录里说明是哪一对消息决定的。
"""
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import params as P
import sim as S

ROOT = os.path.dirname(HERE)
RES = os.path.join(ROOT, "results")

SCHEMES = ["sym-1r", "hashchain-1r", "puf-2r", "ecc-2r-light", "ecc-2r", "pq-2r"]
LINKS = ["802154", "802154_3hop", "nbiot", "lora_sf7"]


def clean_median(link, scheme):
    """干净链路中位完成时间（m4_64 / mid / mac_retries 用链路默认）。"""
    path = os.path.join(RES, "sweep_agg.csv")
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if (r["scheme"] == scheme and r["link"] == link and r["loss"] == "clean"
                    and r["device"] == "m4_64" and r["mode"] == "mid"
                    and int(r["mac_retries"]) == P.LINKS[link]["mac_retries"]):
                return float(r["t_median_mean"]) * 1e3
    return float("nan")


def main():
    rows = []
    for link in LINKS:
        for sch in SCHEMES:
            bound, where = S.rto_min_safe(sch, link)
            rows.append(dict(
                link=link,
                scheme=sch,
                rto_bound_ms=bound * 1e3,
                pair=where,
                clean_ms=clean_median(link, sch),
            ))

    out = os.path.join(RES, "rto_bound_multilink.csv")
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        for r in rows:
            w.writerow(r)
    print("wrote", out)

    # 正文用的紧凑表：4 链路 × 3 代表方案
    print("\n=== R4 下界（ms）===")
    rep = ["sym-1r", "ecc-2r", "pq-2r"]
    hdr = "%-14s" % "链路" + "".join("%14s" % s for s in rep)
    print(hdr)
    print("-" * len(hdr))
    for link in LINKS:
        line = "%-14s" % P.LINKS[link]["label"][:13]
        for s in rep:
            v = [r for r in rows if r["link"] == link and r["scheme"] == s][0]
            line += "%14.1f" % v["rto_bound_ms"]
        print(line)

    print("\n=== 干净链路完成时间（ms）===")
    print(hdr)
    print("-" * len(hdr))
    for link in LINKS:
        line = "%-14s" % P.LINKS[link]["label"][:13]
        for s in rep:
            v = [r for r in rows if r["link"] == link and r["scheme"] == s][0]
            line += "%14.1f" % v["clean_ms"]
        print(line)

    print("\n=== 完整表（全部 6 方案）===")
    print("%-14s %-15s %12s %12s %6s" % ("链路", "方案", "R4下界ms", "干净ms", "触界对"))
    for r in rows:
        print("%-14s %-15s %12.1f %12.1f %6d" % (
            r["link"], r["scheme"], r["rto_bound_ms"], r["clean_ms"], r["pair"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
