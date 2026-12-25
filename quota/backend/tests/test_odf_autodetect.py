"""ODF 服务端兜底回归（2026-11-13 会话 42）。

踩过的坑：模型推断机房后陷进查表循环，跳过了第 5 步 quota_check_odf，
于是 odf_summary 为空 → 耗材表「接ODF」全否、预算里 TSY2-059 光端对测整条消失。
而且 generate_budget.py 的「现场解析布线表」兜底被 `not use_confirmed_only`
挡住（agent 一定传 --confirmed/--materials），等于没有兜底。

锁定契约：
1. compute_odf 不依赖 LLM / 数据库，读布线表就能算出 ODF 汇总；
2. apply_odf 把客观识别结果写进 materials_raw.odf，且不覆盖用户确认值；
3. ensure_odf 在汇总为空时自动补算，已有汇总时直接复用缓存；
4. dump/load 往返后 key 仍是 (类型, 规格) tuple，喂给 process_odf 不丢。
"""
import json
from types import SimpleNamespace

import pytest


def _build(tmp_path, name="rack.xlsx"):
    """造一张最小布线表：2 条接 ODF 的单模光纤。"""
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    ws = wb.create_sheet("布线表")
    ws.append(["知识城A3栋3F数据机房01本期布线"])
    ws.append(["编号", "电缆名称", "电缆规格", "数量(条)", "距离(m)", "走线方式", "所在机房",
               "自", None, None, None, None, "至", None, None, None,
               "提供方", "实施方", "备注"])
    ws.append([None] * 7 + ["机架编号", "虚拟编号", "设备型号", "设备",
                            None, "机架编号", "虚拟编号", "设备型号", "设备"])
    for i in range(2):
        ws.append([i + 1, "单模光纤", "LC-SC,2芯,黄色", 1, 35, "上走线",
                   "A3栋3F数据机房01", "01-01", "v", "H3C", "交换机-1", None,
                   "ODF001", "v", "0", "ODF001", "建设单位", "施工单位", ""])
    path = tmp_path / name
    wb.save(path)
    return str(path)


def _odf_mod():
    # 延迟 import：顶层直接 import 会与 tools.quota 包路径冲突
    import app.agent.hermes.tools.quota.quota_odf as mod
    return mod


def _session(filepath):
    return SimpleNamespace(
        file_path=filepath,
        materials_raw=[
            {"type": "单模光纤", "spec": "LC-SC,2芯,黄色,45m", "quantity": 8},
            {"type": "多模光纤", "spec": "LC-LC,OM3,2芯,5m", "quantity": 4},
        ],
        materials_confirmed={},
        odf_summary={},
    )


def test_compute_odf_reads_cabling_sheet(tmp_path):
    mod = _odf_mod()
    entries, summary = mod.compute_odf(_build(tmp_path))
    assert len(entries) == 2
    assert all(e["name"] == "单模光纤" for e in entries)
    assert len(summary) == 1
    assert sum(g["test_qty"] for g in summary.values()) > 0


def test_apply_odf_marks_only_matching_material(tmp_path):
    mod = _odf_mod()
    _, summary = mod.compute_odf(_build(tmp_path))
    s = _session(tmp_path / "rack.xlsx")

    updated = mod.apply_odf(s, summary)

    assert updated == 1
    assert s.materials_raw[0]["odf"] is True        # LC-SC 单模光纤接 ODF
    assert s.materials_raw[1]["odf"] is False       # 多模光纤不接
    assert s.materials_confirmed == {}              # 用户确认值绝不被覆盖
    json.dumps(s.odf_summary)                       # 落库值必须可序列化
    assert s.odf_summary


def test_ensure_odf_autofills_empty_summary(tmp_path):
    mod = _odf_mod()
    path = _build(tmp_path)
    s = _session(path)

    result = mod.ensure_odf(s, force=True)

    assert result["ok"] is True
    assert result["rows"] == 2
    assert result["test_qty"] > 0
    assert s.odf_summary
    assert s.materials_raw[0]["odf"] is True


def test_ensure_odf_reuses_existing_summary_without_file(tmp_path):
    """已有汇总时不重复读 17MB 工作簿（文件甚至可以不在这台机器上）。"""
    mod = _odf_mod()
    s = _session("/definitely/missing.xlsx")
    s.odf_summary = {"单模光纤\x01lc-sc": {"name": "单模光纤", "spec": "lc-sc",
                                            "test_qty": 8.0, "rows": 16}}

    result = mod.ensure_odf(s)

    assert result["cached"] is True
    assert result["test_qty"] == 8.0


def test_odf_summary_roundtrip_keeps_tuple_key():
    from app.scripts.generate_budget import dump_odf_summary, load_odf_summary

    src = {("单模光纤", "lc-sc"): {
        "name": "单模光纤", "spec": "lc-sc", "rows": 16,
        "qty_total": 16.0, "qty_cross": 16.0, "qty_out": 0.0,
        "test_qty": 8.0, "room": "", "rooms": {"A2栋四层", "A2栋二层"},
    }}
    restored = load_odf_summary(json.loads(json.dumps(dump_odf_summary(src))))
    assert list(restored) == [("单模光纤", "lc-sc")]
    assert restored[("单模光纤", "lc-sc")]["test_qty"] == 8.0


def test_no_odf_in_workbook_clears_stale_summary(tmp_path):
    mod = _odf_mod()
    from openpyxl import Workbook

    wb = Workbook()
    wb.active.title = "设备清单"
    wb.active.append(["序号", "设备名称"])
    wb.active.append([1, "交换机"])
    path = tmp_path / "no_cabling.xlsx"
    wb.save(path)

    s = _session(str(path))
    s.odf_summary = {"单模光纤\x01lc-sc": {"test_qty": 8.0}}
    result = mod.ensure_odf(s, force=True)

    assert result["rows"] == 0
    assert s.odf_summary == {}
    assert s.materials_raw[0].get("odf") is False
