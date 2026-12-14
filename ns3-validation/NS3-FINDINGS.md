# Packet-level validation in ns-3.37: results and what they change in the model

Environment: Ubuntu 22.04, g++ 11.4, ns-3.37 (`ns-allinone-3.37`).
Program: `ns-3.37/scratch/lr-wpan-ake.cc`, extended version `lr-wpan-ake-ext.cc`.
Per-seed data: `results/ake_rto{0.2,1.0}_s{20261211..20261215}.csv`.
Aggregates: `results/ns3_agg_rto{0.2,1.0}.csv`, 2500 trials per configuration
(5 seeds x 500 handshakes).

## 0. Two properties of `lr-wpan` in ns-3.37 that had to be worked around

1. The receive callback of `LrWpanNetDevice` does not survive a
   `SetReceiveCallback()` assignment. `McpsDataIndication` invokes
   `m_receiveCallback` with four arguments, whereas `SetReceiveCallback()`
   stores a `NetDevice::ReceiveCallback` with six; the stored
   `std::function` is left empty and the first invocation faults. The program
   therefore bypasses the NetDevice layer and attaches the MAC's
   `SetMcpsDataIndicationCallback()` directly, the pattern used by the
   official `lr-wpan` example.
2. The PHY allocates `m_noise` and `m_signal` only inside
   `PlmeSetAttributeRequest(phyCurrentPage / phyCurrentChannel)`, and the MAC
   issues that request only at MLME-START. A topology built by hand has to set
   page 0 and channel 11 explicitly, otherwise `StartRx` dereferences a null
   pointer.

## 1. Clean link: the model differs by one per-frame constant

| scheme | frames | model median (ms) | ns-3 median (ms) | difference (ms) | per frame (ms) |
|---|---|---|---|---|---|
| sym-1r | 2 | 5.35 | 8.64 | 3.29 | 1.65 |
| hashchain-1r | 2 | 4.30 | 7.59 | 3.29 | 1.65 |
| puf-2r | 4 | 15.00 | 21.61 | 6.61 | 1.65 |
| ecc-2r-light | 6 | 897.00 | 908.59 | 11.59 | 1.93 |
| ecc-2r | 6 | 1353.00 | 1364.38 | 11.38 | 1.90 |
| pq-2r | 103 | 642.00 | 888.02 | 246.02 | 2.39 |

The per-frame difference lies between 1.65 and 2.39 ms and is not a fitted
parameter; it decomposes into named MAC costs:

- CSMA-CA initial backoff, BE=3 giving 0 to 7 backoff periods:
  3.5 x 20 symbols x 16 us = **1.12 ms**
- CCA detection: 8 symbols = **0.13 ms**
- ACK frame: 11 B (5 B PSDU plus 6 B preamble/SHR) = **0.35 ms**
- turnaround: 12 symbols = **0.19 ms**
- total **1.79 ms**

pq-2r sits at the top of the range because 103 queued frames raise the
backoff exponent while the channel is busy.

The consequence for the model is in `code/params.py`: the 802.15.4 link
profile uses `mtu = 114`, the value returned by `LrWpanNetDevice::GetMtu()`,
plus a per-frame MAC overhead constant of about 1.79 ms (range 1.65-2.39 ms).

## 2. The layer that retransmits decides the tail

The first version of the analytic model carried application-layer RTO only
(200 ms, backoff 2.0, at most 5 attempts) and no link-layer retransmission.
Both settings were run in ns-3.

sym-1r, 2500 trials per configuration:

| loss | mac=0 median / p99 (ms) | mac=0 miss@100 | mac=3 median / p99 (ms) | mac=3 miss@100 |
|---|---|---|---|---|
| clean | 8.64 / 10.88 | 0.0000 | 8.64 / 10.88 | 0.0000 |
| p01 | 8.64 / 208.64 | 0.0208 | 8.64 / 13.28 | 0.0000 |
| p05 | 8.64 / 210.56 | 0.0940 | 8.64 / 17.29 | 0.0000 |
| p10 | 8.96 / 609.61 | 0.1876 | 8.96 / 21.28 | 0.0008 |
| p20 | 9.60 / 3009.28 | 0.3612 | 10.08 / 25.13 | 0.0032 |

