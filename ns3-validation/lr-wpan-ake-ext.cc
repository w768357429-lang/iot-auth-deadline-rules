/*
 * lr-wpan-ake-ext.cc — lr-wpan-ake.cc 的扩展版（ns-3.37）
 *
 * 相对原版新增两档，用来关闭原版留下的两个缺口：
 *   (1) Gilbert-Elliott burst 丢包
 *   (2) 3 跳存储转发拓扑
 *
 * 与自建模型 code/sim.py 的对齐点（改动前逐条核对过）：
 *   - sim.py 的 LossModel 在 simulate_once() 里只建一个实例，状态机跨方向、
 *     跨跳共享；本程序用同一个 DropLossModel 实例挂到所有信道上。
 *   - sim.py 的 transmit() 里每跳每次 attempt 调一次 loss.lost()；本程序的
 *     DoCalcRxPower 每次传输被调一次（ns-3 中一次 attempt = 1 数据帧 + 1 ACK）。
 *   - sim.py 每次握手按稳态分布 pi_bad = p_gb/(p_gb+p_bg) 抽初始状态；
 *     本程序在 RunTrial() 里调 ResetState() 做同样的事。
 *   - sim.py 的 p_good = 0.01（好状态下仍有 1% 丢包），不是 0。
 *   - 每跳一个独立信道，避免跨跳争用，匹配模型的逐跳串行语义。
 *
 * 已知语义差异（正文需写明，不是 bug）：
 *   模型 3 跳是逐帧完全串行——帧 0 走完三跳才发帧 1。ns-3 的中继收到即转发，
 *   会跨跳流水线。对单帧方案两者一致；对分片多的方案（pq-2r 41 帧）模型偏保守，
 *   是上界。
 *
 * 拓扑：
 *   --hops 1 : dev(00:01) -------- fog(00:02)
 *   --hops 3 : dev(00:01) -- r1a(00:02) | r1b(00:03) -- r2a(00:04)
 *                                   | r2b(00:05) -- fog(00:06)
 *   每个中继有两个 NetDevice（各挂一个信道），收到即从另一侧转发。
 */

#include <ns3/command-line.h>
#include <ns3/constant-position-mobility-model.h>
#include <ns3/core-module.h>
#include <ns3/lr-wpan-module.h>
#include <ns3/packet.h>
#include <ns3/propagation-delay-model.h>
#include <ns3/propagation-loss-model.h>
#include <ns3/rng-seed-manager.h>
#include <ns3/single-model-spectrum-channel.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include <execinfo.h>
#include <signal.h>
#include <unistd.h>

using namespace ns3;

static void
SegvHandler(int sig)
{
    void* array[40];
    int size = backtrace(array, 40);
    std::fprintf(stderr, "\n=== SIGSEGV (%d) ===\n", sig);
    std::fflush(stderr);
    backtrace_symbols_fd(array, size, STDERR_FILENO);
    _exit(139);
}

// ---------------------------------------------------------------------------
// 帧与分片（与原版一致）
// ---------------------------------------------------------------------------
static const uint32_t FRAME_PAYLOAD = 114;
static const uint32_t HDR = 3;
static const uint32_t FRAG_PAYLOAD = FRAME_PAYLOAD - HDR; // 111

static uint32_t
NumFrags(uint32_t bytes)
{
    return (bytes + FRAG_PAYLOAD - 1) / FRAG_PAYLOAD;
}

// ---------------------------------------------------------------------------
// 丢包模型：iid 或 Gilbert-Elliott 突发
// ---------------------------------------------------------------------------
class DropLossModel : public PropagationLossModel
{
  public:
    static TypeId GetTypeId()
    {
        static TypeId tid = TypeId("DropLossModel")
                                .SetParent<PropagationLossModel>()
                                .SetGroupName("Propagation")
                                .AddConstructor<DropLossModel>();
        return tid;
    }

    void SetIid(double p)
    {
        m_mode = IID;
        m_p = p;
    }

    void SetBurst(double pGood, double pBad, double pGb, double pBg)
    {
        m_mode = BURST;
        m_pGood = pGood;
        m_pBad = pBad;
        m_pGb = pGb;
        m_pBg = pBg;
    }

