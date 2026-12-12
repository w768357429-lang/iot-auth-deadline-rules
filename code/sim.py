# -*- coding: utf-8 -*-
"""
握手完成时间的事件级仿真。

模型（每条消息顺序执行，不建完整事件队列）：
  1. 设备侧密码学计算（周期 / 主频）
  2. 占空比等待：设备发射后必须静默 t_tx * (1/duty - 1)
  3. 分片：字节数超过单帧载荷时拆成多帧
  4. 逐帧、逐跳传输；每跳带链路层重传（802.15.4 的 macMaxFrameRetries）
     每帧时间 = (载荷 + 上空开销) * 8 / 速率 + 每帧 MAC 开销
     （CSMA-CA 退避 + CCA + ACK + 收发转换；首帧与排队帧取值不同）
  5. 某跳的 MAC 重传用尽仍丢包，则等待应用层 RTO（指数退避）后整条消息重传，
     不重做密码学
  6. 应用层重传次数用尽则握手失败（记为所有时限都违约）

802.15.4 档的 mtu / overhead / 每帧 MAC 开销由 ns-3.37 包级验证反解校准，
见 ns3-validation/NS3-FINDINGS.md。
"""
import math
import random

import params as P

# 应用层每条消息的固定头（与 ns-3 对照程序 lr-wpan-ake.cc 的 HDR 一致）
APP_HDR = 3

# RTO 安全系数，见 rto_min_safe()
RTO_SAFETY = 1.05


def _cycles(ops, mode="mid"):
    """按模式取原语周期数。mode: mid / lo / hi（敏感性分析用）。"""
    total = 0.0
    for name, mult in ops:
        spec = P.PRIMITIVES[name]
        if mode == "lo":
            c = spec["lo"]
        elif mode == "hi":
            c = spec["hi"]
        else:
            c = spec["cycles"]
        total += c * mult
    return total


def _frames(msg_bytes, link):
    """把一条消息拆成帧，返回每帧载荷字节数列表。"""
    payload = msg_bytes + APP_HDR
    mtu = link["mtu"]
    out = []
    remaining = payload
    while remaining > 0:
        chunk = min(mtu, remaining)
        out.append(chunk)
        remaining -= chunk
    return out


def msg_tx_time(msg_bytes, link):
    """一条消息在链路上的完整传输时间（含每帧 MAC 开销，不含丢包重传）。"""
    frames = _frames(msg_bytes, link)
    oh_first = link.get("mac_overhead_first", 0.0)
    oh_queued = link.get("mac_overhead_queued", 0.0)
    total = 0.0
    for i, c in enumerate(frames):
        oh = oh_first if i == 0 else oh_queued
        total += (c + link["overhead"]) * 8.0 / link["rate"] + oh
    return total * link["hops"]


def rto_min_safe(scheme_key, link_key):
    """RTO 下界（含安全系数）。

    设备在发出第 k 条消息的第一帧时启动 RTO 计时器，而响应要等对方收完整条
    消息后才开始回。所以 RTO 必须覆盖"本条消息的完整传输 + 下一条消息的完整
    传输"，再乘安全系数 RTO_SAFETY 吸收 CSMA-CA 退避的随机性。

    系数 1.05 是 ns-3 实测的翻转点：pq-2r 在 802.15.4 上的均值界是 556.7 ms
    （msg0 40 帧 + msg1 40 帧），ns-3 中 RTO=0.56 s 仍自激（mac_tx 126.5）、
    RTO=0.58 s 干净（mac_tx 105.0），翻转点在均值界的 1.01–1.04 倍之间；
    取 1.05 留一点余量。低于这个界会自激重传：RTO=0.2 s 时 pq-2r 的信道负载
    从 105 帧涨到 226 帧，完成时间从 888 ms 涨到 1595 ms
    （ns3-validation/NS3-FINDINGS.md 第 3 节）。

    返回 (下界, 触界的那一对消息下标)。
    """
    scheme = P.SCHEMES[scheme_key]
    link = P.LINKS[link_key]
    msgs = scheme["messages"]
    worst, where = 0.0, -1
    for k in range(len(msgs) - 1):
        if msgs[k]["dir"] != "dev->fog":
            continue
        need = msg_tx_time(msgs[k]["bytes"], link) + msg_tx_time(msgs[k + 1]["bytes"], link)
        if need > worst:
            worst, where = need, k
    return worst * RTO_SAFETY, where


