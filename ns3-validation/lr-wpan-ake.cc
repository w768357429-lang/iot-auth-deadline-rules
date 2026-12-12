/*
 * lr-wpan-ake.cc — ns-3.37 包级对照实验
 *
 * 目的：检验自建解析仿真器对"轻量认证/密钥协商握手完成时间"的建模。
 * 重点核对四项：
 *   (1) 干净链路下的握手完成时间（检验空中时间模型）
 *   (2) 丢包下的尾部时延与重传层级（MAC 层重传 vs 应用层 RTO）
 *   (3) 大消息分片在有损链路上的失败率
 *   (4) 同一方案在不同重传层级下的可行性翻转
 *
 * 拓扑：设备(00:01) -- 雾节点(00:02)，单跳 802.15.4，250 kbps。
 * 丢包：自定义 RandomDropLossModel，按概率把接收功率压到灵敏度以下，
 *       使 PHY 丢弃该帧（等价于每帧每方向独立丢包）。
 * 重传：macRetries>0 时用 MAC 层逐帧 ACK 重传；
 *       macRetries=0 时关闭 MAC 重传，只剩应用层 RTO（对应自建仿真器）。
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
// 帧与分片
// ---------------------------------------------------------------------------
// LrWpanNetDevice::GetMtu() = 114（127 B PSDU 减去 MAC 头与 FCS，无安全字段）
static const uint32_t FRAME_PAYLOAD = 114;
// 应用层分片头：[msgIdx, fragIdx, nFrags]
static const uint32_t HDR = 3;
static const uint32_t FRAG_PAYLOAD = FRAME_PAYLOAD - HDR; // 111

static uint32_t
NumFrags(uint32_t bytes)
{
    return (bytes + FRAG_PAYLOAD - 1) / FRAG_PAYLOAD;
}

// ---------------------------------------------------------------------------
// 随机丢包传播损耗模型
// ---------------------------------------------------------------------------
class RandomDropLossModel : public PropagationLossModel
{
  public:
    static TypeId GetTypeId()
    {
        static TypeId tid = TypeId("RandomDropLossModel")
                                .SetParent<PropagationLossModel>()
                                .SetGroupName("Propagation")
                                .AddConstructor<RandomDropLossModel>();
        return tid;
    }

    void SetDropRate(double p)
    {
        m_p = p;
    }

  private:
    double DoCalcRxPower(double txPowerDbm, Ptr<MobilityModel> a, Ptr<MobilityModel> b) const override
    {
        static bool first = true;
        if (first)
        {
            first = false;
        }
        // 每次传输调用一次，等价于每帧每方向独立丢包
        if (m_rv->GetValue() < m_p)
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

    double m_p{0.0};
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
    double tOps; // 设备侧密码学时间（秒）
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
// 全局状态（单设备/单雾节点，串行跑多次试验）
// ---------------------------------------------------------------------------
static Ptr<LrWpanNetDevice> g_dev;
static Ptr<LrWpanNetDevice> g_fog;
static Ptr<RandomDropLossModel> g_loss;

static const SchemeDef* g_scheme = nullptr;
static double g_rto = 0.2;
static double g_backoff = 2.0;
static uint32_t g_maxRetries = 5;

// 设备侧
static uint32_t g_devExpected = 0;   // 设备当前等待接收的消息下标
static uint32_t g_devRetries = 0;
static EventId g_devTimer;
static std::vector<bool> g_devGot;
static uint32_t g_devGotCount = 0;
static Time g_devStart;
static uint32_t g_devAppTx = 0;      // 应用层发送次数（含重传）
static uint32_t g_devMacTx = 0;      // MAC 层发送次数（含 MAC 重传）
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
        if (f == 0)
        {
        }
        from->Send(p, dst, 0);
    }
}

static void
DevFinish()
{
    g_devDone = true;
    g_devOk = true;
    Simulator::Cancel(g_devTimer);
    double dur = (Simulator::Now() - g_devStart).GetSeconds();
    std::fprintf(g_out,
                 "%s,%s,%u,%u,%d,%.6f,%u,%u\n",
                 g_scheme->name.c_str(),
                 g_lossName.c_str(),
                 g_macRetries,
                 g_trialId,
                 1,
                 dur,
                 g_devAppTx,
                 g_devMacTx);
}

static void
DevFail()
{
    if (g_devDone)
    {
        return; // 兜底超时与正常结束竞争时只写一行
    }
    g_devDone = true;
    g_devOk = false;
    Simulator::Cancel(g_devTimer);
    std::fprintf(g_out,
                 "%s,%s,%u,%u,%d,%.6f,%u,%u\n",
                 g_scheme->name.c_str(),
                 g_lossName.c_str(),
                 g_macRetries,
                 g_trialId,
                 0,
                 -1.0,
                 g_devAppTx,
                 g_devMacTx);
}

static void
DevSendCurrent()
{
    // 设备当前要发的是下标 g_devExpected-1（偶数下标，dev->fog）
    uint32_t idx = g_devExpected - 1;
    SendMsg(g_dev, Mac16Address("00:02"), idx);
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
        return; // 迟到的重复帧，忽略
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
        // 设备侧处理该消息的密码学代价
        double tOps = g_scheme->msgs[msgIdx].tOps;
        g_devExpected++;
        if (g_devExpected >= g_scheme->msgs.size())
        {
            Simulator::Schedule(Seconds(tOps), &DevFinish);
            return;
        }
        // 下一条是设备发送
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
        // 雾节点密码学代价可忽略，立即回下一条
        g_fogCur = 0xFF;
        SendMsg(g_fog, Mac16Address("00:01"), msgIdx + 1);
    }
}

static void
OnMacTx(Ptr<const Packet> p)
{
    g_devMacTx++;
}

// ---------------------------------------------------------------------------
static std::vector<SchemeDef> g_schemes;
static double g_gap = 60.0; // 相邻试验的仿真时间间隔
static const char* g_lossNames[] = {"clean", "p01", "p05", "p10", "p20"};
static double g_lossRates[] = {0.0, 0.01, 0.05, 0.10, 0.20};
static const uint32_t g_nLoss = 5;

static void
RunTrial(uint32_t trialId, uint32_t schemeIdx, uint32_t lossIdx, uint32_t macRetries)
{
    // 配置必须在这里设置：调度循环在 Simulator::Run() 之前就结束了，
    // 靠全局变量传配置会让所有试验都用最后一个组合的参数。
    g_scheme = &g_schemes[schemeIdx];
    g_lossName = g_lossNames[lossIdx];
    g_macRetries = macRetries;
    g_loss->SetDropRate(g_lossRates[lossIdx]);
    g_dev->GetMac()->SetMacMaxFrameRetries(static_cast<uint8_t>(macRetries));
    g_fog->GetMac()->SetMacMaxFrameRetries(static_cast<uint8_t>(macRetries));

    if (trialId == 0)
    {
        std::fprintf(stderr,
                     "[combo] %s %s mac=%u\n",
                     g_scheme->name.c_str(),
                     g_lossName.c_str(),
                     macRetries);
        std::fflush(stderr);
    }

    g_trialId = trialId;
    Simulator::Cancel(g_devTimer); // 清掉上一轮可能残留的定时器
    g_devDone = false;
    g_devOk = false;
    g_devRetries = 0;
    g_devAppTx = 0;
    g_devMacTx = 0;
    g_devExpected = 0;
    g_fogCur = 0xFF;
    g_fogGotCount = 0;
    g_devStart = Simulator::Now();

    // 首条消息由设备发送：先付密码学代价
    double t0 = g_scheme->msgs[0].tOps;
    g_devExpected = 1;
    g_devGot.assign(NumFrags(g_scheme->msgs[1].bytes), false);
    g_devGotCount = 0;
    Simulator::Schedule(Seconds(t0), &DevSendCurrent);
    // 兜底：若本轮在 gap 之内没结束（例如分片重传链过长），记为失败，
    // 保证每个 (scheme, loss, macRetries, trial) 恰好写一行。
    Simulator::Schedule(Seconds(g_gap * 0.9), &DevFail);
}

int
main(int argc, char* argv[])
{
    uint32_t trials = 200;
    uint32_t seed = 1;
    double gap = 60.0;
    std::string outPath = "ake.csv";

    CommandLine cmd(__FILE__);
    cmd.AddValue("trials", "每个组合的试验次数", trials);
    cmd.AddValue("seed", "随机种子", seed);
    cmd.AddValue("gap", "相邻试验的仿真时间间隔（秒）", gap);
    cmd.AddValue("out", "输出 CSV 路径", outPath);
    cmd.AddValue("rto", "应用层 RTO（秒）", g_rto);
    cmd.AddValue("backoff", "RTO 退避倍数", g_backoff);
    cmd.AddValue("maxRetries", "应用层最大重传次数", g_maxRetries);
    cmd.Parse(argc, argv);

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
    std::fprintf(g_out, "scheme,loss,mac_retries,trial,ok,duration_s,app_tx,mac_tx\n");

    // 拓扑
    Ptr<Node> n0 = CreateObject<Node>();
    Ptr<Node> n1 = CreateObject<Node>();
    g_dev = CreateObject<LrWpanNetDevice>();
    g_fog = CreateObject<LrWpanNetDevice>();
    g_dev->SetAddress(Mac16Address("00:01"));
    g_fog->SetAddress(Mac16Address("00:02"));

    Ptr<SingleModelSpectrumChannel> channel = CreateObject<SingleModelSpectrumChannel>();
    g_loss = CreateObject<RandomDropLossModel>();
    channel->AddPropagationLossModel(g_loss);
    Ptr<ConstantSpeedPropagationDelayModel> delayModel =
        CreateObject<ConstantSpeedPropagationDelayModel>();
    channel->SetPropagationDelayModel(delayModel);
    g_dev->SetChannel(channel);
    g_fog->SetChannel(channel);
    n0->AddDevice(g_dev);
    n1->AddDevice(g_fog);

    Ptr<ConstantPositionMobilityModel> mob0 = CreateObject<ConstantPositionMobilityModel>();
    mob0->SetPosition(Vector(0, 0, 0));
    g_dev->GetPhy()->SetMobility(mob0);
    Ptr<ConstantPositionMobilityModel> mob1 = CreateObject<ConstantPositionMobilityModel>();
    mob1->SetPosition(Vector(0, 10, 0));
    g_fog->GetPhy()->SetMobility(mob1);

    // 必须显式设置 PHY 页与信道：m_noise / m_signal 只在
    // PlmeSetAttributeRequest(phyCurrentPage/phyCurrentChannel) 里创建，
    // 不设置的话 StartRx 里解引用 m_noise 会崩。
    auto initPhy = [](Ptr<LrWpanPhy> phy) {
        LrWpanPhyPibAttributes pibAttr{};
        pibAttr.phyCurrentPage = 0;     // O-QPSK 2450 MHz
        phy->PlmeSetAttributeRequest(LrWpanPibAttributeIdentifier::phyCurrentPage, &pibAttr);
        pibAttr.phyCurrentChannel = 11; // 2.4 GHz 第 11 信道
        phy->PlmeSetAttributeRequest(LrWpanPibAttributeIdentifier::phyCurrentChannel, &pibAttr);
    };
    initPhy(g_dev->GetPhy());
    initPhy(g_fog->GetPhy());

    // 注意：LrWpanNetDevice::McpsDataIndication 用 4 参数调用 m_receiveCallback，
    // 而 SetReceiveCallback 存的是 6 参数回调，赋值后变成空回调一调即崩。
    // 所以直接挂 MAC 层的 McpsDataIndicationCallback（官方 lr-wpan 示例的用法）。
    g_dev->GetMac()->SetMcpsDataIndicationCallback(MakeCallback(&DevRx));
    g_fog->GetMac()->SetMcpsDataIndicationCallback(MakeCallback(&FogRx));
    g_dev->GetMac()->TraceConnectWithoutContext("MacTx", MakeCallback(&OnMacTx));

    g_schemes = BuildSchemes();
    struct LossCfg
    {
        const char* name;
        double p;
    };
    std::vector<uint32_t> macRetryCfg = {0, 3};

    double t = 0.0;
    for (uint32_t si = 0; si < g_schemes.size(); ++si)
    {
        for (uint32_t li = 0; li < g_nLoss; ++li)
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
    std::fprintf(stderr, "done, %s\n", outPath.c_str());
    return 0;
}