    // 每次握手开始时调用：按稳态分布重置（对应 sim.py 新建一个 LossModel）
    void ResetState()
    {
        if (m_mode == BURST)
        {
            double piBad = m_pGb / (m_pGb + m_pBg);
            m_stateBad = m_rv->GetValue() < piBad;
        }
    }

  private:
    enum Mode
    {
        IID,
        BURST
    };

    double DoCalcRxPower(double txPowerDbm, Ptr<MobilityModel> a, Ptr<MobilityModel> b) const override
    {
        bool lost;
        if (m_mode == IID)
        {
            lost = m_rv->GetValue() < m_p;
        }
        else
        {
            // 与 sim.py LossModel.lost() 逐行对应
            if (m_stateBad)
            {
                lost = m_rv->GetValue() < m_pBad;
                if (m_rv->GetValue() < m_pBg)
                {
                    m_stateBad = false;
                }
            }
            else
            {
                lost = m_rv->GetValue() < m_pGood;
                if (m_rv->GetValue() < m_pGb)
                {
                    m_stateBad = true;
                }
            }
        }
        if (lost)
        {
            return -300.0; // 远低于接收灵敏度，PHY 判定 SINR 不足而丢弃
        }
        return txPowerDbm; // 不叠加路径损耗，隔离出纯 MAC/PHY 时序
    }

    int64_t DoAssignStreams(int64_t stream) override
    {
        m_rv->SetStream(stream);
        return 1;
    }

    Mode m_mode{IID};
    double m_p{0.0};
    double m_pGood{0.01};
    double m_pBad{0.70};
    double m_pGb{0.15};
    double m_pBg{0.30};
    mutable bool m_stateBad{false};
    Ptr<UniformRandomVariable> m_rv{CreateObject<UniformRandomVariable>()};
};

// ---------------------------------------------------------------------------
// 代价表（与 code/params.py 的 mid 档逐项一致）
// ---------------------------------------------------------------------------
static const double F_CPU = 64e6;

struct Prim
{
    const char* name;
    double cycles;
};

static const Prim PRIMS[] = {
    {"hmac_sha256_per_byte", 450.0},
    {"sha256_per_byte", 350.0},
    {"puf_response", 200000.0},
    {"ecdh_p256", 13572000.0},
    {"ecdsa_p256_sign", 15360000.0},
    {"ecdsa_p256_verify", 13788000.0},
    {"mlkem512_keygen", 392423.0},
    {"mlkem512_encaps", 390881.0},
    {"mldsa44_sign", 3943121.0},
    {"mldsa44_verify", 1421623.0},
};

static double
Cycles(const char* name, double mult)
{
    for (const auto& p : PRIMS)
    {
        if (std::strcmp(p.name, name) == 0)
        {
            return p.cycles * mult;
        }
    }
    std::fprintf(stderr, "unknown primitive %s\n", name);
    return 0.0;
}

struct MsgDef
{
    bool devToFog;
    uint32_t bytes;
    double tOps;
};

struct SchemeDef
{
    std::string name;
    std::vector<MsgDef> msgs;
};

