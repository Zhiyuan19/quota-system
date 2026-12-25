"""设备类型自动分类器"""
import re

# (关键词列表, 设备类型 key, 等级)
EQUIPMENT_CLASSIFIERS = [
    (
        [
            "超节点", "GPU", "NPU", "智算", "大模型", "训练", "推理",
            "加速卡", "AI服务器", "AI 服务器", "算力服务器",
            "昇腾", "Ascend", "H100", "A100", "H800", "A800", "V100", "T4",
            "图形处理器", "深度学习", "推理卡", "训练卡", "智算服务器",
            # ── 国内主流 GPU/AI 服务器型号系列（只认型号，不认裸品牌，避免误判同品牌其他设备） ──
            # 浪潮(元脑): NF5688G7 / NF5468M6 / NF5488 / NF5288
            "元脑", "NF5688", "NF5468", "NF5488", "NF5288",
            # 华为: Atlas 800/900 (昇腾)
            "Atlas", "910B", "910C",
            # 新华三: UniServer R5500 G5/G6 (8-GPU 旗舰)
            "R5500",
            # 中科曙光: X785 / X740 / X640 / 硅立方 (AI训练)
            "X785", "X740", "X640", "硅立方",
            # 超聚变: FusionServer G8600
            "G8600",
            # 联想: ThinkSystem SR675 V3 / 宁畅: Nettrix X660
            "SR675", "X660",
            # 阿里云: ECS GPU 实例 (gn7/A100, gn8is/L20, gn6/V100) / 神龙 / 灵骏智算集群
            "gn7", "gn8", "gn6", "ebmgn", "神龙", "灵骏",
            # 阿里平头哥: A910E (AI加速卡, 阿里云AI Stack/APG算力服务器)
            "A910E",
            # ── 国产 AI 加速卡/芯片 ──
            "寒武纪", "思元", "昆仑芯", "沐曦", "天数智芯", "摩尔线程", "壁仞", "深算",
        ],
        "server",
        "high",
    ),
    # 其余含"服务器"字眼的设备 → 默认低端服务器（特例：分流器也算低端服务器）
    (["服务器", "分流器"], "server", "low"),
    (["交换机板卡", "板卡"], "switch_card", ""),
    (["服务器板卡"], "server_card", ""),
    (["Spine", "CE16808", "核心交换机", "CE168", "CE88", "CE68"], "switch", "high"),
    (["防火墙", "IPS", "抗D", "DDOS", "安全设备", "深信服", "山石"], "security", "mid"),
    (["交换机", "S6850", "S6805", "S5552", "S5560", "S6520", "S5720", "S1850", "S5130", "S5024"], "switch", "low"),
    (["路由器板卡"], "router_card", ""),
    (["路由器", "Router", "STN", "DC-Leaf", "MSR", "NetEngine", "NE20", "AR"], "router", "mid"),
    (["分光器", "分路器", "光分路器", "Splitter"], "optical_splitter", ""),
    (["光保护器", "OLP", "光线路保护"], "optical_protector", ""),
    (["光模块", "SFP", "SFP+", "QSFP", "光收发"], "optical_module", ""),
    (["磁盘阵列", "存储", "磁盘"], "storage", ""),  # 存储不区分等级
    (["配电单元", "PDU", "空开", "电源分配", "列头柜", "UPS", "开关电源", "直流配电"], "pdu", ""),
    (["无源机柜", "综合架", "机架", "机柜", "ODF", "配线架", "光纤配线架", "光纤终端盒"], "cabinet", ""),
    (["理线器", "集线器"], "cable_mgmt", ""),
]


# 「XX节点」类：硬件本体是服务器，安全/管控能力是软件给的
# （云盾-Web应用防火墙节点、云盾-堡垒机节点、PaaS 管控节点…）。
# 但「硬件防火墙」这种硬件本体就是安全设备的除外。
_NODE_RE = re.compile(r"节点|node", re.I)
_HARDWARE_SECURITY_RE = re.compile(
    r"硬件防火墙|防火墙设备|物理防火墙|防火墙机|抗D设备|抗DDoS设备|IPS设备|"
    r"入侵防御设备|安全网关设备", re.I)
_SAFETY_WORD_RE = re.compile(
    r"防火墙|安全|堡垒机|IPS|IDS|抗D|DDoS|审计|漏扫|漏洞|态势|流量安全|云盾|WAF", re.I)
