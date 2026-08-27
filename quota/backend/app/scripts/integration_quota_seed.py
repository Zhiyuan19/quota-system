"""
集成工日定额种子数据 + 导入函数

依据《附件八 6.3实施阶段》与《附件八 收尾阶段》整理。

字段对齐 models/__init__.py 中 IntegrationWorkQuota 模型：
    stage / category / item_name / grade / unit / work_item / base_days /
    attr_new / attr_reloc / attr_expand / attr_online / rule_notes / source_doc

约定：
- attr_new: 属性=新增 系数（硬件类固定 1.0，软件类固定 1.0，其余记录按需）
- attr_reloc: 属性=利旧搬迁 系数（硬件类固定 1.0，搬迁按新增计；无则 None）
- attr_expand / attr_online: 无该属性则 None（不放该键）。
- base_days 为人员人日；动态值（如分布式集群多节点）以文字公式写入 rule_notes。
"""


# ─── 硬件设备类 (stage=实施, category=硬件设备类) ─────────────────────────────
# work_item = 档次+设备名；unit=台；attr_new=1.0；attr_reloc=1.0（利旧搬迁按新增计）
_HW_DOC = "附件八 6.3实施阶段"


def _hw(item_name, tiers, expand, online=None, grade_key=None, unit="台", display=None):
    """硬件设备记录生成器。

    tiers: list[(grade, base_days)]；grade 为空串表示该设备不分档。
    grade_key: 可选的“档次前缀”，默认用 grade 本身；用于光电转换设备等 subtypes。
    display: 可选的展示名；当提供时 work_item = grade+display（如 '高端服务器'），
             item_name 仍保留原始设备名（如 'PC Server'）用于匹配。
    """
    records = []
    for grade, base_days in tiers:
        if grade_key:
            witem = f"{grade}{item_name}"
            g = grade
        elif display:
            g = grade or ""
            witem = f"{g}{display}" if g else display
        else:
            g = grade or ""
            witem = f"{g}{item_name}" if g else item_name
        rec = {
            "stage": "实施",
            "category": "硬件设备类",
            "item_name": item_name,
            "grade": g,
            "unit": unit,
            "work_item": witem,
            "base_days": base_days,
            "attr_new": 1.0,
            "attr_reloc": 1.0,
            "source_doc": _HW_DOC,
        }
        if expand is not None:
            rec["attr_expand"] = expand
        if online is not None:
            rec["attr_online"] = online
        records.append(rec)
    return records


_HW_RECORDS = []
_HW_RECORDS += _hw("PC Server", [("高端", 8), ("中端", 5), ("低端", 2.5)], expand=0.5, online=0.1, display="服务器")
_HW_RECORDS += _hw("网络交换机", [("高端", 20), ("中端", 5), ("低端", 2)], expand=0.3, online=0.1)
_HW_RECORDS += _hw("路由器", [("高档", 24), ("中档A", 16), ("中档B", 7), ("低档", 2)], expand=0.3, online=0.1)
_HW_RECORDS += _hw("安全类设备", [("高档", 8), ("中档", 6), ("低档", 4)], expand=0.5, online=0.3)
_HW_RECORDS += _hw("4-7层网络交换机", [("高端", 16), ("中端", 8), ("低端", 4)], expand=0.5, online=0.3)
_HW_RECORDS += _hw("磁盘阵列", [("高档", 12), ("中档", 8), ("低档", 6)], expand=0.5)
_HW_RECORDS += _hw("SAN交换机", [("高档", 8), ("中档", 4), ("低档", 2)], expand=0.5, online=0.3)
# 以下设备不分档（grade 空）
_HW_RECORDS += _hw("网络OLT", [("", 0.2)], expand=0.5)
_HW_RECORDS += _hw("KVM设备", [("", 1)], expand=0.5)
_HW_RECORDS += _hw("光电转换设备", [("插卡式", 4), ("盒式", 1)], expand=0.5)
_HW_RECORDS += _hw("电脑终端", [("", 1)], expand=0.5)
_HW_RECORDS += _hw("其它设备", [("", 5)], expand=0.5)


# ─── 通用软件类 (stage=实施, category=通用软件类) ─────────────────────────────
# 每条记录: item_name=工作名称, work_item=步骤, base_days=该步人日, unit 见表；attr_new=1.0，其余 None
_SW_DOC = "附件八 6.3实施阶段"


def _sw(item_name, steps, unit="套"):
    """steps: list[(步骤名, base_days)]，全部同 unit"""
    return [
        {
            "stage": "实施",
            "category": "通用软件类",
            "item_name": item_name,
            "grade": "",
            "unit": unit,
            "work_item": step,
            "base_days": days,
            "attr_new": 1.0,
            "source_doc": _SW_DOC,
        }
        for step, days in steps
    ]


