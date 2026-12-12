# -*- coding: utf-8 -*-
"""生成论文图。

输出到 figures/，每张图单独成文件（ITL 要求图单独提交）。
  fig1_competition.pdf   干净链路完成时间的构成：密码学 / 空中
  fig2_layer.pdf         违约率随丢包率变化，链路层重传开/关
  fig3_rto.pdf           (a) RTO 阈值  (b) 分片握手 RTO 下界与自激放大
  fig4_validation.pdf    自建模型 vs ns-3 包级验证
"""
import csv
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RES = os.path.join(ROOT, "results")
FIG = os.path.join(ROOT, "figures")
NS3 = os.path.join(ROOT, "ns3-validation", "results")

SCHEMES = ["sym-1r", "hashchain-1r", "puf-2r", "ecc-2r-light", "ecc-2r", "pq-2r"]
# 图内标签与正文、表 1 保持一致（全名，不缩写）
LABEL = {
    "sym-1r": "sym-1r", "hashchain-1r": "hashchain-1r", "puf-2r": "puf-2r",
    "ecc-2r-light": "ecc-2r-light", "ecc-2r": "ecc-2r", "pq-2r": "pq-2r",
}
# 色盲友好
C_CRYPTO, C_AIR, C_WAIT = "#0072B2", "#E69F00", "#999999"
C_ON, C_OFF = "#0072B2", "#D55E00"
# 每个方案一条固定颜色，供 fig2 的 i.i.d. 线与突发点共用
SCHEME_COLOR = {
    "sym-1r": "#0072B2", "hashchain-1r": "#009E73",
    "puf-2r": "#CC79A7", "pq-2r": "#D55E00",
}

plt.rcParams.update({
    # Wiley 图件要求：无衬线标准字体（Arial/Helvetica），最终印刷尺寸下不小于 8 pt
    "font.family": "sans-serif",
    "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
    "font.size": 8, "axes.labelsize": 8, "axes.titlesize": 8,
    "xtick.labelsize": 8, "ytick.labelsize": 8, "legend.fontsize": 8,
    "figure.dpi": 300, "savefig.bbox": "tight", "savefig.pad_inches": 0.02,
    "axes.grid": True, "grid.alpha": 0.25, "grid.linewidth": 0.4,
    "axes.spines.top": False, "axes.spines.right": False,
    # Wiley 生产环节不接受 Type 3：trueType 子集（42），并把负号留给 ASCII 连字符
    "pdf.fonttype": 42, "axes.unicode_minus": False,
    # 数学记号（$\\to$、$|\\Delta|$）也要走同一字族，否则会退回 DejaVu Sans，
    # 同一张图里出现两种无衬线体，生产环节会退回重做
    "mathtext.fontset": "custom",
    "mathtext.rm": "Arial", "mathtext.it": "Arial:italic",
    "mathtext.bf": "Arial:bold", "mathtext.sf": "Arial",
})


def load(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def num(r, k):
    try:
        return float(r[k])
    except (TypeError, ValueError):
        return float("nan")


def pick(rows, **kw):
    for r in rows:
        if all(str(r[k]) == str(v) for k, v in kw.items()):
            return r
    return None


# ---------------------------------------------------------------------------
def fig1(agg):
    # 按最终排版尺寸（\linewidth = 418 pt ≈ 5.8 in）1:1 绘制，字号 8 pt 不再被放大
    fig, ax = plt.subplots(figsize=(3.4, 2.95))
    crypto, air, wait, labels = [], [], [], []
    for s in SCHEMES:
        r = pick(agg, scheme=s, link="802154", loss="clean",
                 device="m4_64", mac_retries="3")
        t = num(r, "t_median_mean")
        crypto.append(num(r, "crypto_share_mean") * t * 1e3)
        air.append(num(r, "air_share_mean") * t * 1e3)
        wait.append(num(r, "wait_share_mean") * t * 1e3)
        # 图 1 六个刻度相邻，长名在 60° 下仍会相交，故只在本图用短名，
        # 表 1 与图注保留全名。
        labels.append({"sym-1r": "sym-1r", "hashchain-1r": "hash-1r",
                       "puf-2r": "puf-2r", "ecc-2r-light": "ecc-light",
                       "ecc-2r": "ecc-2r", "pq-2r": "pq-2r"}[s])

    x = range(len(SCHEMES))
    # 干净链路上等待时间恒为 0，只画密码学与空中时间两部分
    ax.bar(x, crypto, color=C_CRYPTO, label="device crypto", width=0.68)
    ax.bar(x, air, bottom=crypto, color=C_AIR, label="channel (air)", width=0.68)
    ax.set_yscale("log")
    ax.set_ylim(1, 4000)
    ax.set_xlim(-0.7, len(SCHEMES) - 0.3)
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels, rotation=90, ha="center", fontsize=8)
    ax.set_ylabel("clean-link handshake time (ms)")
    for d, lab in [(20, "20 ms"), (100, "100 ms")]:
        ax.axhline(d, color="k", lw=0.6, ls="--", alpha=0.55)
        ax.text(-0.62, d * 1.1, lab, fontsize=8, ha="left", va="bottom")
    ax.legend(loc="upper left", frameon=False)
    fig.savefig(os.path.join(FIG, "fig1_competition.pdf")); fig.savefig(os.path.join(FIG, "fig1_competition.png"), dpi=200)
    plt.close(fig)


