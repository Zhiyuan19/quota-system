"""布线表 ODF 识别与「光端对测」口径的回归测试。

锁定的契约：
1. 布线表 sheet 名不写死 —— 业务布线表 / 带外布线表 / 主干布线表 / 线缆清单 都能命中；
2. ODF 标记可以落在任意列 —— 备注列、A/B 端机架列、设备列都认；
3. 备注写了「无需布放 / 已取消」的行不计工程量；
4. 光端对测不再机械 ×0.5：对端机房也在本图纸 → ×0.5；对端出局 → ×1。
"""
import pytest

from app.scripts.generate_budget import RackParser


def _build(tmp_path, sheets: dict[str, list[list]], name="rack.xlsx"):
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    for sn, rows in sheets.items():
        ws = wb.create_sheet(sn[:31])
        for row in rows:
            ws.append(row)
    path = tmp_path / name
    wb.save(path)
    return str(path)


# 设计图纸形态：单「所在机房」列，ODF 写在「至」的机架列
CAB_HEADER = ["编号", "电缆名称", "电缆规格", "数量(条)", "距离(m)", "走线方式",
              "所在机房", "自", None, None, None, None, "至", None, None, None,
              "提供方", "实施方", "备注"]
CAB_HEADER2 = [None] * 7 + ["机架编号", "虚拟编号", "设备型号", "设备",
                            None, "机架编号", "虚拟编号", "设备型号", "设备"]


def _cab_row(no, name, spec, qty, dist, self_room, self_rack, peer_rack,
             peer_room=None, remark="", peer_device=None):
    row = [no, name, spec, qty, dist, "上走线", self_room,
           self_rack, "v", "H3C", "交换机-1", None,
           peer_rack, "v", "0", peer_device or peer_rack,
           "建设单位", "施工单位", remark]
    if peer_room:
        # 双机房形态：多一列「至.所在机房」
        row[0] = no
    return row


class TestCablingSheetNaming:
    """① sheet 名泛化"""

    @pytest.mark.parametrize("sheet_name", [
        "布线表", "业务布线表", "业务布线表（A3栋3F数据机房01）",
        "带外布线表（A3栋3F数据机房01）", "RASW到GPU布线表-SEG2（A3栋3F数据机房01）",
        "主干布线表", "综合布线表", "线缆清单", "布放表", "跳线表",
    ])
    def test_sheet_name_variants_are_found(self, tmp_path, sheet_name):
        path = _build(tmp_path, {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "交换机", "台", 2]],
            sheet_name: [
                ["知识城A3栋3F数据机房01本期布线"],
                CAB_HEADER,
                CAB_HEADER2,
                _cab_row(1, "单模光纤", "LC-SC,2芯,黄色", 1, 35,
                         "A3栋3F数据机房01", "01-01", "ODF001"),
            ],
        })
        entries = RackParser(path, load_power=False).analyze_cabling()
        assert len(entries) == 1
        assert entries[0]["name"] == "单模光纤"
        assert entries[0]["qty"] == 1

    def test_non_cabling_sheet_is_ignored(self, tmp_path):
        path = _build(tmp_path, {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "交换机", "台", 2]],
            "端口表": [["ODF001", "1", "2"]],
        })
        assert RackParser(path, load_power=False).analyze_cabling() == []