_SW_RECORDS = []
# 云平台系统：前 4 步以“台”为单位，后 2 步以“套”为单位
_SW_RECORDS += _sw("云平台系统", [
    ("操作系统安装", 1), ("补丁安装", 1), ("系统及网络配置", 2), ("管理平台纳管", 1),
], unit="台")
_SW_RECORDS += _sw("云平台系统", [
    ("虚拟化管理平台部署及配置", 10), ("云管平台对接", 10),
], unit="套")
_SW_RECORDS += _sw("linux操作系统", [
    ("操作系统安装", 1), ("补丁安装", 1), ("系统配置", 2),
])
_SW_RECORDS += _sw("Windows操作系统", [
    ("操作系统安装", 0.5), ("补丁安装", 0.5), ("IP地址配置", 1),
])
# 高级数据库按操作系统分 unix / windows 两档
_SW_RECORDS += [
    {
        "stage": "实施", "category": "通用软件类", "item_name": "高级数据库",
        "grade": "unix", "unit": "套", "work_item": step, "base_days": days,
        "attr_new": 1.0, "source_doc": _SW_DOC,
    }
    for step, days in [
        ("建设方案编写", 2), ("补丁准备", 1), ("安装", 2), ("补丁安装", 1),
        ("环境及参数配置", 2), ("数据使用测试", 2),
    ]
]
_SW_RECORDS += [
    {
        "stage": "实施", "category": "通用软件类", "item_name": "高级数据库",
        "grade": "windows", "unit": "套", "work_item": step, "base_days": days,
        "attr_new": 1.0, "source_doc": _SW_DOC,
    }
    for step, days in [
        ("建设方案编写", 1.5), ("安装", 1), ("环境及参数配置", 2), ("数据使用测试", 1.5),
    ]
]
_SW_RECORDS += _sw("一般数据库/分布式数据库", [
    ("安装", 1.5), ("配置", 1), ("测试", 1.5),
])
_SW_RECORDS += _sw("高级集群RAC", [
    ("调研分析", 3), ("安装环境设置", 2), ("卷管理软件安装设置", 3), ("集群安装", 2),
    ("相关资源添加设置", 2), ("集群联调", 3), ("集群测试", 2),
], unit="个")
_SW_RECORDS += _sw("中级集群HA", [
    ("调研", 2), ("安装环境设置", 2), ("卷管理软件安装设置", 2), ("集群安装", 1.5),
    ("相关资源添加设置", 2), ("集群联调", 2), ("集群测试", 1),
], unit="个")
# 分布式集群：多节点部署为动态人日（base_days 以公式写入 rule_notes）
_dist_cluster = _sw("分布式集群", [
    ("调研", 3), ("安装环境设置", 2), ("群集组件安装", 3), ("相关资源添加设置", 2),
    ("群集连调", 2), ("群集测试", 3), ("多节点部署", 0),
], unit="个")
for _rec in _dist_cluster:
    if _rec["work_item"] == "多节点部署":
        _rec["rule_notes"] = "多节点部署人日 = [集群节点数量-3]，每增加一个集群节点 +1"
_SW_RECORDS += _dist_cluster
_SW_RECORDS += _sw("中间件", [
    ("安装", 1), ("配置", 2), ("测试", 2),
])
_SW_RECORDS += _sw("杀毒软件", [
    ("安装及配置", 0.5),
])
_SW_RECORDS += _sw("备份软件", [
    ("安装", 1), ("调测", 3), ("策略配置", 4),
])
_SW_RECORDS += _sw("其他通用软件", [
    ("安装", 1), ("配置", 3), ("测试", 1),
])


# ─── 系统及数据管理类 (stage=实施, category=系统及数据管理类) ────────────────
_MGMT_DOC = "附件八 6.3实施阶段"


def _mgmt(item_name, steps, unit=""):
    return [
        {
            "stage": "实施",
            "category": "系统及数据管理类",
            "item_name": item_name,
            "grade": "",
            "unit": unit,
            "work_item": step,
            "base_days": days,
            "attr_new": 1.0,
            "source_doc": _MGMT_DOC,
        }
        for step, days in steps
    ]