# ---------------------------------------------------------------------------
def fig2(agg, mm):
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.65), sharey=True)
    losses = ["p01", "p05", "p10", "p20"]
    # 横轴是真实平均丢包率，纯数值线性刻度：0--21.5%，每 5 个百分点一格，
    # 曲线的横向位置与间隔完全由数值大小决定（10%->20% 的间隔是 5%->10% 的两倍）。
    # 相关信道的均值同为 0.20，因此它的点画在 0.20 这个横坐标上，不做任何横向偏移。
    xs = [0.01, 0.05, 0.10, 0.20]
    show = ["sym-1r", "hashchain-1r", "puf-2r", "pq-2r"]
    marks = {"sym-1r": "o", "hashchain-1r": "s", "puf-2r": "^", "pq-2r": "D"}
    # sym-1r 与 hashchain-1r 的违约率完全相同，标记一大一小才能同时看见
    msize = {"sym-1r": 4.8, "hashchain-1r": 2.6, "puf-2r": 3.8, "pq-2r": 3.8}

    for ax, mr, title in zip(axes, ["3", "0"],
                             ["link-layer retry ON (802.15.4 default)",
                              "link-layer retry OFF (application RTO only)"]):
        for s in show:
            col = SCHEME_COLOR[s]
            ys = [num(pick(agg, scheme=s, link="802154", loss=l,
                           device="m4_64", mac_retries=mr), "miss_0.1_mean")
                  for l in losses]
            ax.plot(xs, ys, marker=marks[s], ms=msize[s], lw=1.1, color=col,
                    label=LABEL[s])
            # 同均值相关信道：空心大标记套在 i.i.d. 实心标记外侧，横坐标相同。
            yb = num(pick(mm, scheme=s, loss="ge20", mac_retries=mr),
                     "miss_0.1_mean")
            ax.plot([xs[-1], xs[-1]], [ys[-1], yb], lw=0.9, ls=":",
                    color=col, alpha=0.85, zorder=2)
            # 空心圆与该方案在 i.i.d. 下的实心标记形状不同，重合也仍可分辨
            ax.plot([xs[-1]], [yb], marker="o", ms=6.4, lw=0,
                    mfc="none", mec=col, mew=1.1, zorder=4)
        ax.set_xlim(0.0, 0.215)
        ax.set_xticks([0.0, 0.05, 0.10, 0.15, 0.20])
        ax.set_xticklabels(["0", "5%", "10%", "15%", "20%"])
        ax.minorticks_off()
        ax.set_xlabel("mean frame loss rate")
        ax.set_title(title, fontsize=8)
        ax.set_ylim(-0.04, 1.06)
    # 左面板线性纵轴下 0.004→0.023 的跳变几乎不可见，直接标出数值。
    # 数值取自 results/matched_mean_agg.csv 的解析模型列，与所画曲线同源。
    axes[0].annotate("sym-1r: 0.004 $\\rightarrow$ 0.023\n"
                     "puf-2r: 0.008 $\\rightarrow$ 0.046",
                     xy=(0.192, 0.125), fontsize=8, ha="right", va="bottom")
    axes[0].set_ylabel("miss probability (100 ms deadline)")
    handles, labels = axes[0].get_legend_handles_labels()
    from matplotlib.lines import Line2D
    proxy = Line2D([], [], marker="o", ms=6.4, mfc="none", mec="0.45",
                   mew=1.1, ls="none", label="correlated, same mean")
    axes[0].legend(handles=handles + [proxy], loc="center right",
                   frameon=False)
    fig.savefig(os.path.join(FIG, "fig2_layer.pdf")); fig.savefig(os.path.join(FIG, "fig2_layer.png"), dpi=200)
    plt.close(fig)


