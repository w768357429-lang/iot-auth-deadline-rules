# -*- coding: utf-8 -*-
"""敏感性汇总：把 mid/lo/hi 三档代价表下的关键指标并排打印，
用来判断结论是否只是代价表取值的产物。

三档只改密码原语的周期数（mid=文献实测中位，lo/hi=同一原语在不同实现之间的
实测离散度）。链路与 MAC 参数三档相同，因此"密码学预算是否超限"这类结论
应当在三档下保持一致，而"具体完成时间"会随档位移动。
"""
import csv
import os

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(HERE, "..", "results")

MODES = [("mid", "sweep_agg.csv"), ("lo", "sweep_agg_lo.csv"), ("hi", "sweep_agg_hi.csv")]
SCHEMES = ["sym-1r", "hashchain-1r", "puf-2r", "ecc-2r-light", "ecc-2r", "pq-2r"]
MR = 3  # 802.15.4 默认


def load(fn):
    with open(os.path.join(RES, fn), newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def pick(rows, scheme, link, loss, device="m4_64", mr=MR):
    for r in rows:
        if (r["scheme"] == scheme and r["link"] == link and r["loss"] == loss
                and r["device"] == device and int(r["mac_retries"]) == mr):
            return r
    return None


def num(r, k):
    try:
        return float(r[k])
    except (TypeError, ValueError):
        return float("nan")


def main():
    cache = {fn: load(fn) for _, fn in MODES}
    for link, losses in [("802154", ["clean", "p05", "p20"]), ("nbiot", ["clean", "p05"])]:
        print("\n=== link=%s  device=m4_64  mac_retries=%d ===" % (link, MR))
        print("%-14s %-5s | %-28s | %-28s | %-28s" % (
            "scheme", "loss", "mid: t_med/crypto%/m@100",
            "lo : t_med/crypto%/m@100", "hi : t_med/crypto%/m@100"))
        for scheme in SCHEMES:
            for loss in losses:
                cells = []
                for mode, fn in MODES:
                    r = pick(cache[fn], scheme, link, loss)
                    if r is None:
                        cells.append("%-28s" % "-")
                        continue
                    t = num(r, "t_median_mean") * 1e3
                    c = num(r, "crypto_share_mean") * 100
                    m = num(r, "miss_0.1_mean")
                    fl = num(r, "fail_rate_mean") * 100
                    txt = "%9.1f / %5.1f%% / %.3f" % (t, c, m)
                    if fl > 0.5:
                        txt += " f%2.0f" % fl
                    cells.append("%-28s" % txt)
                print("%-14s %-5s | %s | %s | %s" % (scheme, loss, cells[0], cells[1], cells[2]))


if __name__ == "__main__":
    main()
