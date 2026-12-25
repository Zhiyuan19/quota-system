"""表三甲：按机房分段、拆除折算口径、非硬件条目过滤。

2026-11-13 用户反馈三件事：
1. 拆除行的「数量」不该乘 30%，应该数量不变、只把单位工日（技工/普工）×30%；
2. 万卡池图纸里「云平台及智算集群软件」被当成服务器，凭空多算 1 台；
3. 临时机房要能看出来（2026-11-13 下午改为：表三甲暂时只分「正式部署 / 临时部署」两段，
   机房写在 K 列计算说明）。
"""
from app.scripts.generate_budget import (
    MappingGenerator,
    RackParser,
    _NON_HARDWARE_RE,
    build_3a_sections,
)


# ── 1. 拆除：数量不变，工日 ×30% ──

class _FakeDB:
    def get_by_no(self, quota_no):
        return {
            "quota_no": quota_no,
            "name": "安装服务器 高端",
            "skilled_labor_days": 5.5,
            "unskilled_labor_days": 2.0,
        }


def _generator(steps):
    g = MappingGenerator.__new__(MappingGenerator)
    g.db = _FakeDB()
    g.mappings = []
    g.unmatched = []
    chain = [{"conditions": "{}", "steps": steps}]
    g.install_chains = {"server": chain}
    g.demolition_chains = {"server": chain}
    return g


def test_demolition_keeps_quantity_and_scales_days():
    """拆除行：数量保持原值，技工/普工均按 30% 折算。"""
    g = _generator([
        {"quota_no": "TSY3-040", "suffix": "安装服务器 高端", "unit": "台",
         "per_device": 1.0, "step_type": "install"},
    ])
    g.process_demolition([{"name": "GPU 服务器", "equipment_type": "server",
                           "grade": "high", "quantity": 2, "room": "A1栋4F综合机房12"}])

    assert len(g.mappings) == 1
    m = g.mappings[0]
    assert m["quantity"] == 2                     # 不是 2 × 30% = 0.6
    assert abs(m["skilled_days"] - 5.5 * 0.3) < 1e-9
    assert abs(m["unskilled_days"] - 2.0 * 0.3) < 1e-9


def test_demolition_skips_commission_steps():
    """拆除不涉及调测：回退到安装链时要把 commission 步骤剔掉。"""
    g = _generator([
        {"quota_no": "TSY3-040", "suffix": "安装服务器 高端", "unit": "台",
         "per_device": 1.0, "step_type": "install"},
        {"quota_no": "TSY3-043", "suffix": "配合调测服务器 高端", "unit": "台",
         "per_device": 1.0, "step_type": "commission"},
    ])
    g.process_demolition([{"name": "GPU 服务器", "equipment_type": "server",
                           "grade": "high", "quantity": 2, "room": "A1栋4F综合机房12"}])

    assert [m["quota_no"] for m in g.mappings] == ["TSY3-040"]


# ── 2. 非硬件条目 ──

def test_software_items_are_not_hardware():
    assert _NON_HARDWARE_RE.search("云平台及智算集群软件(含软集、云平台运维运营)")
    assert _NON_HARDWARE_RE.search("XX软件授权")
    assert _NON_HARDWARE_RE.search("运维运营服务")


def test_hardware_names_not_matched():
    for name in ("GPU 服务器", "核心交换机(DSW)", "硬件防火墙", "云服务器（ECS）",
                 "综合接入交换机(LSW)", "机架（箱）内安装光分路器"):
        assert not _NON_HARDWARE_RE.search(name), name


# ── 3. 表三甲按机房分段，临时机房排最后 ──

def _row(quota_no, qty, temp=False):
    return {"quota_no": quota_no, "quota_name": "定额" + quota_no, "unit": "台",
            "quantity": qty, "skilled_days": 1.0, "unskilled_days": 0.0,
            "_temp_segment": temp}


def test_sections_split_formal_and_temp():
    """只分「正式部署」「临时部署」两段，临时段排最后。

    临时机房名字里没有「临时」二字（实际叫 A1栋4F综合机房12），
    只能靠行上的 _temp_segment 判定。
    """
    room_data = {
        "知识城A3栋3楼数据机房01": [_row("TSY3-031", 67), _row("TSY3-038", 22)],
        "A1栋4F综合机房12": [_row("TSY3-031", 14, temp=True), _row("TSY3-038", 73, temp=True)],
        "A3栋4F数据机房01": [_row("TSY3-031", 48)],
    }
    sections = build_3a_sections(room_data)
    assert [name for name, _ in sections] == ["正式部署", "临时部署"]

    formal = {m["quota_no"]: m for m in sections[0][1]}
    temp = {m["quota_no"]: m for m in sections[1][1]}
    # 正式段：同编号跨机房合并（48 + 67），机房构成进 K 列
    assert formal["TSY3-031"]["quantity"] == 115
    assert formal["TSY3-031"]["calc_note"] == "4F数据机房01 48；3楼数据机房01 67"
    # 临时段只装临时机房的行
    assert temp["TSY3-031"]["quantity"] == 14
    assert temp["TSY3-038"]["quantity"] == 73
    assert temp["TSY3-031"]["calc_note"].startswith("4F综合机房12")


def test_section_merges_same_quota_across_rooms():
    """同一段内同编号合并成一行（不再一个机房一行），避免看起来像重复计列。"""
    room_data = {
        "机房A": [_row("TSY3-031", 10)],
        "机房B": [_row("TSY3-031", 5)],
    }
    sections = build_3a_sections(room_data)
    assert len(sections) == 1
    items = sections[0][1]
    assert len(items) == 1
    assert items[0]["quantity"] == 15
    assert items[0]["calc_note"] == "机房A 10；机房B 5"


def test_single_phase_has_no_section_title():
    """没有临时部署时不写段标题，保持老项目的平表观感。"""
    room_data = {"机房A": [_row("TSY3-031", 10)]}
    sections = build_3a_sections(room_data)
    assert sections[0][0] == ""
    assert sections[0][1][0]["calc_note"] == "机房A 10"


# ── 4. 软件一类：不认设备类型、不计工程量，但仍是设备费 ──

def test_mark_non_hardware_clears_type_and_budget_flag():
    """软件/服务：设备类型置空、include_in_budget=False（没有工程量 → 没有定额台班）。"""
    eqs = [
        {"name": "云平台及智算集群软件(含软集、云平台运维运营)", "quantity": 1,
         "equipment_type": "server", "grade": "high"},
        {"name": "GPU 服务器", "quantity": 2, "equipment_type": "server", "grade": "high"},
    ]
    RackParser._mark_non_hardware(eqs)

    sw, hw = eqs
    assert sw["equipment_type"] == ""
    assert sw["grade"] == ""
    assert sw["include_in_budget"] is False
    assert sw["non_hardware"] is True
    assert sw["category"] == "软件/服务"
    # 硬件不受影响
    assert hw["equipment_type"] == "server"
    assert hw["grade"] == "high"
    assert "include_in_budget" not in hw


def test_software_still_kept_in_list_for_equipment_cost():
    """设备条目不能被删掉 —— 表四设备费还要列它。"""
    eqs = [{"name": "XX软件授权", "quantity": 3, "equipment_type": "server"}]
    RackParser._mark_non_hardware(eqs)
    assert len(eqs) == 1 and eqs[0]["quantity"] == 3