- With mac=0 the p99 follows the closed form `t_clean + k*t_retx + RTO(2^k - 1)`
  point by point: k=1 gives 208.64, k=2 gives 608.6 against a measured 609.61,
  k=3 gives 3008.6 against a measured 3009.28.
- Switching on the 802.15.4 default link-layer retry (`macMaxFrameRetries=3`)
  takes sym-1r at 20 percent loss from 3009 ms to 25 ms at p99, and from 0.361
  to 0.003 at miss@100.

The model shipped here therefore keeps a link-layer retransmission layer for
the 802.15.4 profile: every frame is attempted up to `macMaxFrameRetries`
times, a failed attempt costs an ACK wait plus backoff of the order of 1 ms,
the frame counts as delivered if any attempt succeeds, and only when all
attempts fail does the application timer take over. Without that layer the
model attributes to the application timer a tail that the link layer has
already absorbed.

## 3. A fragmented handshake is amplified by a timer that is too short

pq-2r (ML-KEM-512 and ML-DSA-44, 4.5 KB message, 103 frames), clean link:

| RTO (s) | mac | median (ms) | p99 (ms) | mean mac_tx |
|---|---|---|---|---|
| 0.2 | 0 | 1595.3 | 2301.1 | 226.5 |
| 0.2 | 3 | 2422.7 | 3897.0 | 368.6 |
| 1.0 | 0 | 888.0 | 905.6 | 105.0 |
| 1.0 | 3 | 887.9 | 906.9 | 105.0 |

The timer starts with the first frame, while the response cannot begin until
the peer has received the whole message. One pq-2r round trip takes about
470 ms (40 frames of msg0 plus 40 of msg1), so RTO=200 ms expires before the
response arrives; the device resends msg0, the channel load more than doubles
(mac_tx 105 to 226 or 369) and completion time rises from 888 ms to
1595-2422 ms.

The bound this exposes is not a constant but
`RTO > t_tx(current message) + t_tx(next message) + t_crypto`. The analytic
model has no such constraint, and the packet-level run is what makes it
visible.

## 4. Deadline verdicts confirmed at packet level

`miss@100` in ms, a failed handshake counted as a violation:

| scheme | clean | p01 | p05 | p10 | p20 |
|---|---|---|---|---|---|
| sym-1r (mac=3) | 0 | 0 | 0 | 0.0008 | 0.0032 |
| hashchain-1r (mac=3) | 0 | 0 | 0 | 0.0008 | 0.0048 |
| puf-2r (mac=3) | 0 | 0 | 0 | 0.0004 | 0.0100 |
| ecc-2r-light (mac=3) | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 |
| ecc-2r (mac=3) | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 |
| pq-2r (mac=3, RTO=1.0) | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 |

With link-layer retry on, the symmetric family meets the 100 ms deadline at
every loss rate, and ECC and PQ never do, at any loss rate and under either
retry setting. The cryptographic budget, not the channel, binds them, which is
Rule 1 at packet level.

puf-2r at the 20 ms deadline: miss@20 is 0.86-0.88 on a clean link with a
median of 21.61 ms, consistent with the model's statement that no timer value
makes it reachable, since t_clean of 15.0 ms plus t_retx of 4.55 ms already
exceeds 20 ms.

## 5. Known differences between the model and the packet-level runs

- The model has no ACK; in ns-3 the ACK shares the channel and can itself be
  lost.
- The model has no CSMA-CA backoff and no turnaround (see section 1).
- Only 802.15.4 is validated here; NB-IoT and LoRa remain analytic results.

## 6. Extended runs: burst loss and three hops