_MGMT_RECORDS = []
_MGMT_RECORDS += _mgmt("系统备份", [
    ("备份需求分析", 2), ("制定备份计划", 3), ("备份工作实施", 3), ("备份检验", 2),
])
_MGMT_RECORDS += _mgmt("系统恢复", [
    ("恢复需求分析", 2), ("制定恢复计划", 3), ("恢复工作实施", 3), ("恢复工作检验", 2),
])
_MGMT_RECORDS += _mgmt("系统演练", [
    ("系统割接演练", 10), ("系统数据灾备演练", 20), ("系统恢复演练", 10),
])
_MGMT_RECORDS += _mgmt("数据割接", [
    ("导出", 6), ("校验", 8), ("转换", 6), ("导入", 6),
])
_MGMT_RECORDS += _mgmt("灾备", [
    ("备份调研分析", 10), ("备份方案编写", 6), ("备份方案审批修改", 9), ("数据备份", 10),
    ("备份检查", 6), ("数据恢复测试", 9),
])
# 网络割接：分层定义走 rule_notes
_net_cutover = _mgmt("网络割接", [
    ("出口层", 1.35), ("核心层", 0.6), ("汇聚层", 0.2),
    ("接入层上行", 0.07), ("接入层下行", 0.05), ("新型城域网HJSW_OLT链路", 0.9),
], unit="条")
_net_cutover[0]["rule_notes"] = "网络割接分层定义：出口层/核心层/汇聚层/接入层上行/接入层下行/新型城域网HJSW_OLT链路"
_MGMT_RECORDS += _net_cutover
_MGMT_RECORDS += _mgmt("新增局间链路集成调测", [("新增局间链路集成调测", 0.1)], unit="条")


# ─── 收尾阶段 (stage=收尾, category=收尾类) ──────────────────────────────────
_FIN_DOC = "附件八 收尾阶段"


def _fin(item_name, steps, unit="", base_days=0, rule_notes=""):
    if not steps:
        # 仅一条记录（资产安全防护工作等无步骤项）
        rec = [
            {
                "stage": "收尾",
                "category": "收尾类",
                "item_name": item_name,
                "grade": "",
                "unit": unit,
                "work_item": item_name,
                "base_days": base_days,
                "attr_new": 1.0,
                "source_doc": _FIN_DOC,
            }
        ]
        if rule_notes:
            rec[0]["rule_notes"] = rule_notes
        return rec
    return [
        {
            "stage": "收尾",
            "category": "收尾类",
            "item_name": item_name,
            "grade": "",
            "unit": unit,
            "work_item": step,
            "base_days": days,
            "attr_new": 1.0,
            "source_doc": _FIN_DOC,
        }
        for step, days in steps
    ]


_FIN_RECORDS = []
_FIN_RECORDS += _fin("系统验收", [
    ("验收文档", 5), ("资料录入", 5), ("系统试运行", 10), ("系统验收", 3),
])
_FIN_RECORDS += _fin("培训", [("培训", 2)], unit="", )
_FIN_RECORDS += _fin(
    "资产安全防护工作",
    [],
    rule_notes="涉及iSOC纳管/4A纳管/SOC纳管/日志审计纳管/基线核查/漏洞核查整改加固/配合风险评估",
)


# ─── 汇总 ─────────────────────────────────────────────────────────────────────
RECORDS = _HW_RECORDS + _SW_RECORDS + _MGMT_RECORDS + _FIN_RECORDS


async def import_integration_quota(db, force=False):
    """幂等把 RECORDS 插入 integration_work_quota 表。

    函数内部显式界定事务：成功 commit、异常 rollback，不外溢 pending
    脏状态到调用方会话（避免 autoflush 场景把无关变更一并提交）。

    返回统一为 dict {written, skipped}，三个分支：
    - 表已有数据且未指定 force：跳过，{written: 0, skipped: 表内已有条数}。
    - force=True：先清空该表再写入，{written: 本次写入条数, skipped: 0}。
    - 表为空首次写入：{written: 本次写入条数, skipped: 0}。
    """
    from sqlalchemy import delete, select, func
    from app.models import IntegrationWorkQuota

    cnt = await db.scalar(select(func.count()).select_from(IntegrationWorkQuota))
    if cnt and not force:
        return {"written": 0, "skipped": cnt}

    try:
        if force:
            await db.execute(delete(IntegrationWorkQuota))
        for r in RECORDS:
            db.add(IntegrationWorkQuota(**r))
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    return {"written": len(RECORDS), "skipped": 0}


if __name__ == "__main__":
    # 仅打印统计，不做入库
    from collections import Counter
    total = len(RECORDS)
    by_cat = Counter(r["category"] for r in RECORDS)
    by_stage = Counter(r["stage"] for r in RECORDS)
    print(f"RECORDS 总数: {total}")
    for cat, n in by_cat.items():
        print(f"  {cat}: {n} 条")
    print(f"按 stage: {dict(by_stage)}")
    print(f"样例: {RECORDS[0]}")
    print(f"抽查分布式集群多节点: {[r for r in RECORDS if r.get('work_item')=='多节点部署']}")