# 存储类例外：磁盘阵列/存储节点有专门的「安装调试磁盘阵列」定额，不按通用服务器算
_STORAGE_WORD_RE = re.compile(r"磁盘阵列|存储|磁盘", re.I)
# 「物理机 / 裸金属」= 裸金属服务器，硬件就是服务器本体
_BARE_METAL_RE = re.compile(r"物理机|裸金属|bare\s*metal", re.I)
# 云上虚拟网元（VPC / DNS / 数据库 / SLB）：落地仍是服务器，按服务器算
_CLOUD_VM_RE = re.compile(r"vpc|dns|数据库|oracle|slb|虚拟网元", re.I)
# 光模块/光收发：物理本体就是光器件。型号里常带 AI 芯片名
# （「910C 400G光模块」），不能因为型号就判成 GPU 服务器
_OPTICAL_MODULE_RE = re.compile(r"光模块|光收发|sfp|qsfp", re.I)
# 网络设备/板卡：名字里带这些就不是「裸金属服务器」，
# 哪怕写着「（裸金属）」——「25G交换机（裸金属）」是一台交换机
_NETWORK_DEVICE_RE = re.compile(r"交换机|路由器|板卡|分光器|分路器|光模块|光收发", re.I)
# 「服务器」只是定语，本体是后面那台网络设备：
# 「服务器接入交换机」「服务器带外汇聚交换机(OSW)」「服务器管理路由器」都算网络设备。
# 注意「服务器板卡」有专门定额（server_card），不在这里处理，交给最长关键词规则。
_SERVER_AS_MODIFIER_RE = re.compile(
    r"服务器(?=[^\n]{0,12}?(?:交换机|路由器|光模块|光收发|分光器|分路器))", re.I)
# 软件/授权/运维服务不是硬件。口径与 generate_budget._NON_HARDWARE_RE 一致：
# 设备费照列，但**不识别设备类型、不计工程量、没有定额台班**。
# 否则「云平台及智算集群软件(含软集、云平台运维运营)」会因「智算」被判成 GPU 服务器。
_NON_HARDWARE_RE = re.compile(
    r"软件|软集|授权|许可|License|运维运营|服务费|订阅|维保", re.I)


def _keyword_classify(name: str) -> tuple[str, str] | None:
    """只跑关键词表的最长匹配，不套任何硬规则（供定语剥离后复用）。"""
    low = str(name).lower()
    best: tuple[str, str] | None = None
    best_len = 0
    for keywords, eq_type, grade in EQUIPMENT_CLASSIFIERS:
        for kw in keywords:
            k = str(kw).lower()
            if k and k in low and len(k) > best_len:
                best, best_len = (eq_type, grade), len(k)
    return best


def initial_classify(name: str) -> tuple[str, str] | None:
    """根据设备名称进行初始分类，返回 (equipment_type, grade)。

    以「命中的关键词最长」为准，而不是列表先后 —— 否则「服务器板卡」会被前面的
    「板卡」抢成交换机板卡。调整规则表顺序不再影响结果。

    关键词之上还有四层硬规则（用户 2026-11-13 口径）：
    1. **光模块就是光模块**：型号里带 AI 芯片名（「910C 400G光模块」）也不能判成服务器；
    2. **硬件本体优先**：命中「硬件防火墙/抗D设备/IPS设备」或「磁盘阵列/存储」的，
       按关键词走，不套「节点=服务器」；
    3. **「服务器」作定语时不算服务器**：「服务器接入交换机」本体是交换机。
       GPU 超节点（「384光互连超节点（48台服务器+灵衢交换机）」）自带 high 等级，
       不受这条影响；
    4. **「节点 / 物理机·裸金属 / 云虚拟网元」默认是服务器** —— 云盾-Web应用防火墙节点、
       PaaS 管控节点、LVS节点、专有网络VPC、国产oracle数据库 都是通用服务器 + 软件能力；
       但**网络设备除外**（「25G交换机（裸金属）」是交换机），且自带等级的沿用
       关键词等级（「超节点」→ server/high）。
    """
    if not name:
        return None
    low = str(name).lower()

    # ⓪ 软件 / 授权 / 运维服务：设备费照列，但不识别设备类型、不计工程量。
    #    必须排在 GPU 关键词之前 —— 名字里带「智算」的软件不是 GPU 服务器。
    if _NON_HARDWARE_RE.search(low):
        return ("", "")

    best = _keyword_classify(low)

    # ① 光模块/光收发：物理本体就是光器件
    if _OPTICAL_MODULE_RE.search(low):
        return ("optical_module", "")

    # ② 硬件本体就是安全设备/存储设备 → 按关键词，不套「节点=服务器」
    if _HARDWARE_SECURITY_RE.search(low) or _STORAGE_WORD_RE.search(low):
        return best

    # ③ 「服务器」只是定语，后面那台网络设备才是本体。
    #    只纠正被「服务器」二字抢成 server/low 的行；GPU 超节点（server/high）跳过。
    if (best and best[0] == "server" and best[1] != "high"
            and _SERVER_AS_MODIFIER_RE.search(low)):
        stripped = _SERVER_AS_MODIFIER_RE.sub("", low, count=1)
        net = _keyword_classify(stripped)
        if net and net[0] != "server":
            return net

    # ④ 节点 / 裸金属 / 云虚拟网元 → 服务器（网络设备除外）
    if (_NODE_RE.search(low) or _BARE_METAL_RE.search(low) or _CLOUD_VM_RE.search(low)) \
            and not _NETWORK_DEVICE_RE.search(low):
        if best and best[0] == "server" and best[1]:
            return best          # 「超节点」这类自带等级的，沿用关键词等级（GPU → high）
        return ("server", "mid")

    return best
