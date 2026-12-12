# -*- coding: utf-8 -*-
"""Rule 4 的余量分析：ns-3 翻转点 vs 解析往返界（回应红队评审 R2#2 / AC#1）。

输入：
  ns3-validation/results/ns3_rto_scan_all.csv   25 个 RTO 点 × 5 seed × 6 方案 × 2 mac
  code/sim.py                                    解析往返界 tx(m_i)+tx(m_{i+1})
输出：
  results/rto_margin.csv

记号：
  raw    = tx(m_i) + tx(m_{i+1})（解析往返界，不含安全系数）
  RTO*   = ns-3 中最小的「无自激」RTO（excited_frac == 0）
  last   = 最大的「仍有自激」RTO（excited_frac > 0）
  ratio  = RTO* / raw，绝对余量 = RTO* - raw
"""
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import params as P          # noqa: E402
import sim                  # noqa: E402

LINK = "802154"
SCAN = os.path.join(ROOT, "ns3-validation", "results", "ns3_rto_scan_all.csv")
SAFETY = 1.05
MARGIN_MS = 5.0


def raw_bound(scheme):
    msgs = P.SCHEMES[scheme]["messages"]
    worst = 0.0
    for k in range(len(msgs) - 1):
        if msgs[k]["dir"] != "dev->fog":
            continue
        need = (sim.msg_tx_time(msgs[k]["bytes"], P.LINKS[LINK])
                + sim.msg_tx_time(msgs[k + 1]["bytes"], P.LINKS[LINK]))
        worst = max(worst, need)
    return worst


def main():
    rows = list(csv.DictReader(open(SCAN, newline="", encoding="utf-8")))
    by = {}
    for r in rows:
        by.setdefault((r["scheme"], r["mac_retries"]), []).append(r)

    out = []
    for (scheme, mac), rs in sorted(by.items()):
        rs.sort(key=lambda x: float(x["rto"]))
        clean = [r for r in rs if float(r["excited_frac"]) == 0.0]
        exc = [r for r in rs if float(r["excited_frac"]) > 0.0]
        if not clean:
            continue
        star = float(clean[0]["rto"])
        last = max((float(r["rto"]) for r in exc), default=float("nan"))
        raw = raw_bound(scheme)
        rule = SAFETY * raw + MARGIN_MS / 1000.0
        out.append(dict(
            scheme=scheme, mac_retries=mac, link=LINK,
            raw_bound_ms=("%.3f" % (raw * 1e3)),
            rto_star_ms=("%.1f" % (star * 1e3)),
            last_excited_ms=("%.1f" % (last * 1e3)),
            ratio_star=("%.3f" % (star / raw)),
            margin_ms=("%.2f" % ((star - raw) * 1e3)),
            rule_ms=("%.1f" % (rule * 1e3)),
            rule_covers=("yes" if rule >= star else "NO"),
            mac_tx_all_at_star=clean[0]["mac_tx_all_mean"],
        ))

    dst = os.path.join(ROOT, "results", "rto_margin.csv")
    with open(dst, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    print("wrote", dst, "rows=%d" % len(out))
    print("\n%-14s %-4s %10s %10s %10s %8s %9s %10s %6s" %
          ("scheme", "mac", "raw_ms", "last_exc", "RTO*", "ratio", "margin", "rule_ms", "ok"))
    for r in out:
        print("%-14s %-4s %10s %10s %10s %8s %9s %10s %6s" %
              (r["scheme"], r["mac_retries"], r["raw_bound_ms"],
               r["last_excited_ms"], r["rto_star_ms"], r["ratio_star"],
               r["margin_ms"], r["rule_ms"], r["rule_covers"]))
    bad = [r for r in out if r["rule_covers"] == "NO"]
    print("\nrule = %.2f x raw + %.0f ms ; violations = %d" %
          (SAFETY, MARGIN_MS, len(bad)))
    for r in bad:
        print("  VIOLATION", r["scheme"], r["mac_retries"], r["rule_ms"], "<", r["rto_star_ms"])


if __name__ == "__main__":
    main()
