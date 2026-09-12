"""Excel 定义名称 → A1 引用 展开的测试。

背景：Univer(OSS 0.25.1) 不解析 Excel 定义名称，含名字的公式一律 #NAME?。
模板里 574 个名字全是 RANGE 类型且 refers_to 是纯 A1 引用，
故在生成快照时做确定性文本展开即可修复。
"""
from app.services.xlsx_to_univer import expand_defined_names


NAMES = {
    "概算预算": "参数表!$E$5",
    "安全生产费": "表五!$C$13",
    "安全生产费.公式2": "表五!$D$13",
    "表四设备": "信息填写表!$A$1",
    "标准": "参数表!$D$142",
    "系统集成费.公式2": "表五!$D$19",
    "结、决算审计费用估列.公式2": "表五!$D$25",
}


def test_simple_name():
    assert expand_defined_names("=概算预算", NAMES) == "=参数表!$E$5"


def test_name_inside_concat():
    assert expand_defined_names('="工程"&概算预算&"总表"', NAMES) == '="工程"&参数表!$E$5&"总表"'


def test_prefix_collision_longest_first():
    """安全生产费 是 安全生产费.公式2 的前缀，必须先替换长的。"""
    assert expand_defined_names("=安全生产费.公式2*2", NAMES) == "=表五!$D$13*2"


def test_string_literal_not_replaced():
    assert expand_defined_names('="概算预算"&概算预算', NAMES) == '="概算预算"&参数表!$E$5'


def test_sheet_reference_not_replaced():
    """表四设备 既是定义名称也是工作表名；表名后的 ! 引用不能被替换。

    （原任务给出的断言写作 ``... or True``，恒真，无法验证任何行为；
    这里改为正确期望：``表四设备!G121`` 里的 ``表四设备`` 是工作表名前缀，保留不动，
    末尾裸 ``表四设备`` 才是定义名称，展开成 ``信息填写表!$A$1``。）
    """
    assert expand_defined_names("=表四设备!G121+表四设备", NAMES) == "=表四设备!G121+信息填写表!$A$1"


def test_function_name_not_replaced():
    """与函数同名的键不能被替换，但名字参数要替换。"""
    names = {"SUM": "参数表!$A$1", "标准": "参数表!$D$142"}
    assert expand_defined_names("=SUM(标准)", names) == "=SUM(参数表!$D$142)"


def test_range_operation():
    """两个命名单元格之间的区间运算。"""
    assert (
        expand_defined_names("=SUM(系统集成费.公式2:结、决算审计费用估列.公式2)", NAMES)
        == "=SUM(表五!$D$19:表五!$D$25)"
    )


def test_empty_names_returns_unchanged():
    assert expand_defined_names("=A1+1", {}) == "=A1+1"


def test_non_formula_returns_unchanged():
    assert expand_defined_names("概算预算", NAMES) == "概算预算"


def test_quoted_sheet_name_kept():
    """refers_to 里带引号的工作表名原样保留。"""
    names = {"n": "'我的 表'!$A$1"}
    assert expand_defined_names("=n*2", names) == "='我的 表'!$A$1*2"