static std::vector<SchemeDef>
BuildSchemes()
{
    std::vector<SchemeDef> s;

    {
        SchemeDef d;
        d.name = "sym-1r";
        d.msgs.push_back({true, 48, Cycles("hmac_sha256_per_byte", 48) / F_CPU});
        d.msgs.push_back({false, 48, Cycles("hmac_sha256_per_byte", 48) / F_CPU});
        s.push_back(d);
    }
    {
        SchemeDef d;
        d.name = "hashchain-1r";
        d.msgs.push_back({true, 40, Cycles("sha256_per_byte", 40) / F_CPU});
        d.msgs.push_back({false, 32, Cycles("sha256_per_byte", 32) / F_CPU});
        s.push_back(d);
    }
    {
        SchemeDef d;
        d.name = "puf-2r";
        d.msgs.push_back({true, 32, 0.0});
        d.msgs.push_back({false, 64, Cycles("puf_response", 1) / F_CPU});
        d.msgs.push_back({true, 96, Cycles("hmac_sha256_per_byte", 96) / F_CPU});
        d.msgs.push_back({false, 48, Cycles("hmac_sha256_per_byte", 48) / F_CPU});
        s.push_back(d);
    }
    {
        SchemeDef d;
        d.name = "ecc-2r-light";
        d.msgs.push_back({true,
                          140,
                          (Cycles("ecdh_p256", 1) + Cycles("ecdsa_p256_sign", 1)) / F_CPU});
        d.msgs.push_back({false,
                          140,
                          (Cycles("ecdh_p256", 1) + Cycles("ecdsa_p256_verify", 1)) / F_CPU});
        d.msgs.push_back({true, 48, Cycles("hmac_sha256_per_byte", 48) / F_CPU});
        d.msgs.push_back({false, 48, Cycles("hmac_sha256_per_byte", 48) / F_CPU});
        s.push_back(d);
    }
    {
        SchemeDef d;
        d.name = "ecc-2r";
        d.msgs.push_back({true,
                          140,
                          (Cycles("ecdh_p256", 1) + Cycles("ecdsa_p256_sign", 1)) / F_CPU});
        d.msgs.push_back({false,
                          140,
                          (Cycles("ecdh_p256", 1) + Cycles("ecdsa_p256_verify", 1)) / F_CPU});
        d.msgs.push_back({true, 64, Cycles("ecdsa_p256_sign", 1) / F_CPU});
        d.msgs.push_back({false, 64, Cycles("ecdsa_p256_verify", 1) / F_CPU});
        s.push_back(d);
    }
    {
        SchemeDef d;
        d.name = "pq-2r";
        d.msgs.push_back({true,
                          4532,
                          (Cycles("mlkem512_keygen", 1) + Cycles("mldsa44_sign", 1)) / F_CPU});
        d.msgs.push_back({false,
                          4500,
                          (Cycles("mlkem512_encaps", 1) + Cycles("mldsa44_verify", 1)) / F_CPU});
        d.msgs.push_back({true, 2420, Cycles("mldsa44_sign", 1) / F_CPU});
        d.msgs.push_back({false, 64, Cycles("mldsa44_verify", 1) / F_CPU});
        s.push_back(d);
    }
    return s;
}

// ---------------------------------------------------------------------------
// 拓扑
// ---------------------------------------------------------------------------
static uint32_t g_hops = 1;
static Ptr<LrWpanNetDevice> g_dev;
static Ptr<LrWpanNetDevice> g_fog;
static Mac16Address g_devNextHop; // 设备发出时用的下一跳地址
static Mac16Address g_fogNextHop; // 雾节点发出时用的下一跳地址
static std::vector<Ptr<LrWpanNetDevice>> g_allDevs;

// 中继：in 侧收，out 侧转
struct RelaySide
{
    Ptr<LrWpanNetDevice> in;
    Ptr<LrWpanNetDevice> out;
    Mac16Address nextHop;
};
static std::vector<RelaySide> g_relays;

// ---------------------------------------------------------------------------
// 全局状态
// ---------------------------------------------------------------------------
static Ptr<DropLossModel> g_loss;

static const SchemeDef* g_scheme = nullptr;
static double g_rto = 0.2;
static double g_backoff = 2.0;
static uint32_t g_maxRetries = 5;

// 设备侧
static uint32_t g_devExpected = 0;
static uint32_t g_devRetries = 0;
static EventId g_devTimer;
static std::vector<bool> g_devGot;
static uint32_t g_devGotCount = 0;
static Time g_devStart;
static uint32_t g_devAppTx = 0;
static uint32_t g_macTx = 0;    // 设备侧（与原版 lr-wpan-ake.cc 语义一致）
static uint32_t g_macTxAll = 0; // 全部设备（3 跳时反映整条路径的信道负载）
static bool g_devDone = false;
static bool g_devOk = false;

// 雾节点侧
static uint32_t g_fogCur = 0xFF;
static std::vector<bool> g_fogGot;
static uint32_t g_fogGotCount = 0;

// 结果
static uint32_t g_trialId = 0;
static FILE* g_out = nullptr;
static std::string g_lossName;
static uint32_t g_macRetries = 0;

static void DevTimeout();
static void DevSendCurrent();