# ---------------------------------------------------------------------------
def fig3(agg, rto_agg):
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.5))

    # (a) RTO 阈值
    ax = axes[0]
    rtos = [0.005, 0.010, 0.015, 0.020, 0.050, 0.200, 1.000]
    for s in ["sym-1r", "hashchain-1r", "puf-2r"]:
        ys = []
        for rto in rtos:
            # rto_agg 里 rto 列的写法不统一（"0.01" / "1.0"），按数值比较取行
            r = next((x for x in rto_agg
                      if x["scheme"] == s and x["loss"] == "p05"
                      and x["mac_retries"] == "0"
                      and abs(float(x["rto"]) - rto) < 1e-9), None)
            ys.append(num(r, "miss_0.1_mean") if r else float("nan"))
        ax.plot([r * 1e3 for r in rtos], ys, marker="o", ms=3.5, lw=1.1,
                color=SCHEME_COLOR[s], label=LABEL[s])
    # 面板 (a) 跨 5--1000 ms（两个半数量级），只能对数，取十进刻度 10/100/1000。
    ax.set_xscale("log")
    ax.set_xlim(4.5, 1300)
    ax.set_xticks([10, 100, 1000])
    ax.set_xticklabels(["10", "100", "1000"])
    ax.minorticks_off()
    # Rule 2 对 sym-1r、k=1、D=100 ms 给出的阈值：RTO <= 83 ms
    ax.axvline(83.0, color="k", lw=0.7, ls="--")
    ax.text(95.0, 0.226, "Rule 2: 83 ms", fontsize=8, ha="left", va="top")
    ax.set_xlabel("application RTO (ms)")
    ax.set_ylabel("miss probability (100 ms deadline)")
    # 纵轴用十进刻度（0.025 步长在正文里读起来不直观）
    ax.set_ylim(0, 0.235)
    ax.set_yticks([0.0, 0.05, 0.10, 0.15, 0.20])
    ax.set_yticklabels(["0", "0.05", "0.10", "0.15", "0.20"])
    ax.set_title("(a) RTO sets the tail, 5% loss, link-layer retry off",
                 fontsize=8)
    ax.legend(loc="upper left", frameon=False)

    # (b) 分片握手 RTO 下界：ns-3 实测的 RTO 扫描（15 点 × 5 seed × 200 trial）
    ax = axes[1]
    scan = list(csv.DictReader(open(os.path.join(RES, "ns3_rto_scan_pq.csv"),
                                  encoding="utf-8")))
    ns3_rto = [float(r["rto"]) for r in scan]
    ns3_tx = [float(r["mac_tx_mean"]) for r in scan]
    ax.plot([r * 1e3 for r in ns3_rto], ns3_tx, marker="o", ms=3.5, lw=1.1,
            color=C_OFF)
    # Rule 4 对 pq-2r 的取值：1.05 x 554.74 + 5 = 587.5 ms
    ax.axvline(587.5, color="k", lw=0.7, ls="--")
    ax.text(600, 150, "Rule 4:\n587.5 ms", fontsize=8, va="top")
    # 面板 (b) 用线性横轴：跨度只有 200--1000 ms（5 倍），线性刻度能让
    # 平台段与 560--580 ms 的陡降按真实比例呈现，对数轴在这里不必要。
    ax.set_xlim(185, 1025)
    ax.set_xticks([200, 400, 600, 800, 1000])
    ax.set_xticklabels(["200", "400", "600", "800", "1000"])
    ax.minorticks_off()
    ax.set_xlabel("application RTO (ms)")
    ax.set_ylabel("frames per handshake")
    ax.set_title("(b) pq-2r self-amplifies below the RTO bound", fontsize=8)
    ax.set_ylim(90, 245)

    fig.savefig(os.path.join(FIG, "fig3_rto.pdf")); fig.savefig(os.path.join(FIG, "fig3_rto.png"), dpi=200)
    plt.close(fig)


