# -*- coding: utf-8 -*-
"""RTO 扫描的关键读数。

两条结论：
  1. 时限可满足性由"重传粒度 / 时限"之比决定，与密码学无关（R3）。
  2. RTO 有下界：必须覆盖整轮往返传输时间，低于下界会自激重传（R4）。
     rto_ok=0 的行在自建模型里会低估完成时间，对照见 ns-3。
"""
import csv
import os

HERE = os.path.dirname(os.path.abspath(__file__))
AGG = os.path.join(os.path.dirname(HERE), "results", "rto_agg.csv")

SCHEMES = ["sym-1r", "hashchain-1r", "puf-2r", "ecc-2r-light", "ecc-2r", "pq-2r"]
LOSSES = ["clean", "p01", "p05", "p10", "p20"]
RTOS = [0.005, 0.010, 0.015, 0.020, 0.050, 0.200, 1.000]


def load(path=AGG):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return float("nan")


def pick(rows, scheme, loss, mr, rto):
    for r in rows:
        if (r["scheme"] == scheme and r["loss"] == loss
                and int(r["mac_retries"]) == mr
                and abs(f(r["rto"]) - rto) < 1e-9):
            return r
    return None


def table(rows, mr, loss, deadline):
    col = "miss_%g_mean" % deadline
    print("\n=== miss@%g s  (mac_retries=%d, loss=%s) ===" % (deadline, mr, loss))
    print("%-14s %s" % ("RTO(ms) ->", " ".join("%9.0f" % (r * 1e3) for r in RTOS)))
    for scheme in SCHEMES:
        cells = []
        for rto in RTOS:
            r = pick(rows, scheme, loss, mr, rto)
            if not r:
                cells.append("      n/a")
                continue
            flag = "" if int(r["rto_ok"]) else "*"
            cells.append("%8.4f%s" % (f(r[col]), flag))
        print("%-14s %s" % (scheme, " ".join(cells)))
    print("  * 表示 RTO 低于该方案的整轮往返传输时间下界（自激重传区，模型低估）")


def tail(rows, mr, loss):
    print("\n=== p99 完成时间 ms  (mac_retries=%d, loss=%s) ===" % (mr, loss))
    print("%-14s %s" % ("RTO(ms) ->", " ".join("%9.0f" % (r * 1e3) for r in RTOS)))
    for scheme in SCHEMES:
        cells = []
        for rto in RTOS:
            r = pick(rows, scheme, loss, mr, rto)
            cells.append("%9.1f" % (f(r["t_p99_mean"]) * 1e3) if r else "      n/a")
        print("%-14s %s" % (scheme, " ".join(cells)))


def bounds(rows):
    print("\n=== RTO 下界（整轮往返传输时间 x 1.05）===")
    print("%-14s %12s %12s" % ("scheme", "下界(ms)", "默认200ms"))
    seen = {}
    for r in rows:
        if r["scheme"] not in seen:
            seen[r["scheme"]] = f(r["rto_min_safe"])
    for s in SCHEMES:
        if s in seen:
            print("%-14s %12.1f %12s" % (s, seen[s] * 1e3,
                                          "自激" if seen[s] > 0.2 else "OK"))


if __name__ == "__main__":
    rows = load()
    bounds(rows)
    for mr in (0, 3):
        table(rows, mr, "p05", 0.020)
        table(rows, mr, "p05", 0.100)
    tail(rows, 0, "p05")
    tail(rows, 3, "p05")
