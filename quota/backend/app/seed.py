"""数据库初始种子数据"""

import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import EquipmentMapping, MaterialMapping


# 安装工序链种子数据
# 结构: {设备类型: [{conditions, steps}]}
# conditions: JSON 匹配条件，如 {"grade": "high"}, {"commissioning_method": "厂家调测"}
# steps 中的 step_type: install=安装, commission=调测(服务器/路由器调测定额已含配合工日不打折)
SEED_INSTALL_CHAINS = {
    "server": [
        {"conditions": {"grade": "high"}, "steps": [
            {"quota_no": "TSY3-040", "suffix": "服务器安装", "unit": "台", "step_type": "install"},
            {"quota_no": "TSY3-043", "suffix": "服务器调测", "unit": "台", "step_type": "commission"},
        ]},
        {"conditions": {"grade": "mid"}, "steps": [
            {"quota_no": "TSY3-039", "suffix": "服务器安装", "unit": "台", "step_type": "install"},
            {"quota_no": "TSY3-042", "suffix": "服务器调测", "unit": "台", "step_type": "commission"},
        ]},
        {"conditions": {"grade": "low"}, "steps": [
            {"quota_no": "TSY3-038", "suffix": "服务器安装", "unit": "台", "step_type": "install"},
            {"quota_no": "TSY3-041", "suffix": "服务器调测", "unit": "台", "step_type": "commission"},
        ]},
    ],
    "switch": [
        {"conditions": {"grade": "high"}, "steps": [
            {"quota_no": "TSY3-032", "suffix": "高端交换机机箱安装", "unit": "台", "step_type": "install"},
            {"quota_no": "TSY3-033", "suffix": "高端交换机接口板安装", "unit": "块", "per_device": 4, "step_type": "install"},
            {"quota_no": "TSY3-035", "suffix": "高端交换机调测", "unit": "台", "step_type": "commission"},
        ]},
        {"conditions": {"grade": "mid"}, "steps": [
            {"quota_no": "TSY3-032", "suffix": "中端交换机机箱安装", "unit": "台", "step_type": "install"},
            {"quota_no": "TSY3-033", "suffix": "中端交换机接口板安装", "unit": "块", "per_device": 4, "step_type": "install"},
            {"quota_no": "TSY3-035", "suffix": "中端交换机调测", "unit": "台", "step_type": "commission"},
        ]},
        {"conditions": {"grade": "low"}, "steps": [
            {"quota_no": "TSY3-031", "suffix": "低端交换机安装", "unit": "台", "step_type": "install"},
            {"quota_no": "TSY3-034", "suffix": "低端交换机调测", "unit": "台", "step_type": "commission"},
        ]},
    ],
    "switch_card": [
        {"conditions": {}, "steps": [
            {"quota_no": "TSY3-037", "suffix": "交换机板卡扩容", "unit": "块", "per_device": 2, "step_type": "install"},
        ]},
    ],
    "server_card": [
        {"conditions": {}, "steps": [
            {"quota_no": "TSY3-044", "suffix": "服务器板卡扩容", "unit": "块", "step_type": "install"},
        ]},
    ],
    "router_card": [
        {"conditions": {}, "steps": [
            {"quota_no": "TSY3-024", "suffix": "路由器板卡扩容", "unit": "块", "step_type": "install"},
        ]},
    ],
    "optical_module": [
        {"conditions": {}, "steps": [
            {"quota_no": "TSY2-003", "suffix": "光模块安装", "unit": "个", "step_type": "install"},
        ]},
    ],
    "router": [
        {"conditions": {"grade": "high", "commissioning_method": "厂家调测"}, "steps": [
            {"quota_no": "TSY3-025", "suffix": "路由器机箱安装", "unit": "台", "step_type": "install"},
            {"quota_no": "TSY3-026", "suffix": "路由器接口板安装", "unit": "块", "per_device": 2, "step_type": "install"},
            {"quota_no": "TSY3-030", "suffix": "路由器调测(厂家)", "unit": "套", "step_type": "commission"},
        ]},
        {"conditions": {"grade": "high", "commissioning_method": "工程队调测"}, "steps": [
            {"quota_no": "TSY3-025", "suffix": "路由器机箱安装", "unit": "台", "step_type": "install"},
            {"quota_no": "TSY3-026", "suffix": "路由器接口板安装", "unit": "块", "per_device": 2, "step_type": "install"},
            {"quota_no": "TSY3-029", "suffix": "路由器调测(工程队)", "unit": "套", "step_type": "commission"},
        ]},
        {"conditions": {"grade": "mid", "commissioning_method": "厂家调测"}, "steps": [
            {"quota_no": "TSY3-022", "suffix": "路由器机箱安装", "unit": "台", "step_type": "install"},
            {"quota_no": "TSY3-023", "suffix": "路由器接口板安装", "unit": "块", "per_device": 2, "step_type": "install"},
            {"quota_no": "TSY3-030", "suffix": "路由器调测(厂家)", "unit": "套", "step_type": "commission"},
        ]},
        {"conditions": {"grade": "mid", "commissioning_method": "工程队调测"}, "steps": [
            {"quota_no": "TSY3-022", "suffix": "路由器机箱安装", "unit": "台", "step_type": "install"},
            {"quota_no": "TSY3-023", "suffix": "路由器接口板安装", "unit": "块", "per_device": 2, "step_type": "install"},
            {"quota_no": "TSY3-027", "suffix": "路由器调测(工程队)", "unit": "台", "step_type": "commission"},
        ]},
        {"conditions": {"grade": "low", "commissioning_method": "厂家调测"}, "steps": [
            {"quota_no": "TSY3-020", "suffix": "路由器机箱安装", "unit": "台", "step_type": "install"},
            {"quota_no": "TSY3-021", "suffix": "路由器接口板安装", "unit": "块", "per_device": 2, "step_type": "install"},
            {"quota_no": "TSY3-030", "suffix": "路由器调测(厂家)", "unit": "套", "step_type": "commission"},
        ]},
        {"conditions": {"grade": "low", "commissioning_method": "工程队调测"}, "steps": [
            {"quota_no": "TSY3-020", "suffix": "路由器机箱安装", "unit": "台", "step_type": "install"},
            {"quota_no": "TSY3-021", "suffix": "路由器接口板安装", "unit": "块", "per_device": 2, "step_type": "install"},
            {"quota_no": "TSY3-027", "suffix": "路由器调测(工程队)", "unit": "台", "step_type": "commission"},
        ]},
        {"conditions": {"grade": "low_integrated", "commissioning_method": "厂家调测"}, "steps": [
            {"quota_no": "TSY3-019", "suffix": "路由器整机安装", "unit": "台", "step_type": "install"},
            {"quota_no": "TSY3-030", "suffix": "路由器调测(厂家)", "unit": "套", "step_type": "commission"},
        ]},
        {"conditions": {"grade": "low_integrated", "commissioning_method": "工程队调测"}, "steps": [
            {"quota_no": "TSY3-019", "suffix": "路由器整机安装", "unit": "台", "step_type": "install"},
            {"quota_no": "TSY3-027", "suffix": "路由器调测(工程队)", "unit": "台", "step_type": "commission"},
        ]},
    ],
    "security": [
        {"conditions": {"grade": "mid"}, "steps": [
            {"quota_no": "TSY3-063", "suffix": "安全设备安装", "unit": "台", "step_type": "install"},
            {"quota_no": "TSY3-066", "suffix": "安全设备调测", "unit": "台", "step_type": "commission"},
        ]},
    ],
    "optical_protector": [
        {"conditions": {}, "steps": [
            {"quota_no": "TSY2-019", "suffix": "光保护器安装", "unit": "个", "step_type": "install"},
        ]},
    ],
    "storage": [
        {"conditions": {"grade": "high"}, "steps": [
            {"quota_no": "TSY3-040", "suffix": "存储设备安装", "unit": "台", "step_type": "install"},
            {"quota_no": "TSY3-043", "suffix": "存储设备调测", "unit": "台", "step_type": "commission"},
        ]},
    ],
    "cabinet": [
        {"conditions": {}, "steps": [
            {"quota_no": "TSW1-014", "suffix": "机柜安装", "unit": "个", "step_type": "install"},
        ]},
    ],
    "pdu": [
        {"conditions": {}, "steps": [
            {"quota_no": "TSW1-010", "suffix": "电源分配架安装", "unit": "架", "step_type": "install"},
        ]},
    ],
    "cable_mgmt": [
        {"conditions": {}, "steps": [
            {"quota_no": "TSY3-036", "suffix": "理线器安装调测", "unit": "台", "step_type": "install"},
        ]},
    ],
}

