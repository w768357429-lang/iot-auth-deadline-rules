#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全方案 RTO 扫描汇总（ext 版，覆盖 6 方案 × 2 链路层重传档）。

输入  results/extscan_rto{R}_s{S}.csv
      列：scheme, loss, hops, mac_retries, trial, ok, duration_s, app_tx, mac_tx, mac_tx_all
      注意：这些逐次扫描的原始文件没有随仓库分发（体积大），
            这里保留脚本是为了说明 results/ns3_rto_scan_all.csv 是怎么来的。
输出  results/ns3_rto_scan_all.csv
      每 (scheme, mac_retries, rto) 一行；excited_frac = app_tx > 1 的比例
      （应用层重传次数超过 1 即判为定时器自激）。

翻转点 RTO*（每个 scheme/mac 的最小 excited_frac == 0 的 RTO）在本地侧
用 code/sim.py 的解析往返界做比值，脚本只负责把扫描结果落盘。
"""
import csv
import glob
import os
import re
import statistics
from collections import defaultdict

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")

rows = defaultdict(list)
for path in sorted(glob.glob(os.path.join(BASE, "extscan_rto*_s*.csv"))):
    m = re.search(r"rto([0-9.]+)_s(\d+)", os.path.basename(path))
    rto = float(m.group(1))
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["loss"] != "clean":
                continue
            rows[(r["scheme"], int(r["mac_retries"]), rto)].append(r)

# 每个 (scheme, mac) 的基准应用层发送次数 = 最大 RTO 下的 app_tx_mean
# （单轮方案 1，两轮方案 2）。app_tx 超过基准即判为定时器自激。
base_app = {}
for (scheme, mac, rto), rs in rows.items():
    cur = base_app.get((scheme, mac))
    if cur is None or rto > cur[0]:
        base_app[(scheme, mac)] = (rto, statistics.fmean(float(r["app_tx"]) for r in rs))

out = []
for (scheme, mac, rto), rs in sorted(rows.items(),
                                     key=lambda kv: (kv[0][0], kv[0][1], kv[0][2])):
    n = len(rs)
    t = sorted(float(r["duration_s"]) for r in rs)
    app = [float(r["app_tx"]) for r in rs]
    macall = [float(r["mac_tx_all"]) for r in rs]
    b = base_app[(scheme, mac)][1]
    exc = sum(1 for x in app if x > b + 0.5) / n
    fail = sum(1 for r in rs if r["ok"] != "1") / n
    out.append(dict(
        scheme=scheme, mac_retries=mac, rto=("%.3f" % rto), n=n,
        app_tx_base=("%.2f" % b),
        t_median=("%.6f" % statistics.median(t)),
        t_p95=("%.6f" % t[min(n - 1, int(0.95 * n))]),
        t_max=("%.6f" % t[-1]),
        fail_rate=("%.3f" % fail),
        mac_tx_all_mean=("%.1f" % statistics.fmean(macall)),
        mac_tx_all_min=("%.0f" % min(macall)),
        mac_tx_all_max=("%.0f" % max(macall)),
        app_tx_mean=("%.2f" % statistics.fmean(app)),
        excited_frac=("%.3f" % exc),
    ))

if not out:
    raise SystemExit("no extscan_rto*_s*.csv under results/ — nothing to aggregate")

dst = os.path.join(BASE, "ns3_rto_scan_all.csv")
tmp = dst + ".tmp"
with open(tmp, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
    w.writeheader()
    w.writerows(out)
os.replace(tmp, dst)
print("wrote", dst, len(out), "rows")

# 每个 (scheme, mac) 的翻转点：最小的 excited_frac == 0 的 RTO
print("\n%-14s %-4s %10s %12s %12s" %
      ("scheme", "mac", "RTO*", "last_exc", "mac_tx_all@RTO*"))
flip = {}
for r in out:
    key = (r["scheme"], r["mac_retries"])
    if float(r["excited_frac"]) == 0.0:
        cur = flip.get(key)
        if cur is None or float(r["rto"]) < float(cur["rto"]):
            flip[key] = r
for key in sorted(flip):
    r = flip[key]
    exc = [x for x in out
           if (x["scheme"], x["mac_retries"]) == key
           and float(x["excited_frac"]) > 0.0
           and float(x["rto"]) < float(r["rto"])]
    last = max((float(x["rto"]) for x in exc), default=float("nan"))
    print("%-14s %-4s %10s %12.3f %12s" %
          (key[0], key[1], r["rto"], last, r["mac_tx_all_mean"]))
