"""接口板统计：设备 → 端口表 的匹配（2026-11-13 修复）。

现场问题：万卡池图纸 83 项设备里 76 项 `board_total` 是 0 / 空。三个原因：
1. 端口表里「设备标题」位置写的是机架号（03-09），被当成设备名去比相似度 → 整表清零；
2. 设备名是中文 + 括号型号（核心交换机(DSW)），与「DSW端口表（301机房）」字面相似度
   很低，配不上；
3. 候选表里混进「设备清单」「设备物理规格表」（它们也有槽位表头），把真端口表挤掉。
"""
import pytest


@pytest.fixture(scope="module")
def qb():
    """延迟导入：pytest 收集阶段就加载 app...tools.quota，会和那些
    `sys.path.insert(app/agent/hermes)` 后 `from tools.quota...` 的老测试形成
    双包冲突，导致 test_budget_add_tool.py 成片报 ImportError。"""
    import app.agent.hermes.tools.quota.quota_boards as m
    return m

SHEETS = [
    "DSW端口表（301机房）",
    "ISW端口表（301机房）",
    "CSW端口表（301机房）",
    "LSW端口表（301机房）",
    "ASW.25GE端口表",
    "OSW-N端口表",
    "OSW-S端口表",
    "OMR端口表",
    "ROSW-N端口表",
    "ROASW-N端口表",
    "RACS端口表",
    "防火墙端口表（301机房）",
    "分光器端口表（301机房）",
    "GPU服务器端口示意图",
]


def test_match_by_model_token_in_brackets(qb):
    """中文名 + 括号型号：靠型号 token 对上端口表。"""
    assert qb._match_sheet("核心交换机(DSW)", SHEETS) == "DSW端口表（301机房）"
    assert qb._match_sheet("互联出口交换机(ISW)", SHEETS) == "ISW端口表（301机房）"
    assert qb._match_sheet("VPC专线接入交换机(CSW)", SHEETS) == "CSW端口表（301机房）"


def test_match_when_name_starts_with_other_word(qb):
    """名字以 VPC 开头也不能把主型号认成 VPC —— 主型号取括号里的 CSW。"""
    assert "csw" in qb._primary_tokens("VPC专线接入交换机(CSW)")
    assert "asw" in qb._primary_tokens("25GE接入交换机(25GE-ASW)")
    assert qb._primary_tokens("RMSW(计算网与DSW并网交换机)") == {"rmsw"}


def test_match_sub_token(qb):
    """OSW ↔ OSW-N / ASW.25GE 这类带后缀的 sheet 名要能对上。"""
    assert qb._match_sheet("网络设备带外汇聚交换机(OSW)", SHEETS) == "OSW-N端口表"
    assert qb._match_sheet("25GE接入交换机(25GE-ASW)", SHEETS) == "ASW.25GE端口表"


def test_primary_tokens_ignore_descriptive_brackets(qb):
    """括号里是中文描述时不能把里面的 DSW 当型号。"""
    assert qb._primary_tokens("RMSW(计算网与DSW并网交换机)") == {"rmsw"}
    assert qb._primary_tokens("EDSW(存管网核心交换机)") == {"edsw"}


def test_chinese_backbone_match(qb):
    """没有型号的自研设备靠中文主干匹配（硬件防火墙 → 防火墙端口表）。"""
    assert qb._match_sheet("硬件防火墙", SHEETS) == "防火墙端口表（301机房）"
    assert qb._match_sheet("分光器", SHEETS) == "分光器端口表（301机房）"


def test_unrelated_device_not_matched(qb):
    """服务器类设备没有端口表，不能硬配。"""
    assert qb._match_sheet("天基底座服务节点 PN88P2M4S2B2.3M", SHEETS) == ""


def test_placement_title_is_not_device_name(qb):
    """端口表的「设备标题」常写机架号，不能当设备名做过滤。"""
    for t in ("03-09", "4-12", "01—03", "", "nan"):
        assert qb._title_is_placement(t), t
    for t in ("核心交换机DSW", "GPU服务器", "03-09机架CX600"):
        assert not qb._title_is_placement(t), t


def test_model_tokens_split_suffix(qb):
    assert "osw" in qb._model_tokens("OSW-N端口表")
    assert "asw" in qb._model_tokens("ASW.25GE端口表")
    assert "25ge" in qb._model_tokens("25GE接入交换机(25GE-ASW)")