# 拆除工序链种子数据
SEED_DEMOLITION_CHAINS = {
    "switch": [
        {"conditions": {"grade": "high"}, "steps": [
            {"quota_no": "TSY3-032", "suffix": "拆除高端交换机机箱及电源模块", "unit": "台", "factor": 0.3},
            {"quota_no": "TSY3-033", "suffix": "拆除高端交换机接口板", "unit": "块", "per_device": 4, "factor": 0.3},
        ]},
        {"conditions": {"grade": "mid"}, "steps": [
            {"quota_no": "TSY3-032", "suffix": "拆除中端交换机机箱及电源模块", "unit": "台", "factor": 0.3},
            {"quota_no": "TSY3-033", "suffix": "拆除中端交换机接口板", "unit": "块", "per_device": 4, "factor": 0.3},
        ]},
        {"conditions": {"grade": "low"}, "steps": [
            {"quota_no": "TSY3-031", "suffix": "拆除低端交换机", "unit": "台", "factor": 0.3},
        ]},
    ],
    "router": [
        {"conditions": {"grade": "high"}, "steps": [
            {"quota_no": "TSY3-025", "suffix": "拆除高端路由器机箱及电源模块", "unit": "台", "factor": 0.3},
            {"quota_no": "TSY3-026", "suffix": "拆除高端路由器接口母版", "unit": "块", "per_device": 2, "factor": 0.3},
        ]},
        {"conditions": {"grade": "mid"}, "steps": [
            {"quota_no": "TSY3-022", "suffix": "拆除路由器机箱及电源模块", "unit": "台", "factor": 0.3},
            {"quota_no": "TSY3-023", "suffix": "拆除路由器接口母版", "unit": "块", "per_device": 2, "factor": 0.3},
        ]},
        {"conditions": {"grade": "low"}, "steps": [
            {"quota_no": "TSY3-020", "suffix": "拆除低端路由器机箱及电源模块", "unit": "台", "factor": 0.3},
            {"quota_no": "TSY3-021", "suffix": "拆除低端路由器接口母板", "unit": "块", "per_device": 2, "factor": 0.3},
        ]},
        {"conditions": {"grade": "low_integrated"}, "steps": [
            {"quota_no": "TSY3-019", "suffix": "拆除低端整机型路由器", "unit": "台", "factor": 0.3},
        ]},
    ],
    "security": [
        {"conditions": {"grade": "mid"}, "steps": [
            {"quota_no": "TSY3-063", "suffix": "拆除安全设备", "unit": "台", "factor": 0.3},
        ]},
    ],
}