static void
SendMsg(Ptr<LrWpanNetDevice> from, const Mac16Address& dst, uint32_t msgIdx)
{
    const MsgDef& m = g_scheme->msgs[msgIdx];
    uint32_t n = NumFrags(m.bytes);
    for (uint32_t f = 0; f < n; ++f)
    {
        uint32_t payload = std::min(FRAG_PAYLOAD, m.bytes - f * FRAG_PAYLOAD);
        uint8_t buf[FRAME_PAYLOAD];
        buf[0] = static_cast<uint8_t>(msgIdx);
        buf[1] = static_cast<uint8_t>(f);
        buf[2] = static_cast<uint8_t>(n);
        std::memset(buf + HDR, 0xAB, payload);
        Ptr<Packet> p = Create<Packet>(buf, payload + HDR);
        from->Send(p, dst, 0);
    }
}

// 中继转发：收到即从另一侧发出（不做任何处理，模拟纯存储转发）
static void
RelayRx(int idx, McpsDataIndicationParams params, Ptr<Packet> p)
{
    const RelaySide& r = g_relays[idx];
    r.out->Send(p, r.nextHop, 0);
}

static void
DevFinish()
{
    g_devDone = true;
    g_devOk = true;
    Simulator::Cancel(g_devTimer);
    double dur = (Simulator::Now() - g_devStart).GetSeconds();
    std::fprintf(g_out,
                 "%s,%s,%u,%u,%u,%d,%.6f,%u,%u,%u\n",
                 g_scheme->name.c_str(),
                 g_lossName.c_str(),
                 g_hops,
                 g_macRetries,
                 g_trialId,
                 1,
                 dur,
                 g_devAppTx,
                 g_macTx,
                 g_macTxAll);
}

static void
DevFail()
{
    if (g_devDone)
    {
        return;
    }
    g_devDone = true;
    g_devOk = false;
    Simulator::Cancel(g_devTimer);
    std::fprintf(g_out,
                 "%s,%s,%u,%u,%u,%d,%.6f,%u,%u,%u\n",
                 g_scheme->name.c_str(),
                 g_lossName.c_str(),
                 g_hops,
                 g_macRetries,
                 g_trialId,
                 0,
                 -1.0,
                 g_devAppTx,
                 g_macTx,
                 g_macTxAll);
}

static void
DevSendCurrent()
{
    uint32_t idx = g_devExpected - 1;
    SendMsg(g_dev, g_devNextHop, idx);
    g_devAppTx++;
    double rto = g_rto * std::pow(g_backoff, g_devRetries);
    g_devTimer = Simulator::Schedule(Seconds(rto), &DevTimeout);
}

static void
DevTimeout()
{
    if (g_devDone)
    {
        return;
    }
    if (g_devRetries >= g_maxRetries)
    {
        DevFail();
        return;
    }
    g_devRetries++;
    g_devGot.assign(NumFrags(g_scheme->msgs[g_devExpected].bytes), false);
    g_devGotCount = 0;
    DevSendCurrent();
}

static void
DevRx(McpsDataIndicationParams params, Ptr<Packet> p)
{
    if (g_devDone || p->GetSize() < HDR)
    {
        return;
    }
    uint8_t h[HDR];
    p->CopyData(h, HDR);
    uint32_t msgIdx = h[0];
    uint32_t fragIdx = h[1];
    uint32_t nFrags = h[2];

    if (msgIdx != g_devExpected)
    {
        return;
    }
    if (fragIdx == 0)
    {
        g_devGot.assign(nFrags, false);
        g_devGotCount = 0;
    }
    if (fragIdx >= g_devGot.size())
    {
        return;
    }
    if (!g_devGot[fragIdx])
    {
        g_devGot[fragIdx] = true;
        g_devGotCount++;
    }
    if (g_devGotCount == nFrags)
    {
        Simulator::Cancel(g_devTimer);
        double tOps = g_scheme->msgs[msgIdx].tOps;
        g_devExpected++;
        if (g_devExpected >= g_scheme->msgs.size())
        {
            Simulator::Schedule(Seconds(tOps), &DevFinish);
            return;
        }
        double tNext = g_scheme->msgs[g_devExpected].tOps;
        g_devExpected++;
        g_devRetries = 0;
        g_devGot.assign(NumFrags(g_scheme->msgs[g_devExpected].bytes), false);
        g_devGotCount = 0;
        Simulator::Schedule(Seconds(tOps + tNext), &DevSendCurrent);
    }
}