class TestOdfAnywhere:
    """② ODF 标记位置泛化"""

    def test_odf_in_remark_column(self, tmp_path):
        """老装架图把 ODF 写在「备注1」列。"""
        path = _build(tmp_path, {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "交换机", "台", 2]],
            "布线表": [
                ["粤港澳大湾区A2栋四层"],
                ["编号", "线缆名称", "线缆规格", "数量(条)", "距离(m)", "是否同机柜",
                 "自", None, "至", None, "提供方", "实施方", "备注1", "备注2"],
                [None, None, None, None, None, None, "机架编号", "设备", "机架编号", "设备"],
                [1, "单模光纤", "LC-SC,2芯,黄色", 1, 25, "否", "05-01", "SW-1",
                 "03-01", "ODF", "建设单位", "施工单位", "ODF", ""],
            ],
        })
        entries = RackParser(path, load_power=False).analyze_cabling()
        assert len(entries) == 1
        assert entries[0]["spec"] == "LC-SC,2芯,黄色"

    def test_odf_in_peer_rack_and_device_column(self, tmp_path):
        path = _build(tmp_path, {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "交换机", "台", 2]],
            "业务布线表": [
                CAB_HEADER, CAB_HEADER2,
                _cab_row(1, "单模光纤", "LC-SC,2芯,黄色", 2, 35,
                         "A3栋3F数据机房01", "01-01", "ODF002"),
                _cab_row(2, "单模光纤", "LC-SC,2芯,黄色", 1, 40,
                         "A3栋3F数据机房01", "01-02", "01-05", peer_device="光分配架-1"),
            ],
        })
        entries = RackParser(path, load_power=False).analyze_cabling()
        assert len(entries) == 2
        assert sum(e["qty"] for e in entries) == 3

    def test_odf_on_self_side(self, tmp_path):
        """ODF 在「自」侧（从 ODF 出来到设备）也要认。"""
        path = _build(tmp_path, {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "交换机", "台", 2]],
            "业务布线表": [
                CAB_HEADER, CAB_HEADER2,
                _cab_row(1, "单模光纤", "LC-SC,2芯,黄色", 1, 35,
                         "A3栋3F数据机房01", "ODF001", "01-09", peer_device="服务器-1"),
            ],
        })
        entries = RackParser(path, load_power=False).analyze_cabling()
        assert len(entries) == 1


class TestRemarkExclusion:
    """③ 备注作废/无需布放 → 不计"""

    @pytest.mark.parametrize("remark", [
        "方案调整，无需布放，0826", "已取消", "作废", "不实施", "暂不布放",
        "已放弃，改走另一路由", "不再布放", "取消",
    ])
    def test_skip_remarks(self, tmp_path, remark):
        path = _build(tmp_path, {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "交换机", "台", 2]],
            "业务布线表": [
                CAB_HEADER, CAB_HEADER2,
                _cab_row(1, "单模光纤", "LC-SC,2芯,黄色", 1, 35,
                         "A3栋3F数据机房01", "01-01", "ODF001", remark=remark),
            ],
        })
        assert RackParser(path, load_power=False).analyze_cabling() == []

    def test_normal_remark_is_kept(self, tmp_path):
        path = _build(tmp_path, {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "交换机", "台", 2]],
            "业务布线表": [
                CAB_HEADER, CAB_HEADER2,
                _cab_row(1, "单模光纤", "LC-SC,2芯,黄色", 1, 35,
                         "A3栋3F数据机房01", "01-01", "ODF001",
                         remark="南基7750-1，1*100GE"),
            ],
        })
        assert len(RackParser(path, load_power=False).analyze_cabling()) == 1


