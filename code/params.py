# -*- coding: utf-8 -*-
"""
参数表：设备、密码原语代价、无线链路、方案族。

所有密码原语代价都标注来源；没有公开实测值的用区间表示，并在敏感性分析中扫描。
单位约定：时间用秒，能量用毫焦，字节用 B。
"""

# ---------------------------------------------------------------------------
# 1. 设备档位
# ---------------------------------------------------------------------------
# 主时钟与电流取自常见 MCU 级器件的量级（见 SOURCES）；不是实测，敏感性分析中扫描。
DEVICES = {
    "m4_64": dict(
        label="Cortex-M4 @ 64 MHz",
        f_cpu=64e6,
        i_active=8.0e-3,   # A, 运算时
        i_idle=1.5e-3,     # A, 等待时
        v=3.0,
    ),
    "m4_120": dict(
        label="Cortex-M4 @ 120 MHz",
        f_cpu=120e6,
        i_active=12.0e-3,
        i_idle=2.0e-3,
        v=3.0,
    ),
    "m0p_48": dict(
        label="Cortex-M0+ @ 48 MHz",
        f_cpu=48e6,
        i_active=5.0e-3,
        i_idle=1.0e-3,
        v=3.0,
    ),
}

# 雾节点：算力充裕，密码学代价按可忽略处理（只计入无线侧）。
FOG = dict(label="fog gateway", f_cpu=1.0e9, i_active=0.2, i_idle=0.05, v=3.3)

# ---------------------------------------------------------------------------
# 2. 密码原语代价（单位：CPU 周期）
# ---------------------------------------------------------------------------
# cycles 取自公开实测；lo/hi 是同一原语在不同实现/库之间的实测离散度，
# 用于敏感性分析，不作为"实测值"引用。
PRIMITIVES = {
    # --- 后量子（pqm4, Cortex-M4, m4fspeed / m4f） ---
    "mlkem512_keygen": dict(cycles=392_423, lo=392_423, hi=595_793, src="pqm4 m4fspeed/clean"),
    "mlkem512_encaps":  dict(cycles=390_881, lo=390_881, hi=700_605, src="pqm4 m4fspeed/clean"),
    "mlkem512_decaps":  dict(cycles=428_167, lo=428_167, hi=888_653, src="pqm4 m4fspeed/clean"),
    "mldsa44_keygen":   dict(cycles=1_426_025, lo=1_426_025, hi=1_799_062, src="pqm4 m4f/m4fstack"),
    # 签名时间因拒绝采样而剧烈抖动：min 3.90M / mean 3.94M(m4f) ~ 12.1M(m4fstack) / max 65.4M
    "mldsa44_sign":     dict(cycles=3_943_121, lo=3_901_973, hi=65_357_843, src="pqm4 m4f/m4fstack"),
    "mldsa44_verify":   dict(cycles=1_421_623, lo=1_421_623, hi=3_242_333, src="pqm4 m4f/m4fstack"),

    # --- 经典公钥（Cortex-M4 软件实现） ---
    # Oryx SAM4C @120 MHz：ECDH 113.1 ms、ECDSA 签 128 ms、验 114.9 ms
    "ecdh_p256":        dict(cycles=13_572_000, lo=3_000_000, hi=31_300_000, src="Oryx SAM4C; STM32G4; nRF52840"),
    "ecdsa_p256_sign":  dict(cycles=15_360_000, lo=3_129_000, hi=15_360_000, src="Oryx SAM4C; STM32G4"),
    "ecdsa_p256_verify":dict(cycles=13_788_000, lo=3_129_000, hi=27_684_000, src="Oryx SAM4C; TI CC26x2"),
    "ed25519_sign":     dict(cycles=3_624_000, lo=3_624_000, hi=3_624_000, src="Oryx SAM4C"),
    "ed25519_verify":   dict(cycles=3_216_000, lo=3_216_000, hi=3_216_000, src="Oryx SAM4C"),

    # --- 对称（软件实现，量级值，无逐项实测） ---
    # 区间覆盖"未优化 C"到"带汇编优化"的常见范围；敏感性分析中扫描。
    "aes128_ccm_per_byte": dict(cycles=250.0, lo=130.0, hi=500.0, src="量级估计，待敏感性扫描"),
    "hmac_sha256_per_byte": dict(cycles=450.0, lo=250.0, hi=900.0, src="量级估计，待敏感性扫描"),
    "sha256_per_byte":      dict(cycles=350.0, lo=200.0, hi=800.0, src="量级估计，待敏感性扫描"),
    "puf_response":         dict(cycles=200_000, lo=50_000, hi=2_000_000, src="量级估计，SRAM PUF 读出"),
}