static void
FogRx(McpsDataIndicationParams params, Ptr<Packet> p)
{
    if (p->GetSize() < HDR)
    {
        return;
    }
    uint8_t h[HDR];
    p->CopyData(h, HDR);
    uint32_t msgIdx = h[0];
    uint32_t fragIdx = h[1];
    uint32_t nFrags = h[2];

    if (msgIdx + 1 >= g_scheme->msgs.size())
    {
        return;
    }
    if (msgIdx != g_fogCur || fragIdx == 0)
    {
        g_fogCur = msgIdx;
        g_fogGot.assign(nFrags, false);
        g_fogGotCount = 0;
    }
    if (fragIdx >= g_fogGot.size())
    {
        return;
    }
    if (!g_fogGot[fragIdx])
    {
        g_fogGot[fragIdx] = true;
        g_fogGotCount++;
    }
    if (g_fogGotCount == nFrags)
    {
        g_fogCur = 0xFF;
        SendMsg(g_fog, g_fogNextHop, msgIdx + 1);
    }
}

static void
OnMacTxDev(Ptr<const Packet> p)
{
    g_macTx++;
    g_macTxAll++;
}

static void
OnMacTxAll(Ptr<const Packet> p)
{
    g_macTxAll++;
}

// ---------------------------------------------------------------------------
// 丢包档位
// ---------------------------------------------------------------------------
static std::vector<SchemeDef> g_schemes;
static double g_gap = 60.0;

struct LossCfg
{
    std::string name;
    bool burst;
    double p;    // iid 档的丢包率（burst 档不用）
    double pBad; // burst 档的坏态丢包率；好态恒为 0.01
};

// 与 params.py 的 LOSS 逐项对应；burst 的 p_good = 0.01 在 DropLossModel 里
static std::vector<LossCfg> g_lossCfg = {
    {"clean", false, 0.00, 0.0},
    {"p01", false, 0.01, 0.0},
    {"p05", false, 0.05, 0.0},
    {"p10", false, 0.10, 0.0},
    {"p20", false, 0.20, 0.0},
    {"burst", true, 0.05, 0.70},
    // matched-mean 对照（2026-12-12 补，回应投稿前红队评审 R1#3 / R2#3）：
    //   iid24 与 burst 的稳态平均丢包率同为 0.24；ge20 与 p20 同为 0.20。
    //   ge20 保持 p_gb/p_bg 不变，只把坏态丢包率从 0.70 降到 0.58。
    {"iid24", false, 0.24, 0.0},
    {"ge20", true, 0.05, 0.58},
};

static void
RunTrial(uint32_t trialId, uint32_t schemeIdx, uint32_t lossIdx, uint32_t macRetries)
{
    g_scheme = &g_schemes[schemeIdx];
    const LossCfg& lc = g_lossCfg[lossIdx];
    g_lossName = lc.name;
    g_macRetries = macRetries;

    if (lc.burst)
    {
        g_loss->SetBurst(0.01, lc.pBad, 0.15, 0.30);
    }
    else
    {
        g_loss->SetIid(lc.p);
    }
    // 每次握手按稳态分布重置状态（对应 sim.py 每次 simulate_once 新建 LossModel）
    g_loss->ResetState();

    for (auto& d : g_allDevs)
    {
        d->GetMac()->SetMacMaxFrameRetries(static_cast<uint8_t>(macRetries));
    }

    if (trialId == 0)
    {
        std::fprintf(stderr,
                     "[combo] %s %s hops=%u mac=%u\n",
                     g_scheme->name.c_str(),
                     g_lossName.c_str(),
                     g_hops,
                     macRetries);
        std::fflush(stderr);
    }

    g_trialId = trialId;
    Simulator::Cancel(g_devTimer);
    g_devDone = false;
    g_devOk = false;
    g_devRetries = 0;
    g_devAppTx = 0;
    g_macTx = 0;
    g_macTxAll = 0;
    g_devExpected = 0;
    g_fogCur = 0xFF;
    g_fogGotCount = 0;
    g_devStart = Simulator::Now();

    double t0 = g_scheme->msgs[0].tOps;
    g_devExpected = 1;
    g_devGot.assign(NumFrags(g_scheme->msgs[1].bytes), false);
    g_devGotCount = 0;
    Simulator::Schedule(Seconds(t0), &DevSendCurrent);
    Simulator::Schedule(Seconds(g_gap * 0.9), &DevFail);
}