class TestRackRoomIndex:
    """④.5 机架 → 机房索引：一张表里覆盖多个机房时也要按行判定。

    老装架图的典型形态：一张「布线表」里同时画了 A→B 与 B→A 两段，
    ODF 写在备注列；机房名只出现在其中一段的「至/自」机架单元格里，
    另一段只有机架号 —— 必须靠「网管名称」表的 所属机房/所属机架 反查。
    """

    HEADER = ["编号", "线缆名称", "线缆规格", "数量(条)", "距离(m)", "走线方式",
              "自", None, "至", None, "提供方", "实施方", "备注1", "备注2"]
    HEADER2 = [None] * 6 + ["机架编号", "设备", "机架编号", "设备",
                            None, None, None, None]

    @staticmethod
    def _row(no, self_rack, self_dev, peer_rack, peer_dev):
        return [no, "单模光纤", "LC-SC,2芯,黄色", 1, 25, "上走线",
                self_rack, self_dev, peer_rack, peer_dev,
                "建设单位", "施工单位", "ODF", "在Z*2走线架布放线缆"]

    def _workbook(self, tmp_path, netadmin_rows):
        return _build(tmp_path, {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "交换机", "台", 2]],
            "布线表": [
                ["粤港澳大湾区A2栋"],
                self.HEADER, self.HEADER2,
                # A→B：对端机架格里带机房名
                self._row(1, "15-01", "Spine-1", "A2栋二层综合机房02\n01-08", "Border-Leaf-1"),
                # B→A：本端带机房名，对端只有机架号
                self._row(2, "A2栋二层综合机房02\n01-08", "Border-Leaf-1", "15-01", "Spine-1"),
            ],
            "网管名称": [["序号", "所属机房", "所属机架", "设备名称"]] + netadmin_rows,
        })

    def test_two_sections_are_both_cross_room(self, tmp_path):
        """两段往返都判为跨机房 → 16 条变 8 方向·系统。"""
        path = self._workbook(tmp_path, [
            [1, "A2栋四层综合机房06", "15-01", "Spine-1"],
            [2, "A2栋二层综合机房02", "01-08", "Border-Leaf-1"],
        ])
        p = RackParser(path)
        entries = p.analyze_cabling()
        assert len(entries) == 2
        assert {e["scope"] for e in entries} == {"cross"}
        g = p.odf_summary()[("单模光纤", "lc-sc")]
        assert g["qty_total"] == 2
        assert g["test_qty"] == 1  # 2 条 × 0.5

    def test_ambiguous_rack_is_not_guessed(self, tmp_path):
        """同一机架号在两个机房都有 → 不猜，判出局（×1）。"""
        path = _build(tmp_path, {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "交换机", "台", 2]],
            "布线表": [
                self.HEADER, self.HEADER2,
                self._row(1, "15-01", "Spine-1", "01-08", "Border-Leaf-1"),
            ],
            "网管名称": [
                ["序号", "所属机房", "所属机架", "设备名称"],
                [1, "A2栋四层综合机房06", "15-01", "Spine-1"],
                [2, "A2栋四层综合机房06", "01-08", "Spine-1"],
                [3, "A2栋二层综合机房02", "01-08", "Border-Leaf-1"],
            ],
        })
        g = RackParser(path).odf_summary()[("单模光纤", "lc-sc")]
        assert g["qty_cross"] == 0 and g["qty_out"] == 1
        assert g["test_qty"] == 1

    def test_room_written_in_different_style_still_matches(self, tmp_path):
        """布线表写「A2栋二层综合机房02」，索引表写「A2栋智算中心2层综合机房02」→ 同一机房。"""
        path = _build(tmp_path, {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "交换机", "台", 2]],
            "布线表": [
                self.HEADER, self.HEADER2,
                self._row(1, "15-01", "Spine-1", "01-08", "Border-Leaf-1"),
            ],
            "网管名称": [
                ["序号", "所属机房", "所属机架", "设备名称"],
                [1, "A2栋四层综合机房06", "15-01", "Spine-1"],
                [2, "A2栋智算中心2层综合机房02", "01-08", "Border-Leaf-1"],
            ],
        })
        g = RackParser(path).odf_summary()[("单模光纤", "lc-sc")]
        assert g["qty_cross"] == 1
        assert g["test_qty"] == 0.5