SOURCES = [
    "pqm4 benchmarks (Cortex-M4): https://raw.githubusercontent.com/mupq/pqm4/master/benchmarks.md",
    "pqm4 paper: https://www.cryptojedi.org/papers/pqm4-20190721.pdf",
    "ML-DSA/HAETAE/FN-DSA on M4: https://d2j16w31g89z0j.cloudfront.net/site/2025f/abs/0220-BLIMJ.pdf",
    "Oryx SAM4C (Cortex-M4 @120 MHz): https://www.oryx-embedded.com/benchmark/microchip/crypto-sam4c.html",
    "TI CC13x2/CC26x2 crypto performance: https://www.ti.com.cn/lit/an/swra667/swra667.pdf",
    "STM32G4 crypto library performance: https://wiki.st.com/stm32mcu/wiki/Security:STM32G4_Series:_Cryptographic_Library_Performance_V5.x",
    "ARM Cortex-M crypto performance (NIST LWC 2015): https://pdfs.semanticscholar.org/940f/ae589a0fb50eefdd8e10e1bd8d03f3437f08.pdf",
    "ML-KEM/ML-DSA on Cortex-M0+ (RP2040): https://arxiv.org/pdf/2603.19340v2",
]

# ---------------------------------------------------------------------------
# 3. 无线链路档位
# ---------------------------------------------------------------------------
# rate: 有效比特率；mtu: 单帧最大载荷；overhead: 载荷之外的上空字节数；
# duty: 占空比上限（None 表示无限制）
#
# 802.15.4 档的 mtu / overhead / mac_overhead_* 三个量由 ns-3.37 包级验证反解校准
# （见 ns3-validation/NS3-FINDINGS.md 第 1 节），不是标准文本里直接读到的数：
#   mtu      = 114 B   ns-3 LrWpanNetDevice::GetMtu() 实测返回值
#                      （127 B PSDU 减 MAC 头与 FCS，无安全字段）
#   overhead = 17 B    9 B MAC 头 + 2 B FCS + 6 B 前导/SHR
#   mac_overhead_first  = 1.80 ms  一条消息的第一帧
#   mac_overhead_queued = 2.80 ms  同一条消息内背靠背的后续帧
# 两个 mac_overhead 是"每帧在纯空中时间之外附加的 MAC 层时间"，物理上对应
# CSMA-CA 退避（BE=3 时均值 3.5 个退避周期 = 1.12 ms）+ CCA 0.13 ms + ACK 0.35 ms
# + 收发转换 0.19 ms ≈ 1.79 ms；排队帧多出的约 1.0 ms 归因于背靠背发送时退避指数
# 上升（ns-3 中未逐项拆解，按实测取值）。
LINKS = {
    "802154": dict(
        label="IEEE 802.15.4 @ 250 kbps",
        rate=250e3, mtu=114, overhead=17, duty=None,
        mac_overhead_first=1.80e-3, mac_overhead_queued=2.80e-3,
        mac_retries=3,
        i_tx=12.0e-3, i_rx=12.0e-3, hops=1,
    ),
    "802154_3hop": dict(
        label="IEEE 802.15.4 多跳（3 跳）",
        rate=250e3, mtu=114, overhead=17, duty=None,
        mac_overhead_first=1.80e-3, mac_overhead_queued=2.80e-3,
        mac_retries=3,
        i_tx=12.0e-3, i_rx=12.0e-3, hops=3,
    ),
    "nbiot": dict(
        label="NB-IoT（保守档）",
        rate=50e3, mtu=1200, overhead=40, duty=None,
        mac_overhead_first=0.0, mac_overhead_queued=0.0,
        mac_retries=0,
        i_tx=120.0e-3, i_rx=45.0e-3, hops=1,
    ),
    "lora_sf7": dict(
        label="LoRa SF7（1% 占空比）",
        rate=5_470.0, mtu=200, overhead=20, duty=0.01,
        mac_overhead_first=0.0, mac_overhead_queued=0.0,
        mac_retries=0,
        i_tx=45.0e-3, i_rx=12.0e-3, hops=1,
    ),
}

# 丢包档位：iid 丢包率 + Gilbert-Elliott 突发丢包
LOSS = {
    "clean":   dict(p=0.00, burst=None),
    "p01":     dict(p=0.01, burst=None),
    "p05":     dict(p=0.05, burst=None),
    "p10":     dict(p=0.10, burst=None),
    "p20":     dict(p=0.20, burst=None),
    "burst":   dict(p=0.05, burst=dict(p_gb=0.15, p_bg=0.30, p_bad=0.70, p_good=0.01)),
    # matched-mean 对照（2026-12-12 补，回应投稿前红队评审 R1#3 / R2#3）：
    #   iid24 与 burst 的稳态平均丢包率同为 0.24；ge20 与 p20 同为 0.20。
    #   ge20 保持 p_gb/p_bg 不变（坏期平均长度 1/p_bg = 3.33 帧），只把坏期丢包率
    #   从 0.70 降到 0.58，使稳态均值落到 0.20。
    "iid24":   dict(p=0.24, burst=None),
    "ge20":    dict(p=0.05, burst=dict(p_gb=0.15, p_bg=0.30, p_bad=0.58, p_good=0.01)),
}

# 告警时限档位（秒）
DEADLINES = [0.003, 0.020, 0.100, 1.000]