// ---------------------------------------------------------------------------
// 拓扑搭建
// ---------------------------------------------------------------------------
static Ptr<LrWpanNetDevice>
MakeDev(const char* addr, Ptr<SingleModelSpectrumChannel> ch, double y, Ptr<Node> node)
{
    Ptr<LrWpanNetDevice> d = CreateObject<LrWpanNetDevice>();
    d->SetAddress(Mac16Address(addr));
    d->SetChannel(ch);
    node->AddDevice(d);

    Ptr<ConstantPositionMobilityModel> mob = CreateObject<ConstantPositionMobilityModel>();
    mob->SetPosition(Vector(0, y, 0));
    d->GetPhy()->SetMobility(mob);

    // 必须显式设置 PHY 页与信道：m_noise / m_signal 只在
    // PlmeSetAttributeRequest(phyCurrentPage/phyCurrentChannel) 里创建。
    LrWpanPhyPibAttributes pibAttr{};
    pibAttr.phyCurrentPage = 0;
    d->GetPhy()->PlmeSetAttributeRequest(LrWpanPibAttributeIdentifier::phyCurrentPage, &pibAttr);
    pibAttr.phyCurrentChannel = 11;
    d->GetPhy()->PlmeSetAttributeRequest(LrWpanPibAttributeIdentifier::phyCurrentChannel,
                                         &pibAttr);

    d->GetMac()->TraceConnectWithoutContext("MacTx", MakeCallback(&OnMacTxAll));
    g_allDevs.push_back(d);
    return d;
}

static Ptr<SingleModelSpectrumChannel>
MakeChannel()
{
    Ptr<SingleModelSpectrumChannel> ch = CreateObject<SingleModelSpectrumChannel>();
    // 所有信道共用同一个丢包模型实例 → 状态机跨跳共享，与 sim.py 一致
    ch->AddPropagationLossModel(g_loss);
    Ptr<ConstantSpeedPropagationDelayModel> delay =
        CreateObject<ConstantSpeedPropagationDelayModel>();
    ch->SetPropagationDelayModel(delay);
    return ch;
}