class LossModel:
    """丢包模型：iid 或 Gilbert-Elliott 突发。"""

    def __init__(self, spec, rng):
        self.rng = rng
        self.burst = spec.get("burst")
        if self.burst:
            # p_good 登记在 params.LOSS[*]["burst"] 里；缺省 0.01 仅为向后兼容旧结果
            self.p_good = self.burst.get("p_good", 0.01)
            self.p_bad = self.burst["p_bad"]
            self.p_gb = self.burst["p_gb"]
            self.p_bg = self.burst["p_bg"]
            pi_bad = self.p_gb / (self.p_gb + self.p_bg)
            self.state_bad = rng.random() < pi_bad
            self.avg_loss = pi_bad * self.p_bad + (1 - pi_bad) * self.p_good
        else:
            self.p = spec["p"]
            self.avg_loss = self.p

    def lost(self):
        if not self.burst:
            return self.rng.random() < self.p
        if self.state_bad:
            lost = self.rng.random() < self.p_bad
            if self.rng.random() < self.p_bg:
                self.state_bad = False
        else:
            lost = self.rng.random() < self.p_good
            if self.rng.random() < self.p_gb:
                self.state_bad = True
        return lost


def _rounds(msgs):
    """把消息序列分轮：一轮 = 一条 dev->fog + 紧随的一条 fog->dev。

    与 ns-3 对照程序的语义一致：设备超时后重发的是"本轮的第一条消息"，
    雾节点收到重复帧后重发本轮的第二条，所以一轮失败会整体重来，
    而不是两条消息各自独立重传。
    """
    out = []
    i = 0
    while i < len(msgs):
        if (msgs[i]["dir"] == "dev->fog" and i + 1 < len(msgs)
                and msgs[i + 1]["dir"] == "fog->dev"):
            out.append([msgs[i], msgs[i + 1]])
            i += 2
        else:
            out.append([msgs[i]])
            i += 1
    return out


