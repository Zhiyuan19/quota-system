"""「XX节点」默认按服务器识别（2026-11-13 用户口径）。

云盾-Web应用防火墙节点、云盾-堡垒机节点这类，买的是通用服务器，安全能力是软件，
按安全设备套定额会算错；只有「硬件本体就是安全设备」的（硬件防火墙）才算安全设备。
"""
import pytest

from app.agent.classifier import initial_classify


@pytest.mark.parametrize("name", [
    "云盾-Web应用防火墙节点",
    "云盾-堡垒机节点",
    "云盾-流量安全监控节点",
    "云盾-云防火墙节点",
    "PaaS 管控节点",
    "天基底座服务节点",
    "云元数据库节点",
    "LVS节点",
    "Proxy节点",
    "高速通道 on 物理机节点",
])
def test_node_defaults_to_server(name):
    """带「节点」的，哪怕写着防火墙/安全，也按服务器算。"""
    got = initial_classify(name)
    assert got is not None, name
    assert got[0] == "server", (name, got)


@pytest.mark.parametrize("name", [
    "硬件防火墙（CSFW）",
    "硬件防火墙",
    "WAF防火墙设备",
    "抗DDoS设备",
    "IPS设备",
])
def test_hardware_security_stays_security(name):
    """硬件本体就是安全设备的，仍按安全设备算。"""
    assert initial_classify(name) == ("security", "mid"), name


@pytest.mark.parametrize("name", [
    "对象存储节点",
    "日志存储节点",
])
def test_storage_nodes_stay_storage(name):
    """存储节点有专门的磁盘阵列定额，不并进通用服务器。"""
    assert initial_classify(name) == ("storage", ""), name


@pytest.mark.parametrize("name", [
    "负载均衡SLB物理机",
    "高速通道 on 物理机",
])
def test_bare_metal_is_server(name):
    """「物理机 / 裸金属」硬件就是服务器本体。"""
    assert initial_classify(name) == ("server", "mid"), name


def test_bare_metal_server_keeps_keyword_grade():
    """「裸金属服务器」名字里已带「服务器」，沿用关键词等级 low。"""
    assert initial_classify("裸金属服务器") == ("server", "low")


def test_normal_equipment_unaffected():
    """节点规则不能干扰普通设备识别。"""
    assert initial_classify("GPU 服务器") == ("server", "high")
    assert initial_classify("核心交换机(DSW)") == ("switch", "high")
    assert initial_classify("25GE接入交换机(ASW)") == ("switch", "low")
    assert initial_classify("机架（箱）内安装光分路器") == ("optical_splitter", "")


# ── 「物理本体优先」：型号/后缀不能盖过设备本体 ──

@pytest.mark.parametrize("name", [
    "910C 400G光模块",
    "400G光模块",
    "800G QSFP 光模块",
])
def test_optical_module_even_with_ai_model_prefix(name):
    """光模块的型号里常带 AI 芯片名（910C），不能因此判成 GPU 服务器。"""
    assert initial_classify(name) == ("optical_module", ""), name


@pytest.mark.parametrize("name", [
    "25G交换机（裸金属）",
    "千兆带外管理交换机（裸金属）",
])
def test_switch_with_bare_metal_suffix_is_still_switch(name):
    """「（裸金属）」是供货形态，不是「裸金属服务器」—— 交换机还是交换机。"""
    assert initial_classify(name) == ("switch", "low"), name


def test_supernode_keeps_gpu_grade():
    """「超节点」自带 high 等级，不能被「节点=服务器」的默认等级压成 mid。"""
    assert initial_classify("384光互连超节点（48台服务器+灵衢交换机）") == ("server", "high")


# ── 「服务器」作定语：本体是后面的网络设备，不能算服务器 ──

@pytest.mark.parametrize("name,expected", [
    ("服务器带外汇聚交换机(OSW)", ("switch", "low")),
    ("服务器接入交换机", ("switch", "low")),
    ("服务器管理路由器", ("router", "mid")),
])
def test_server_as_modifier_is_network_device(name, expected):
    """「服务器XX交换机」是交换机；否则会被「服务器」二字抢成 server/low，
    连带把调测方式误锁成厂家调测。"""
    assert initial_classify(name) == expected, name


@pytest.mark.parametrize("name", [
    "带外console口服务器",
    "带外console口服务器(RACS)",
    "裸金属服务器",
    "服务器板卡",
])
def test_real_server_not_stripped(name):
    """本体确实是服务器/服务器板卡的，不能被定语规则误伤。"""
    got = initial_classify(name)
    assert got is not None and got[0] in ("server", "server_card"), (name, got)


# ── 2026-11-13 设计图纸回归：整批设备都不该被误判为「高级服务器」，
#    因为前端只有 equipment_type=server 且 grade=high 才锁死厂家调测 ──

@pytest.mark.parametrize("name,expected", [
    ("384光互连超节点（48台服务器+灵衢交换机）", ("server", "high")),
    ("910C 400G光模块", ("optical_module", "")),
    ("25G交换机（裸金属）", ("switch", "low")),
    ("千兆带外管理交换机\n（裸金属）", ("switch", "low")),
    ("串口交换机", ("switch", "low")),
    ("万兆管理汇聚交换机", ("switch", "low")),
    ("业务Spine交换机", ("switch", "high")),
    ("业务Spine交换机板卡", ("switch_card", "")),
    ("园区DC-Leaf路由器", ("router", "mid")),
])
def test_design_drawing_batch_not_misread_as_gpu_server(name, expected):
    assert initial_classify(name) == expected, name


# ── 软件/授权/运维服务：设备费照列，但不识别设备类型、不计工程量 ──

@pytest.mark.parametrize("name", [
    "云平台及智算集群软件(含软集、云平台运维运营)",
    "国产oracle数据库软件授权",
    "云平台运维运营服务费",
    "软件许可License",
])
def test_software_has_no_equipment_type(name):
    """名字里带「智算/GPU 味」的软件不能被判成 server/high，
    否则会被前端锁成厂家调测，还凭空多算一台高端服务器。"""
    assert initial_classify(name) == ("", ""), (name, initial_classify(name))


def test_software_rule_does_not_eat_hardware():
    """软件规则不能误伤正常硬件名。"""
    assert initial_classify("GPU 服务器") == ("server", "high")
    assert initial_classify("910C 400G光模块") == ("optical_module", "")