int
main(int argc, char* argv[])
{
    uint32_t trials = 200;
    uint32_t seed = 1;
    double gap = 60.0;
    std::string outPath = "ake_ext.csv";
    std::string losses = "clean,p01,p05,p10,p20,burst";

    CommandLine cmd(__FILE__);
    cmd.AddValue("trials", "每个组合的试验次数", trials);
    cmd.AddValue("seed", "随机种子", seed);
    cmd.AddValue("gap", "相邻试验的仿真时间间隔（秒）", gap);
    cmd.AddValue("out", "输出 CSV 路径", outPath);
    cmd.AddValue("rto", "应用层 RTO（秒）", g_rto);
    cmd.AddValue("backoff", "RTO 退避倍数", g_backoff);
    cmd.AddValue("maxRetries", "应用层最大重传次数", g_maxRetries);
    cmd.AddValue("hops", "跳数：1 或 3", g_hops);
    cmd.AddValue("losses", "逗号分隔的丢包档位", losses);
    cmd.Parse(argc, argv);

    if (g_hops != 1 && g_hops != 3)
    {
        std::fprintf(stderr, "hops must be 1 or 3, got %u\n", g_hops);
        return 1;
    }

    // 解析要跑的丢包档位
    std::vector<uint32_t> lossIdx;
    {
        size_t pos = 0;
        while (pos < losses.size())
        {
            size_t comma = losses.find(',', pos);
            std::string one = losses.substr(pos, comma == std::string::npos ? std::string::npos
                                                                            : comma - pos);
            bool found = false;
            for (uint32_t i = 0; i < g_lossCfg.size(); ++i)
            {
                if (g_lossCfg[i].name == one)
                {
                    lossIdx.push_back(i);
                    found = true;
                    break;
                }
            }
            if (!found)
            {
                std::fprintf(stderr, "unknown loss level: %s\n", one.c_str());
                return 1;
            }
            if (comma == std::string::npos)
            {
                break;
            }
            pos = comma + 1;
        }
    }

    g_gap = gap;
    RngSeedManager::SetSeed(seed);
    RngSeedManager::SetRun(1);
    signal(SIGSEGV, SegvHandler);

    g_out = std::fopen(outPath.c_str(), "w");
    if (!g_out)
    {
        std::fprintf(stderr, "cannot open %s\n", outPath.c_str());
        return 1;
    }
    std::fprintf(g_out, "scheme,loss,hops,mac_retries,trial,ok,duration_s,app_tx,mac_tx,mac_tx_all\n");

    g_loss = CreateObject<DropLossModel>();

    Ptr<Node> nDev = CreateObject<Node>();
    Ptr<Node> nFog = CreateObject<Node>();

    if (g_hops == 1)
    {
        Ptr<SingleModelSpectrumChannel> ch1 = MakeChannel();
        g_dev = MakeDev("00:01", ch1, 0, nDev);
        g_fog = MakeDev("00:02", ch1, 10, nFog);
        g_devNextHop = Mac16Address("00:02");
        g_fogNextHop = Mac16Address("00:01");
    }
    else
    {
        Ptr<Node> nR1 = CreateObject<Node>();
        Ptr<Node> nR2 = CreateObject<Node>();

        Ptr<SingleModelSpectrumChannel> ch1 = MakeChannel();
        Ptr<SingleModelSpectrumChannel> ch2 = MakeChannel();
        Ptr<SingleModelSpectrumChannel> ch3 = MakeChannel();

        g_dev = MakeDev("00:01", ch1, 0, nDev);
        Ptr<LrWpanNetDevice> r1a = MakeDev("00:02", ch1, 10, nR1);
        Ptr<LrWpanNetDevice> r1b = MakeDev("00:03", ch2, 10, nR1);
        Ptr<LrWpanNetDevice> r2a = MakeDev("00:04", ch2, 20, nR2);
        Ptr<LrWpanNetDevice> r2b = MakeDev("00:05", ch3, 20, nR2);
        g_fog = MakeDev("00:06", ch3, 30, nFog);

        // 上行：dev -> r1a -> r1b -> r2a -> r2b -> fog
        // 下行：fog -> r2b -> r2a -> r1b -> r1a -> dev
        g_devNextHop = Mac16Address("00:02");
        g_fogNextHop = Mac16Address("00:05");

        g_relays.push_back({r1a, r1b, Mac16Address("00:04")}); // r1a 收 → r1b 发给 r2a
        g_relays.push_back({r2a, r2b, Mac16Address("00:06")}); // r2a 收 → r2b 发给 fog
        g_relays.push_back({r2b, r2a, Mac16Address("00:03")}); // r2b 收 → r2a 发给 r1b
        g_relays.push_back({r1b, r1a, Mac16Address("00:01")}); // r1b 收 → r1a 发给 dev

        for (uint32_t i = 0; i < g_relays.size(); ++i)
        {
            g_relays[i].in->GetMac()->SetMcpsDataIndicationCallback(
                MakeBoundCallback(&RelayRx, static_cast<int>(i)));
        }
    }

    // 注意：LrWpanNetDevice::McpsDataIndication 用 4 参数调用 m_receiveCallback，
    // 而 SetReceiveCallback 存的是 6 参数回调，赋值后变成空回调一调即崩。
    // 所以直接挂 MAC 层的 McpsDataIndicationCallback（官方 lr-wpan 示例的用法）。
    g_dev->GetMac()->SetMcpsDataIndicationCallback(MakeCallback(&DevRx));
    g_fog->GetMac()->SetMcpsDataIndicationCallback(MakeCallback(&FogRx));
    // 设备侧 MacTx 单独再挂一次，用于保持与原版 lr-wpan-ake.cc 相同的 mac_tx 语义
    g_dev->GetMac()->TraceConnectWithoutContext("MacTx", MakeCallback(&OnMacTxDev));

    g_schemes = BuildSchemes();
    std::vector<uint32_t> macRetryCfg = {0, 3};

    double t = 0.0;
    for (uint32_t si = 0; si < g_schemes.size(); ++si)
    {
        for (uint32_t li : lossIdx)
        {
            for (uint32_t mr : macRetryCfg)
            {
                for (uint32_t k = 0; k < trials; ++k)
                {
                    Simulator::Schedule(Seconds(t), &RunTrial, k, si, li, mr);
                    t += gap;
                }
            }
        }
    }

    Simulator::Run();
    Simulator::Destroy();
    std::fclose(g_out);
    std::fprintf(stderr, "done, %s (hops=%u)\n", outPath.c_str(), g_hops);
    return 0;
}