async def seed_equipment_mappings(db: AsyncSession):
    """向 equipment_mappings 表写入种子数据（逐行检查，缺失才插入，幂等）"""

    def _build_rows() -> list[EquipmentMapping]:
        rows = []
        for eq_type, chains in SEED_INSTALL_CHAINS.items():
            for chain in chains:
                cond_str = json.dumps(chain["conditions"], ensure_ascii=False)
                for idx, step in enumerate(chain["steps"]):
                    rows.append(EquipmentMapping(
                        equipment_type=eq_type,
                        grade=chain["conditions"].get("grade", ""),
                        conditions=cond_str,
                        process_name=step["suffix"],
                        quota_no=step["quota_no"],
                        unit=step["unit"],
                        per_device=step.get("per_device", 1.0),
                        factor=step.get("factor", 1.0),
                        sort_order=idx,
                        is_demolition=False,
                        step_type=step.get("step_type", ""),
                    ))
        for eq_type, chains in SEED_DEMOLITION_CHAINS.items():
            for chain in chains:
                cond_str = json.dumps(chain["conditions"], ensure_ascii=False)
                for idx, step in enumerate(chain["steps"]):
                    rows.append(EquipmentMapping(
                        equipment_type=eq_type,
                        grade=chain["conditions"].get("grade", ""),
                        conditions=cond_str,
                        process_name=step["suffix"],
                        quota_no=step["quota_no"],
                        unit=step["unit"],
                        per_device=step.get("per_device", 1.0),
                        factor=step.get("factor", 0.3),
                        sort_order=idx,
                        is_demolition=True,
                    ))
        return rows

    seed_rows = _build_rows()
    inserted = 0
    for row in seed_rows:
        result = await db.execute(
            select(EquipmentMapping).where(
                EquipmentMapping.equipment_type == row.equipment_type,
                EquipmentMapping.conditions == row.conditions,
                EquipmentMapping.quota_no == row.quota_no,
                EquipmentMapping.is_demolition == row.is_demolition,
            )
        )
        if result.scalar_one_or_none() is None:
            db.add(row)
            inserted += 1

    if inserted:
        await db.commit()
        print(f"[种子数据] 已写入 {inserted} 条新设备映射规则")
    else:
        print(f"[种子数据] 设备映射规则已存在，跳过")