# ---------------------------------------------------------------------------
# 4. 方案族
# ---------------------------------------------------------------------------
# 每个方案由若干消息组成；每条消息给出方向、字节数、发送方与接收方的原语操作。
# rounds = 往返次数；messages 里的 "dev->fog" 与 "fog->dev" 交替构成一轮。
# 这些参数取自已发表方案族的公开结构，不复现协议细节。
def _sym_bytes(n):
    return n


SCHEMES = {
    "sym-1r": dict(
        label="对称 MAC 挑战-应答（1 轮）",
        family="symmetric",
        rounds=1,
        messages=[
            dict(dir="dev->fog", bytes=48, ops_dev=[("hmac_sha256_per_byte", 48)]),
            dict(dir="fog->dev", bytes=48, ops_dev=[("hmac_sha256_per_byte", 48)]),
        ],
    ),
    "hashchain-1r": dict(
        label="哈希链令牌（1 轮）",
        family="symmetric",
        rounds=1,
        messages=[
            dict(dir="dev->fog", bytes=40, ops_dev=[("sha256_per_byte", 40)]),
            dict(dir="fog->dev", bytes=32, ops_dev=[("sha256_per_byte", 32)]),
        ],
    ),
    "puf-2r": dict(
        label="PUF 认证密钥交换（2 轮）",
        family="puf",
        rounds=2,
        messages=[
            dict(dir="dev->fog", bytes=32, ops_dev=[]),
            dict(dir="fog->dev", bytes=64, ops_dev=[("puf_response", 1)]),
            dict(dir="dev->fog", bytes=96, ops_dev=[("hmac_sha256_per_byte", 96)]),
            dict(dir="fog->dev", bytes=48, ops_dev=[("hmac_sha256_per_byte", 48)]),
        ],
    ),
    "ecc-2r": dict(
        label="ECC 认证密钥交换（2 轮，ECDH+ECDSA）",
        family="ecc",
        rounds=2,
        messages=[
            dict(dir="dev->fog", bytes=140, ops_dev=[("ecdh_p256", 1), ("ecdsa_p256_sign", 1)]),
            dict(dir="fog->dev", bytes=140, ops_dev=[("ecdh_p256", 1), ("ecdsa_p256_verify", 1)]),
            dict(dir="dev->fog", bytes=64, ops_dev=[("ecdsa_p256_sign", 1)]),
            dict(dir="fog->dev", bytes=64, ops_dev=[("ecdsa_p256_verify", 1)]),
        ],
    ),
    "ecc-2r-light": dict(
        label="ECC 认证密钥交换（2 轮，轻量变体：末轮用 MAC 确认）",
        family="ecc",
        rounds=2,
        messages=[
            dict(dir="dev->fog", bytes=140, ops_dev=[("ecdh_p256", 1), ("ecdsa_p256_sign", 1)]),
            dict(dir="fog->dev", bytes=140, ops_dev=[("ecdh_p256", 1), ("ecdsa_p256_verify", 1)]),
            dict(dir="dev->fog", bytes=48, ops_dev=[("hmac_sha256_per_byte", 48)]),
            dict(dir="fog->dev", bytes=48, ops_dev=[("hmac_sha256_per_byte", 48)]),
        ],
    ),
    "pq-2r": dict(
        label="后量子混合（2 轮，ML-KEM-512 + ML-DSA-44）",
        family="pq",
        rounds=2,
        messages=[
            dict(dir="dev->fog", bytes=800 + 1312 + 2420,
                 ops_dev=[("mlkem512_keygen", 1), ("mldsa44_sign", 1)]),
            dict(dir="fog->dev", bytes=768 + 1312 + 2420,
                 ops_dev=[("mlkem512_encaps", 1), ("mldsa44_verify", 1)]),
            dict(dir="dev->fog", bytes=2420, ops_dev=[("mldsa44_sign", 1)]),
            dict(dir="fog->dev", bytes=64, ops_dev=[("mldsa44_verify", 1)]),
        ],
    ),
}

# 重传策略（工业默认做法的量级）
# max_retries / backoff / rto 是应用层；mac_retries 是链路层（见 LINKS）。
RETRANS = dict(rto=0.200, backoff=2.0, max_retries=5, jitter=0.0)

# MAC 层重传档位。802.15.4 的 macMaxFrameRetries 默认 3；0 表示关掉链路层重传、
# 只留应用层 RTO。ns-3 验证表明这一档位决定了违约尾部（NS3-FINDINGS.md 第 2 节）。
MAC_RETRY_LEVELS = [0, 3]

SOURCES_LINKS = [
    "IEEE 802.15.4 物理层速率与帧长：标准公开参数",
    "LoRa SF7 速率与 1% 占空比：常见区域法规上限",
    "NB-IoT 速率：保守档位，敏感性分析中扫描",
    "802.15.4 的 mtu/overhead/MAC 开销：ns-3.37 包级验证反解，见 ns3-validation/NS3-FINDINGS.md",
]