# ---------------------------------------------------------------------------
def fig4(agg, ns3_agg, burst_agg):
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 2.5))

    # (a) 干净链路完成时间：模型 vs ns-3
    ax = axes[0]
    mx, ny = [], []
    for s in SCHEMES:
        r = pick(agg, scheme=s, link="802154", loss="clean",
                 device="m4_64", mac_retries="3")
        n = pick(ns3_agg, scheme=s, loss="clean", mac_retries="3")
        if r and n:
            mx.append(num(r, "t_median_mean") * 1e3)
            ny.append(num(n, "t_median") * 1e3)
    lim = [5, 2500]
    ax.plot(lim, lim, color="k", lw=0.6, ls="--", alpha=0.6)
    ax.scatter(mx, ny, s=22, color=C_ON, zorder=3)
    # 手工错开标注：sym-1r 正上方、hashchain-1r 右侧，避免压住坐标轴
    offs = {"sym-1r": (6, 8), "hashchain-1r": (12, 2), "puf-2r": (7, 4),
            "ecc-2r-light": (0, -15), "ecc-2r": (8, 4), "pq-2r": (8, -3)}
    align = {"sym-1r": "center", "hashchain-1r": "left", "puf-2r": "left",
             "ecc-2r-light": "center", "ecc-2r": "left", "pq-2r": "left"}
    for s, x, y in zip(SCHEMES, mx, ny):
        ax.annotate(LABEL[s], (x, y), fontsize=8,
                    textcoords="offset points", xytext=offs[s], ha=align[s])
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlim(lim)
    ax.set_ylim(lim)
    ax.set_xticks([10, 100, 1000])
    ax.set_xticklabels(["10", "100", "1000"])
    ax.set_yticks([10, 100, 1000])
    ax.set_yticklabels(["10", "100", "1000"])
    ax.minorticks_off()
    ax.set_xlabel("analytic model (ms)")
    ax.set_ylabel("ns-3 packet-level (ms)")
    ax.set_title("(a) clean link: max error 0.22%", fontsize=8)

    # (b) 违约率：模型 vs ns-3
    ax = axes[1]
    mx, ny = [], []
    for s in ["sym-1r", "hashchain-1r", "puf-2r"]:
        for l in ["p01", "p05", "p10", "p20"]:
            for mr in ["0", "3"]:
                r = pick(agg, scheme=s, link="802154", loss=l,
                         device="m4_64", mac_retries=mr)
                n = pick(ns3_agg, scheme=s, loss=l, mac_retries=mr)
                if r and n:
                    mx.append(num(r, "miss_0.1_mean"))
                    ny.append(num(n, "miss_0.1"))
    ax.plot([0, 1], [0, 1], color="k", lw=0.6, ls="--", alpha=0.6)
    ax.scatter(mx, ny, s=16, color=C_ON, zorder=3,
               label="i.i.d. loss ($|\\Delta| \\leq 0.016$)")

    # 突发丢包点：单独标记
    bx, by = [], []
    for s in ["sym-1r", "hashchain-1r", "puf-2r"]:
        for mr in ["0", "3"]:
            r = pick(agg, scheme=s, link="802154", loss="burst",
                     device="m4_64", mac_retries=mr)
            n = pick(burst_agg, scheme=s, loss="burst", mac_retries=mr)
            if r and n:
                bx.append(num(r, "miss_0.1_mean"))
                by.append(num(n, "miss_0.1"))
    ax.scatter(bx, by, s=22, facecolors="none", edgecolors=C_OFF,
               linewidths=1.1, zorder=4,
               label="correlated loss ($|\\Delta| \\leq 0.07$)")
    ax.legend(loc="upper left", frameon=False)
    ax.set_xlim(-0.03, 0.7)
    ax.set_ylim(-0.03, 0.7)
    ax.set_xlabel("model miss probability")
    ax.set_ylabel("ns-3 miss probability")
    ax.set_title("(b) miss probability (100 ms deadline)", fontsize=8)

    fig.savefig(os.path.join(FIG, "fig4_validation.pdf")); fig.savefig(os.path.join(FIG, "fig4_validation.png"), dpi=200)
    plt.close(fig)


def main():
    os.makedirs(FIG, exist_ok=True)
    agg = load(os.path.join(RES, "sweep_agg.csv"))
    rto_agg = load(os.path.join(RES, "rto_agg.csv"))
    # 面板 (a) 必须用 RTO=1.0 档：pq-2r 的模型 RTO 是 0.5825 s，落在 R4 下界之上，
    # 而 ns-3 的 RTO=0.2 档低于该下界、处于自激放大区（干净链路 2422 ms vs 模型
    # 889 ms），两者不可比。RTO=1.0 同样高于下界，干净链路无重传，数值等价。
    ns3_agg = load(os.path.join(NS3, "ns3_agg_rto1.0.csv"))
    # 突发档只覆盖三个单帧/双帧方案，模型 RTO 均为 0.2，取同档
    burst_agg = load(os.path.join(NS3, "ext_agg_h1burst_rto0.2.csv"))
    # matched-mean 对照（ge20 = 平均丢包率 0.20 的相关信道）
    mm = load(os.path.join(RES, "matched_mean_agg.csv"))
    fig1(agg)
    fig2(agg, mm)
    fig3(agg, rto_agg)
    fig4(agg, ns3_agg, burst_agg)
    for f in sorted(os.listdir(FIG)):
        print("wrote", f)


if __name__ == "__main__":
    main()