Two questions a packet-level check should answer are whether the i.i.d. loss
assumption holds and whether one hop is representative. The extended program
`lr-wpan-ake-ext.cc` adds Gilbert-Elliott burst loss and a three-hop
store-and-forward topology; both were run and compared with the model item by
item.

Consistency check first. Same seed 20261211, 500 trials, RTO=1.0, one-hop
clean link: the extended program reproduces the medians of the original to
within 0.32 ms (sym-1r 8.643 and 8.643; hashchain-1r 7.594 and 7.594; puf-2r
21.610 and 21.610; ecc-2r-light 908.590 and 908.430; ecc-2r 1364.376 and
1364.376; pq-2r 888.022 and 888.182), so the one-hop semantics are unchanged.

### 6.1 Burst loss: at equal mean loss the tail is far worse

Gilbert-Elliott with p_gb=0.15, p_bg=0.30, p_bad=0.70, p_good=0.01, a
steady-state mean loss of 0.24; 802.15.4 single hop, m4_64, middle cost tier:

| scheme | mac | model miss@100 | ns-3 miss@100 | difference |
|---|---|---|---|---|
| sym-1r | 0 | 0.3560 | 0.4052 | -0.0492 |
| sym-1r | 3 | 0.0512 | 0.0548 | -0.0036 |
| hashchain-1r | 0 | 0.3560 | 0.3716 | -0.0156 |
| hashchain-1r | 3 | 0.0512 | 0.0504 | +0.0008 |
| puf-2r | 0 | 0.5352 | 0.5996 | -0.0644 |
| puf-2r | 3 | 0.0800 | 0.0920 | -0.0120 |

Burst loss averages 0.24 against 0.20 for the i.i.d. case, only 20 percent
higher, yet with mac=3 the sym-1r miss@100 rises from 0.0040 to 0.0512, a
factor of 12.8, and p99 from 20.6 ms to 237.5 ms. The mechanism is that the
link-layer retry budget assumes independent losses: under a burst the three
retries are consumed inside one bad period. ns-3 measures 0.0548, 0.0036 above
the model, so this row is validated at packet level.

### 6.2 Three hops are not three times one hop

Clean-link ratios from one hop to three hops measured in ns-3: 2.67 for
sym-1r, 2.70 for hashchain-1r and 2.48 for puf-2r, all channel-dominated;
1.04 for ecc-2r-light, 1.03 for ecc-2r and 1.07 for pq-2r, all
cryptography-dominated. Relays forward on receipt, so fragments pipeline
across hops: N fragments over H hops occupy about (N + H - 1) frame slots
rather than N*H. pq-2r (N=41, H=3) is predicted at 762.1 ms and measured at
770.95 ms, 1.1 percent apart.

For fragment-heavy schemes the model's three-hop value is an upper bound:
pq-2r on a clean link is 2307.87 ms in the model against 950.29 ms in ns-3, a
factor of 2.43. The other five schemes, with one or two frames per message,
agree within 11 percent.

A second difference appears here. Over three hops the per-attempt failure
probability exceeds the 0.2 used by the model, because the ACK also crosses
the channel, which widens the tail. For example puf-2r at p20 with mac=3 has
miss@100 of 0.0196 in the model and 0.1388 in ns-3. The i.i.d. one-hop case
agrees closely (sym-1r at p20 with mac=0 differs by 0.0004); the gap is
confined to the multi-hop and burst configurations.

### 6.3 What this validation does not cover

- pq-2r under burst loss. `compare_ext.py` selects the nearest available RTO
  from {0.2, 1.0}, and for the model value of 0.5825 it picked 0.2, which lies
  in the self-excited region, so that configuration is not comparable and is
  excluded from the comparison. Table C of the letter lists only the three
  single-frame schemes.
- NB-IoT and LoRa. The ns-3.37 main tree has no NB-IoT model, and the LoRaWAN
  module implements duty-cycle and Class A receive-window semantics that
  differ from the per-frame model used here. Both links are analytic
  predictions in the letter and are described as such.