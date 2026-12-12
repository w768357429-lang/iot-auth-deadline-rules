# -*- coding: utf-8 -*-
"""Rule 4 在三条链路上的解析值（802.15.4 经 ns-3 包级验证，其余为解析预测）。

raw  = tx(m_i) + tx(m_{i+1})，取往返中最大的一对相邻消息
rule = 1.05 * raw + 5 ms      （5 ms 余量由 802.15.4 上 25 点 RTO 扫描标定）

输出 results/rto_bound_new.csv
"""
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import params as P          # noqa: E402
import sim                  # noqa: E402

SAFETY = 1.05
MARGIN = 0.005
LINKS = ["802154", "802154_3hop", "nbiot", "lora_sf7"]


def raw_bound(scheme, link):
    """往返界。msg_tx_time 已按链路的 hops 逐跳累加，无需再乘跳数。"""
    msgs = P.SCHEMES[scheme]["messages"]
    worst = 0.0
    for k in range(len(msgs) - 1):
        if msgs[k]["dir"] != "dev->fog":
            continue
        a = sim.msg_tx_time(msgs[k]["bytes"], P.LINKS[link])
        b = sim.msg_tx_time(msgs[k + 1]["bytes"], P.LINKS[link])
        if a + b > worst:
            worst = a + b
    return worst


def main():
    out = []
    for link in LINKS:
        for scheme in P.SCHEMES:
            raw = raw_bound(scheme, link)
            out.append(dict(
                link=link, scheme=scheme,
                raw_ms=("%.2f" % (raw * 1e3)),
                rule_ms=("%.1f" % ((SAFETY * raw + MARGIN) * 1e3)),
                validated=("ns-3.37" if link == "802154" else "analytic only"),
            ))
    dst = os.path.join(ROOT, "results", "rto_bound_new.csv")
    with open(dst, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    print("wrote", dst, "rows=%d" % len(out))
    for link in LINKS:
        print("\n==", link)
        for r in out:
            if r["link"] == link:
                print("  %-14s raw=%8s ms  rule=%8s ms  (%s)" %
                      (r["scheme"], r["raw_ms"], r["rule_ms"], r["validated"]))


if __name__ == "__main__":
    main()