# ── 耗材映射种子数据 ──
SEED_MATERIAL_MAPPINGS = [
    ("多模光纤",  "",     "15m以下",  "放绑软光纤",     "TSY1-079", "条",    "no"),
    ("多模光纤",  "",     "15m以上",  "放绑软光纤",     "TSY1-080", "条",    "no"),
    ("单模光纤",  "",     "15m以下",  "放绑软光纤",     "TSY1-079", "条",    "any"),
    ("单模光纤",  "",     "15m以上",  "放绑软光纤",     "TSY1-080", "条",    "any"),
    ("单模光纤",  "",     "",         "线路段光端对测", "TSY2-059", "方向·系统", "yes"),
    ("网线",      "",     "",         "数据电缆布放",   "TSY1-056", "百米条", "no"),
    ("理线器",    "",     "",         "理线器安装调测", "TSY3-036", "台",    "no"),
    ("电力电缆",  "",     "16mm²以下","电力电缆布放",   "TSY1-089", "十米条", "no"),
    ("电力电缆",  "",     "35mm²以下","电力电缆布放",   "TSY1-090", "十米条", "no"),
    ("水晶头",    "",     "",         "网络接头制作",   "TSY1-056", "个",    "no"),
    ("铜接线端子","",     "",         "铜接线端子安装", "TSY1-089", "个",    "no"),
]


async def seed_material_mappings(db: AsyncSession):
    """向 material_mappings 表写入种子数据（清空后重新写入）"""
    old = await db.execute(select(MaterialMapping))
    for row in old.scalars().all():
        await db.delete(row)

    for idx, (mat_type, spec_cond, len_cond, process_name, quota_no, unit, odf) in enumerate(SEED_MATERIAL_MAPPINGS):
        db.add(MaterialMapping(
            material_type=mat_type,
            spec_condition=spec_cond,
            length_condition=len_cond,
            process_name=process_name,
            quota_no=quota_no,
            unit=unit,
            odf=odf,
            sort_order=idx,
        ))
    await db.commit()
    print(f"[种子数据] 已写入 {len(SEED_MATERIAL_MAPPINGS)} 条耗材映射规则")