class TestOdfFactor:
    """④ 对测口径：跨机房 ×0.5，对端出局 ×1"""

    def _workbook(self, tmp_path, extra_sheets=None):
        sheets = {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "交换机", "台", 2]],
            "业务布线表（A3栋3F数据机房01）": [
                CAB_HEADER, CAB_HEADER2,
                _cab_row(1, "单模光纤", "LC-SC,2芯,黄色", 4, 35,
                         "A3栋3F数据机房01", "01-01", "ODF001",
                         remark="至A1栋4F综合机房12"),
            ],
            # 两个机房的机架索引表：01-01 两边都有，ODF001 只在机房01
            "机架索引表（A3栋3F数据机房01）": [
                ["机架号", "设备名称"], ["01-01", "SW-1"], ["ODF001", "ODF001"],
            ],
            "机架索引表（A1栋4F综合机房12）": [
                ["机架号", "设备名称"], ["01-01", "SW-2"], ["03-01", "ODF"],
            ],
        }
        sheets.update(extra_sheets or {})
        return _build(tmp_path, sheets)

    def test_peer_room_in_drawing_halves(self, tmp_path):
        """备注点到本图纸的另一个机房 → 两端都在工程内 → 0.5。"""
        summary = RackParser(self._workbook(tmp_path)).odf_summary()
        g = summary[("单模光纤", "lc-sc")]
        assert g["qty_cross"] == 4 and g["qty_out"] == 0
        assert g["test_qty"] == 2

    def test_peer_out_of_scope_keeps_full(self, tmp_path):
        """备注只提到外部局站（南基/客村）→ 对端出局 → ×1。"""
        path = _build(tmp_path, {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "交换机", "台", 2]],
            "业务布线表（A3栋3F数据机房01）": [
                CAB_HEADER, CAB_HEADER2,
                _cab_row(1, "单模光纤", "LC-SC,2芯,黄色", 4, 35,
                         "A3栋3F数据机房01", "01-01", "ODF001", remark="南基7750-1，1*100GE"),
            ],
            "机架索引表（A3栋3F数据机房01）": [["机架号"], ["01-01"], ["ODF001"]],
        })
        g = RackParser(path).odf_summary()[("单模光纤", "lc-sc")]
        assert g["qty_out"] == 4 and g["qty_cross"] == 0
        assert g["test_qty"] == 4

    def test_peer_rack_in_other_room_halves(self, tmp_path):
        """本端从 ODF 出去、对端机架号只属于另一个机房 → 0.5。"""
        path = _build(tmp_path, {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "交换机", "台", 2]],
            "业务布线表（A3栋3F数据机房01）": [
                CAB_HEADER, CAB_HEADER2,
                _cab_row(1, "单模光纤", "LC-SC,2芯,黄色", 2, 35,
                         "A3栋3F数据机房01", "ODF001", "03-07"),
            ],
            "机架索引表（A3栋3F数据机房01）": [["机架号"], ["01-01"], ["ODF001"]],
            "机架索引表（A3栋4F数据机房01）": [["机架号"], ["03-07"]],
        })
        g = RackParser(path).odf_summary()[("单模光纤", "lc-sc")]
        assert g["qty_cross"] == 2
        assert g["test_qty"] == 1

    def test_peer_room_column_halves(self, tmp_path):
        """表内直接有「至.所在机房」列且与自端不同 → 0.5（RASW 形态）。"""
        header = ["序号", "电缆名称", "最长长度(m)", "电缆规格", "数量(条)",
                  "主干长度(m)", "分支加主干总长", "走线方式", "所在机房",
                  "自", None, None, None, "数量(条)", "分支长度(m)", "最长分支",
                  "初始长度(m)", "走线方式", "所在机房", "至", None, None, None,
                  "提供方", "实施方", "备注"]
        header2 = [None] * 9 + ["机架编号", "虚拟编号", "设备型号", "设备", None,
                                None, None, None, None, "所在机房",
                                "机架编号", "虚拟编号", "设备型号", "设备"]
        row = [1, "单模光纤", 35, "LC-SC,2芯,黄色", 6, 3, 35, "上走线", "A3栋3F数据机房01",
               "01-01", "v", "H3C", "SW-1", 6, 32, 32, None, None, "A3栋4F数据机房01",
               "ODF001", "v", "0", "ODF001", "建设单位", "施工单位", ""]
        path = _build(tmp_path, {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "交换机", "台", 2]],
            "RASW到GPU布线表-SEG2（A3栋3F数据机房01）": [header, header2, row],
        })
        g = RackParser(path).odf_summary()[("单模光纤", "lc-sc")]
        assert g["qty_cross"] == 6
        assert g["test_qty"] == 3

    def test_no_cabling_sheet_yields_empty(self, tmp_path):
        path = _build(tmp_path, {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "交换机", "台", 2]],
        })
        assert RackParser(path, load_power=False).odf_summary() == {}