def simulate_once(scheme_key, link_key, loss_key, device_key, rng,
                  mode="mid", retrans=None, mac_retries=None):
    """跑一次握手，返回结果字典。

    mac_retries: 链路层每跳最大重传次数；None 表示用链路档位的默认值。
    """
    scheme = P.SCHEMES[scheme_key]
    link = P.LINKS[link_key]
    dev = P.DEVICES[device_key]
    rt = dict(P.RETRANS)
    if retrans:
        rt.update(retrans)
    if mac_retries is None:
        mac_retries = link.get("mac_retries", 0)
    loss = LossModel(P.LOSS[loss_key], rng)

    f_cpu = dev["f_cpu"]
    hops = link["hops"]
    duty = link["duty"]
    overhead = link["overhead"]
    rate = link["rate"]
    oh_first = link.get("mac_overhead_first", 0.0)
    oh_queued = link.get("mac_overhead_queued", 0.0)

    st = dict(t=0.0, t_crypto=0.0, t_air=0.0, t_wait=0.0,
              t_tx_dev=0.0, t_rx_dev=0.0, n_mac_retx=0, radio_free_at=0.0)

    def transmit(msg):
        """传一条消息，返回是否丢包（MAC 重传用尽后仍未送达）。"""
        frames = _frames(msg["bytes"], link)
        is_dev_tx = msg["dir"] == "dev->fog"
        if is_dev_tx and duty is not None and st["t"] < st["radio_free_at"]:
            w = st["radio_free_at"] - st["t"]
            st["t"] += w
            st["t_wait"] += w

        t_dev_tx_msg = 0.0
        t_dev_last_end = st["t"]
        lost = False
        for fi, chunk in enumerate(frames):
            mac_oh = oh_first if fi == 0 else oh_queued
            for h in range(hops):
                hop_ok = False
                for k in range(mac_retries + 1):
                    if k > 0:
                        st["n_mac_retx"] += 1
                    tf = (chunk + overhead) * 8.0 / rate + mac_oh
                    st["t"] += tf
                    st["t_air"] += tf
                    if is_dev_tx and h == 0:
                        st["t_tx_dev"] += tf
                        t_dev_tx_msg += tf
                        t_dev_last_end = st["t"]
                    elif (not is_dev_tx) and h == hops - 1:
                        st["t_rx_dev"] += tf
                    if not loss.lost():
                        hop_ok = True
                        break
                if not hop_ok:
                    lost = True
                    break
            if lost:
                break

        if is_dev_tx and duty is not None:
            st["radio_free_at"] = t_dev_last_end + t_dev_tx_msg * (1.0 / duty - 1.0)
        return lost

    n_attempts = 0
    failed = False

    for rnd in _rounds(scheme["messages"]):
        t_ops_first = _cycles(rnd[0]["ops_dev"], mode) / f_cpu
        t_ops_resp = _cycles(rnd[1]["ops_dev"], mode) / f_cpu if len(rnd) > 1 else 0.0

        attempt = 0
        delivered = False
        while attempt <= rt["max_retries"] and not delivered:
            attempt += 1
            n_attempts += 1

            # 本轮第一条消息的密码学只在第一次做，重传不重做
            if attempt == 1:
                st["t"] += t_ops_first
                st["t_crypto"] += t_ops_first

            lost = transmit(rnd[0])
            if not lost and len(rnd) > 1:
                # 设备收到响应后要重新验证，每次收到都付
                st["t"] += t_ops_resp
                st["t_crypto"] += t_ops_resp
                lost = transmit(rnd[1])

            if not lost:
                delivered = True
            else:
                if attempt > rt["max_retries"]:
                    break
                rto = rt["rto"] * (rt["backoff"] ** (attempt - 1))
                if rt["jitter"]:
                    rto *= 1.0 + rt["jitter"] * (rng.random() - 0.5)
                st["t"] += rto
                st["t_wait"] += rto

        if not delivered:
            failed = True
            break

    t = st["t"]
    t_crypto = st["t_crypto"]
    t_tx_dev = st["t_tx_dev"]
    t_rx_dev = st["t_rx_dev"]

    # 设备侧能耗（mJ）
    t_idle = max(0.0, t - t_crypto - t_tx_dev - t_rx_dev)
    e_mj = (
        t_crypto * dev["i_active"]
        + t_tx_dev * link["i_tx"]
        + t_rx_dev * link["i_rx"]
        + t_idle * dev["i_idle"]
    ) * dev["v"] * 1e3

    return dict(
        scheme=scheme_key,
        link=link_key,
        loss=loss_key,
        device=device_key,
        failed=failed,
        t_total=t,
        t_crypto=t_crypto,
        t_air=st["t_air"],
        t_wait=st["t_wait"],
        n_attempts=n_attempts,
        n_mac_retx=st["n_mac_retx"],
        energy_mj=e_mj,
        loss_avg=loss.avg_loss,
    )


def summarize(records, deadlines=P.DEADLINES):
    """把一批记录聚合成统计量。"""
    n = len(records)
    n_fail = sum(1 for r in records if r["failed"])
    times = sorted(r["t_total"] for r in records if not r["failed"])

    def pct(p):
        if not times:
            return float("nan")
        k = (len(times) - 1) * p
        lo, hi = math.floor(k), math.ceil(k)
        if lo == hi:
            return times[int(k)]
        return times[lo] + (times[hi] - times[lo]) * (k - lo)

    out = dict(
        n=n,
        fail_rate=n_fail / n if n else float("nan"),
        t_median=pct(0.50),
        t_p95=pct(0.95),
        t_p99=pct(0.99),
        t_mean=sum(times) / len(times) if times else float("nan"),
        crypto_share=sum(r["t_crypto"] for r in records) / sum(r["t_total"] for r in records)
        if records else float("nan"),
        air_share=sum(r["t_air"] for r in records) / sum(r["t_total"] for r in records)
        if records else float("nan"),
        wait_share=sum(r["t_wait"] for r in records) / sum(r["t_total"] for r in records)
        if records else float("nan"),
        energy_mj_mean=sum(r["energy_mj"] for r in records) / n if n else float("nan"),
        attempts_mean=sum(r["n_attempts"] for r in records) / n if n else float("nan"),
        mac_retx_mean=sum(r["n_mac_retx"] for r in records) / n if n else float("nan"),
    )
    for d in deadlines:
        miss = sum(1 for r in records if r["failed"] or r["t_total"] > d)
        out["miss_%g" % d] = miss / n if n else float("nan")
    return out
