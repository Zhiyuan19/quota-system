"""设备类型自动分类器"""

# (关键词列表, 设备类型 key, 等级)
EQUIPMENT_CLASSIFIERS = [
    (
        [
            "超节点", "GPU", "NPU", "智算", "大模型", "训练", "推理",
            "加速卡", "AI服务器", "AI 服务器", "算力服务器",
            "昇腾", "Ascend", "H100", "A100", "H800", "A800", "V100", "T4",
            "图形处理器", "深度学习", "推理卡", "训练卡", "智算服务器",
            # ── 国内主流 GPU/AI 服务器厂商与型号 ──
            # 浪潮(元脑): NF5688G7 / NF5468M6 / NF5488 / NF5288
            "浪潮", "Inspur", "元脑", "NF5688", "NF5468", "NF5488", "NF5288",
            # 华为: Atlas 800/900 (昇腾)
            "Atlas", "atlas800", "atlas900", "昇腾910", "910B", "910C",
            # 新华三: UniServer R5500 G5/G6
            "UniServer", "R5500", "R5300",
            # 中科曙光: X785 / X740 / X640 / 硅立方
            "曙光", "Sugon", "X785", "X740", "X640", "硅立方",
            # 超聚变: FusionServer G8600
            "超聚变", "xFusion", "G8600",
            # 联想 / 宁畅
            "ThinkSystem", "SR675", "Nettrix", "宁畅",
            # ── 国产 AI 加速卡/芯片 ──
            "寒武纪", "思元", "海光", "昆仑芯", "沐曦", "天数智芯", "摩尔线程", "壁仞", "昇腾310", "昇腾950",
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
    (["光保护器", "OLP", "光线路保护"], "optical_protector", ""),
    (["光模块", "SFP", "SFP+", "QSFP", "光收发"], "optical_module", ""),
    (["磁盘阵列", "存储", "磁盘"], "storage", "high"),
    (["配电单元", "PDU", "空开", "电源分配", "列头柜", "UPS", "开关电源", "直流配电"], "pdu", ""),
    (["无源机柜", "综合架", "机架", "机柜", "ODF", "配线架", "光纤配线架", "光纤终端盒"], "cabinet", ""),
    (["理线器", "集线器"], "cable_mgmt", ""),
]


def initial_classify(name: str) -> tuple[str, str] | None:
    """根据设备名称进行初始分类，返回 (equipment_type, grade)"""
    for keywords, eq_type, grade in EQUIPMENT_CLASSIFIERS:
        if any(kw.lower() in name.lower() for kw in keywords):
            return eq_type, grade
    return None
