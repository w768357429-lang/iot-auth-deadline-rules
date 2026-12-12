# -*- coding: utf-8 -*-
"""正文方案定义表的数据：轮数、字节数、802.15.4 往返帧数、设备侧周期。

往返帧数与 Rule 4 口径一致：取往返中相邻两条 dev->fog / 下一条消息的
分片数之和最大的一对。分片数按 mtu=114、每条消息加 APP_HDR=3 字节计。

输出 results/scheme_table.csv
"""
import csv
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import params as P          # noqa: E402
import sim                  # noqa: E402

LINK = "802154"
APP_HDR = getattr(P, "APP_HDR", 3)


def fragments(nbytes):
    mtu = P.LINKS[LINK]["mtu"]
    return max(1, math.ceil((nbytes + APP_HDR) / mtu))


def main():
    out = []
    for key, sc in P.SCHEMES.items():
        msgs = sc["messages"]
        total_bytes = sum(m["bytes"] for m in msgs)
        total_frames = sum(fragments(m["bytes"]) for m in msgs)
        worst, pair = 0, None
        for k in range(len(msgs) - 1):
            if msgs[k]["dir"] != "dev->fog":
                continue
            f = fragments(msgs[k]["bytes"]) + fragments(msgs[k + 1]["bytes"])
            if f > worst:
                worst, pair = f, k
        cycles = sum(P.PRIMITIVES[op]["cycles"] * n
                     for m in msgs for op, n in m["ops_dev"])
        out.append(dict(
            scheme=key, rounds=sc["rounds"], messages=len(msgs),
            bytes_total=total_bytes, frames_total=total_frames,
            frames_roundtrip=worst,
            device_cycles=int(cycles),
            device_cycles_sci=("%.1e" % cycles),
        ))
    dst = os.path.join(ROOT, "results", "scheme_table.csv")
    with open(dst, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    print("wrote", dst)
    for r in out:
        print("%-14s rounds=%d msgs=%d bytes=%6d frames=%3d rt_frames=%3d cycles=%s"
              % (r["scheme"], r["rounds"], r["messages"], r["bytes_total"],
                 r["frames_total"], r["frames_roundtrip"], r["device_cycles_sci"]))


if __name__ == "__main__":
    main()