# ── 装架图形态：机房名与机架号写在同一格，图纸里没有功耗表 ──────────
STACK_HEADER = ["编号", "线缆名称", "线缆规格", "数量(条)", "距离(m)", "是否同机柜",
                "自", None, "至", None, "提供方", "实施方", "备注1"]
STACK_HEADER2 = [None] * 6 + ["机架编号", "设备", "机架编号", "设备"]


def _stack_row(no, self_cell, self_dev, peer_cell, peer_dev, remark="ODF"):
    return [no, "单模光纤", "LC-SC,2芯,黄色", 1, 25, "上走线",
            self_cell, self_dev, peer_cell, peer_dev, "建设单位", "施工单位", remark]


class TestRoomInRackCell:
    """机房名藏在「机架编号」格里（`A2栋四层综合机房06\\n15-01`）的图纸。

    这类图纸 sheet 名只叫「布线表」，机房信息全靠正文。若只跑 ODF（load_power=False）
    时建不出机房表，对端机房就识别不出来，跨机房光纤会被全判成出局。
    """

    def test_cross_room_detected_without_power_table(self, tmp_path):
        path = _build(tmp_path, {"布线表": [
            STACK_HEADER, STACK_HEADER2,
            _stack_row(1, "A2栋四层综合机房06\n15-01", "Spine交换机-1",
                       "A2栋二层综合机房02\n01-08", "Border-Leaf交换机-1"),
        ]})
        p = RackParser(path, load_power=False)
        s = p.odf_summary()[("单模光纤", "lc-sc")]
        assert len(p._room_display) == 2  # 机房表由表格正文建立（懒扫描，ODF 时触发）
        assert s["qty_cross"] == 1
        assert s["test_qty"] == 0.5
        assert s["peer_rooms"] == {"A2栋二层综合机房02"}

    def test_rack_index_uses_room_written_in_same_cell(self, tmp_path):
        """同格写明的机房 > 上一行的机房：否则同一机架号会挂到两个机房，
        对端机架反查不唯一，跨机房判定失效。"""
        path = _build(tmp_path, {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "交换机", "台", 2]],
            "机架索引表": [
                ["机架号"],
                ["A2栋四层综合机房06\n15-01"],
                ["A2栋二层综合机房02\n01-08"],
            ],
        })
        idx = RackParser(path, load_power=False)._rack_rooms()
        assert idx["15-01"] == {"A2栋四层综合机房06"}
        assert idx["01-08"] == {"A2栋二层综合机房02"}

    def test_sheet_title_tail_not_part_of_room_name(self, tmp_path):
        """段标题「…机房02本期布线表」只取到机房号，不带表名后缀。"""
        path = _build(tmp_path, {"布线表": [
            ["粤港澳大湾区一体化数据中心A2栋二层综合机房02本期布线表"],
            STACK_HEADER, STACK_HEADER2,
            _stack_row(1, "A2栋二层综合机房02\n01-08", "Border-Leaf交换机-1",
                       "A2栋四层综合机房06\n15-01", "Spine交换机-1"),
        ]})
        p = RackParser(path, load_power=False)
        p.analyze_cabling()  # 懒扫描：ODF 解析时才从正文补机房
        assert set(p._room_display.values()) == {
            "粤港澳大湾区一体化数据中心A2栋二层综合机房02", "A2栋四层综合机房06"}
