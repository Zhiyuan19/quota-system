"""RackParser 泛化能力回归测试。

背景：解析器原先按「老装架图模板」写死（sheet 名只认 设备清单/耗材表/功耗表，
列位置假定 C=单位、D=数量）。换成设计图纸后数量全 0、机房全空、耗材 0 项。
这里锁定泛化后的契约：表头驱动取列、表名模糊匹配、机房从多张表发现并按机房拆分。
"""
import pytest

from app.scripts.generate_budget import RackParser, _norm_device, _room_key


def _build(tmp_path, sheets: dict[str, list[list]]):
    """用 openpyxl 造一个最小 xlsx（sheet 名 → 行列表）。"""
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name[:31])
        for row in rows:
            ws.append(row)
    path = tmp_path / "rack.xlsx"
    wb.save(path)
    return str(path)


class TestRoomKey:
    @pytest.mark.parametrize("a,b", [
        ("A3栋3F数据机房01", "知识城A3栋3楼综合机房01"),
        ("A3栋4F数据机房02", "A3栋四层综合机房02"),
        ("A1栋4F综合机房12", "知识城A1栋4楼综合机房12"),
    ])
    def test_same_room_different_wording(self, a, b):
        assert _room_key(a) == _room_key(b)

    def test_not_a_room(self):
        assert _room_key("机房用电类型：2路UPS（220V交流）PDU规格：……") is None
        assert _room_key("301机房") is None
        assert _room_key("") is None


class TestNormDevice:
    def test_space_and_bracket(self):
        assert _norm_device("GPU 服务器") == _norm_device("gpu服务器")
        assert _norm_device("RDSW（计算网核心交换机)") == _norm_device("RDSW(计算网核心交换机)")


class TestEquipmentLayout:
    """同一份数据，列顺序不同也要读出同样的数量/单位/规格。"""

    def test_design_drawing_layout(self, tmp_path):
        """设计图纸：C=供应商、D=规格型号、H=数量、K=单位。"""
        path = _build(tmp_path, {
            "设备清单": [
                ["序号", "设备名称", "供应商", "规格型号", "设备最大功耗/W",
                 "设备典型功耗/W", "性能及指标", "数量", "根据机房布局建议改成数量",
                 "增加数量", "单位"],
                [1, "GPU 服务器", "阿里", " 平头哥 910E", 14000, 10600, "机架式14U", 479, None, None, "台"],
                [2, "RDSW（计算网核心交换机)", "H3C", "S9850-4C", 2400, 1800, "盒式", 32, None, None, "台"],
            ],
        })
        eqs = RackParser(path).get_equipment()
        assert [e["quantity"] for e in eqs] == [479, 32]
        assert all(e["unit"] == "台" for e in eqs)
        assert eqs[0]["spec"] == "阿里 平头哥 910E"
        assert "14000" not in eqs[0]["spec"]  # 功耗列不能被当成规格

    def test_legacy_layout(self, tmp_path):
        """老装架图：C=单位、D=数量、E=厂家、F=型号。"""
        path = _build(tmp_path, {
            "设备清单": [
                ["序号", "设备名称", "单位", "数量", "厂家", "型号", "配置要求"],
                [1, "25G交换机（裸金属）", "台", 4, "新华三", "S6850-56HF-G", "48×25GE"],
            ],
        })
        eqs = RackParser(path).get_equipment()
        assert len(eqs) == 1
        assert eqs[0]["quantity"] == 4
        assert eqs[0]["unit"] == "台"
        assert eqs[0]["spec"] == "新华三 S6850-56HF-G"


class TestSheetMatching:
    def test_material_sheet_with_room_suffix(self, tmp_path):
        """耗材表叫「本期耗材表-<机房>（一分二）」也要能读，且带机房。"""
        path = _build(tmp_path, {
            "设备清单": [
                ["序号", "设备名称", "单位", "数量", "厂家", "型号"],
                [1, "GPU 服务器", "台", 2, "H3C", "APGC"],
            ],
            "本期耗材表-A3栋3F数据机房01（一分二）": [
                ["知识城A3栋3F数据机房01本期一分二尾纤耗材表"],
                ["序号", "类型", "规格", "单位", "401机房-SEG1", "401机房-SEG4", "总量", "备注"],
                [1, "多模尾纤1分2Y型", "MPO/MTP(FF)-预制主干OM4-8芯", "条", 8, 8, 16, ""],
            ],
        })
        mats = RackParser(path).get_materials()
        assert len(mats) == 1
        assert mats[0]["quantity"] == 16           # 取「总量」列，不是 SEG1
        assert mats[0]["type"] == "多模尾纤1分2Y型"
        assert mats[0]["room"] == "A3栋3F数据机房01"

    def test_total_sheet_uses_total_column(self, tmp_path):
        """总表拆行后总量要等于「正式和预部分总数量」，别把汇总列也加进去。"""
        path = _build(tmp_path, {
            "设备清单": [
                ["序号", "设备名称", "单位", "数量"],
                [1, "GPU 服务器", "台", 1],
            ],
            "本期耗材表总表（一分二除外）": [
                ["知识城A3栋3F_4F和知识城A1栋4F综合"],
                ["序号", "类型", "规格", "单位", "301机房", "302机房", "401机房",
                 "402机房", "预部署部分", "正式机房部分", "正式和预部分总数量", "备注"],
                [1, "多模光纤", "LC-LC,OM3,5m", "条", 24, 17, 12, 6, 40, 59, 99, ""],
            ],
        })
        mats = RackParser(path).get_materials()
        # 301/302/401/402 都在 A3栋（楼层 3/4），预部署部分归 A1栋
        assert {m["room"] for m in mats} == {"A3栋", "A1栋"}
        assert sum(m["quantity"] for m in mats) == 99


    def test_material_sheet_alias_fallback(self, tmp_path):
        """图纸里没有「耗材表」这个名字，叫「主要材料表」也要能读。"""
        path = _build(tmp_path, {
            "设备清单": [
                ["序号", "设备名称", "单位", "数量"],
                [1, "GPU 服务器", "台", 1],
            ],
            "主要材料表": [
                ["本期主要材料"],
                ["序号", "类型", "规格", "单位", "数量"],
                [1, "多模光纤", "LC-LC,5m", "条", 8],
            ],
        })
        mats = RackParser(path).get_materials()
        assert len(mats) == 1
        assert mats[0]["quantity"] == 8


class TestRoomDistribution:
    def _workbook(self, tmp_path):
        return _build(tmp_path, {
            "设备清单": [
                ["序号", "设备名称", "单位", "数量", "厂家", "型号"],
                [1, "GPU 服务器", "台", 4, "H3C", "APGC"],
            ],
            "机架功耗表（A3栋3F数据机房01）": [
                [None, "知识城A3栋3楼综合机房01"],
                ["所属DC舱", "机架号", "上架设备名称", "厂家", "设备型号", "数量", "设备功耗（W）"],
                ["DC1", "01-01", "GPU服务器-1", "H3C", "APGC", 1, 10600],
                ["DC1", "01-02", "GPU服务器-2", "H3C", "APGC", 1, 10600],
            ],
            "机架功耗表（A3栋3F数据机房02）": [
                [None, "知识城A3栋3楼综合机房02"],
                ["所属DC舱", "机架号", "上架设备名称", "厂家", "设备型号", "数量", "设备功耗（W）"],
                ["DC1", "02-01", "GPU服务器-3", "H3C", "APGC", 1, 10600],
                ["DC1", "02-02", "GPU服务器-4", "H3C", "APGC", 1, 10600],
            ],
        })

    def test_split_by_room(self, tmp_path):
        """清单只有总量、机房在机架功耗表里 → 按机房拆行，总量不重不漏。"""
        eqs = RackParser(self._workbook(tmp_path)).get_equipment()
        by_room = {e["room"]: e["quantity"] for e in eqs}
        assert by_room == {"A3栋3F数据机房01": 2, "A3栋3F数据机房02": 2}
        assert sum(e["quantity"] for e in eqs) == 4

    def test_device_name_variants(self, tmp_path):
        """清单「GPU 服务器」↔ 功耗表「GPU服务器-1」靠归一匹配。"""
        p = RackParser(self._workbook(tmp_path))
        dist = p._room_distribution("GPU 服务器")
        assert dist == {"A3栋3F数据机房01": 2, "A3栋3F数据机房02": 2}


class TestTotalSheetByBuilding:
    """总表跨机房 → 按表内机房列拆到「机楼」粒度（不猜具体机房）。

    重点不是某一家的模板，而是各家院写表头的习惯都能认：
    列名可能是 301机房 / 机房301 / 3F-01 / A3栋3F数据机房01 / A3栋，
    数量列里还混着「正式机房部分」「正式和预部分总数量」这种汇总列必须跳过。
    """

    @staticmethod
    def _power(sheet_room, rack):
        return [
            [None, f"知识城{sheet_room}"],
            ["所属DC舱", "机架号", "上架设备名称", "厂家", "设备型号", "数量", "设备功耗（W）"],
            ["DC1", rack, "GPU服务器-1", "H3C", "APGC", 1, 10600],
        ]

    ROOMS = ("A3栋3F数据机房01", "A3栋3F数据机房02", "A3栋4F数据机房01", "A1栋4F综合机房12")

    def _workbook(self, tmp_path, title, header, row, known=True, rooms=None):
        sheets = {
            "设备清单": [
                ["序号", "设备名称", "单位", "数量", "厂家", "型号"],
                [1, "GPU 服务器", "台", 4, "H3C", "APGC"],
            ],
            "耗材表总表": [[title], header, row],
        }
        if known:
            for i, r in enumerate(rooms or self.ROOMS):
                sheets[f"机架功耗表（{r}）"] = self._power(r, f"{i + 1:02d}-01")
        return _build(tmp_path, sheets)

    def _run(self, tmp_path, title, header, row, **kw):
        mats = RackParser(self._workbook(tmp_path, title, header, row, **kw)).get_materials()
        got: dict[str, float] = {}
        for m in mats:
            got[m["room"]] = got.get(m["room"], 0) + m["quantity"]
        return got

    # (说明, 标题, 表头, 数据行, 期望 {机楼: 合计}, 是否有已知机房)
    CASES = [
        pytest.param(
            "301机房 + 预部署部分", "知识城A3栋3F_4F和知识城A1栋4F综合机房12本期耗材表",
            ["序号", "类型", "规格", "单位", "301机房", "302机房", "401机房",
             "预部署部分", "正式机房部分", "正式和预部分总数量"],
            [1, "多模光纤", "LC-LC,5m", "条", 24, 17, 12, 40, 53, 93],
            {"A3栋": 53.0, "A1栋": 40.0},
            True,
            id="room-code-3digit",
        ),
        pytest.param(
            "列名是完整机房名", "A3栋3F_4F本期耗材表总表",
            ["序号", "类型", "规格", "单位", "A3栋3F数据机房01", "A3栋3F数据机房02",
             "A3栋4F数据机房01", "合计"],
            [1, "多模光纤", "LC-LC,5m", "条", 10, 20, 30, 60],
            {"A3栋": 60.0},
            True,
            id="full-room-name",
        ),
        pytest.param(
            "机房号前置 + 其他列", "知识城A3栋3F_4F和知识城A1栋4F综合机房12本期耗材表",
            ["序号", "类型", "规格", "单位", "机房301", "机房401", "其他", "总数量"],
            [1, "多模光纤", "LC-LC,5m", "条", 11, 22, 7, 40],
            {"A3栋": 33.0, "A1栋": 7.0},
            True,
            id="room-code-prefix",
        ),
        pytest.param(
            "3F-01 形态 + 预部署（标题单楼）", "A3栋3F_4F耗材汇总",
            ["序号", "类型", "规格", "单位", "3F-01", "4F-01", "预部署", "总数量"],
            [1, "多模光纤", "LC-LC,5m", "条", 5, 6, 4, 15],
            {"A3栋": 15.0},
            True,
            id="floor-dash-code",
        ),
        pytest.param(
            "列名本身就是机楼", "本期耗材表总表",
            ["序号", "类型", "规格", "单位", "A3栋", "A1栋", "总数量"],
            [1, "多模光纤", "LC-LC,5m", "条", 100, 200, 300],
            {"A3栋": 100.0, "A1栋": 200.0},
            True,
            id="building-column",
        ),
        pytest.param(
            "只有机房序号，靠标题单机楼兜底", "知识城A3栋3F_4F本期耗材表",
            ["序号", "类型", "规格", "单位", "01机房", "02机房", "总数量"],
            [1, "多模光纤", "LC-LC,5m", "条", 8, 9, 17],
            {"A3栋": 17.0},
            False,
            id="no-known-rooms-single-building",
        ),
        pytest.param(
            "无任何楼栋线索 → 数量保留、机房留空", "本期耗材表总表",
            ["序号", "类型", "规格", "单位", "301机房", "401机房", "总数量"],
            [1, "多模光纤", "LC-LC,5m", "条", 3, 4, 7],
            {"": 7.0},
            False,
            id="no-building-hint",
        ),
        pytest.param(
            "楼栋连字符（不带「栋」字）", "A3栋3F_4F和A1栋4F本期耗材表",
            ["序号", "类型", "规格", "单位", "A3-301", "A1-401", "总数量"],
            [1, "多模光纤", "LC-LC,5m", "条", 10, 20, 30],
            {"A3栋": 10.0, "A1栋": 20.0},
            True,
            id="building-dash",
        ),
        pytest.param(
            "机房列带 SEG 分区后缀", "A3栋3F_4F本期耗材表",
            ["序号", "类型", "规格", "单位", "301机房-SEG1", "301机房-SEG2",
             "401机房-SEG1", "总数量"],
            [1, "多模光纤", "LC-LC,5m", "条", 4, 6, 10, 20],
            {"A3栋": 20.0},
            True,
            id="room-with-seg-suffix",
        ),
    ]

    @pytest.mark.parametrize("label,title,header,row,expect,known", CASES)
    def test_naming_variants(self, tmp_path, label, title, header, row, expect, known):
        got = self._run(tmp_path, title, header, row, known=known)
        assert got == expect, f"{label} 拆分结果不符"
        # 拆完的总量必须等于表里的总数量列，不重不漏
        assert abs(sum(got.values()) - row[-1]) < 0.01, f"{label} 总量对不上"

    def test_ambiguous_pending_is_kept_empty(self, tmp_path):
        """标题里提到多个未被机房列覆盖的机楼 → 待归属列不瞎猜，留空但数量照收。"""
        rooms = self.ROOMS + ("A2栋5F综合机房01",)
        got = self._run(
            tmp_path,
            "知识城A3栋3F_4F、A1栋4F综合机房12和A2栋5F综合机房01本期耗材表",
            ["序号", "类型", "规格", "单位", "301机房", "预部署部分", "总数量"],
            [1, "多模光纤", "LC-LC,5m", "条", 10, 5, 15],
            rooms=rooms,
        )
        # 301 只能反查到 A3栋（A2 是 5F 的 01 号房，不冲突）；预部署部分两个候选楼 → 留空
        assert got == {"A3栋": 10.0, "": 5.0}

    def test_same_room_no_in_two_buildings_is_ambiguous(self, tmp_path):
        """两个楼都有「3F 01 号房」→ 301 机房推不出楼栋，也不瞎猜。"""
        rooms = ("A3栋3F数据机房01", "A2栋3F综合机房01")
        got = self._run(
            tmp_path,
            "A3栋3F和A2栋3F本期耗材表",
            ["序号", "类型", "规格", "单位", "301机房", "总数量"],
            [1, "多模光纤", "LC-LC,5m", "条", 10, 10],
            rooms=rooms,
        )
        assert got == {"": 10.0}

    def test_total_sheet_without_room_columns(self, tmp_path):
        """总表没有机房列时不能硬拆，room 留空交给「未指定机房」段。"""
        path = _build(tmp_path, {
            "设备清单": [
                ["序号", "设备名称", "单位", "数量"],
                [1, "GPU 服务器", "台", 2],
            ],
            "本期耗材表总表": [
                ["本期耗材表"],
                ["序号", "类型", "规格", "单位", "数量"],
                [1, "多模光纤", "LC-LC,OM3,5m", "条", 8],
            ],
        })
        mats = RackParser(path).get_materials()
        assert len(mats) == 1
        assert mats[0]["room"] == ""
        assert mats[0]["quantity"] == 8

    def test_total_recognized_by_title_not_only_sheet_name(self, tmp_path):
        """sheet 名叫「耗材表」，但标题行写「…耗材表总表」→ 也要当总表按机楼拆。"""
        path = _build(tmp_path, {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "GPU 服务器", "台", 1]],
            "机架功耗表（A3栋3F数据机房01）": self._power("A3栋3F数据机房01", "01-01"),
            "机架功耗表（A3栋4F数据机房01）": self._power("A3栋4F数据机房01", "02-01"),
            "耗材表": [
                ["知识城A3栋3F_4F本期耗材表总表"],
                ["序号", "类型", "规格", "单位", "301机房", "401机房", "总数量"],
                [1, "多模光纤", "LC-LC,5m", "条", 6, 9, 15],
            ],
        })
        mats = RackParser(path).get_materials()
        assert {m["room"] for m in mats} == {"A3栋"}
        assert sum(m["quantity"] for m in mats) == 15


class TestMissingData:
    def test_zero_quantity_is_kept_but_reported(self, tmp_path, capsys):
        """数量为 0 的条目要保留（交给用户确认），并在日志里点名。"""
        path = _build(tmp_path, {
            "设备清单": [
                ["序号", "设备名称", "单位", "数量", "厂家", "型号"],
                [1, "天基底座管控节点", "台", 0, "阿里", "PF81"],
                [2, "GPU 服务器", "台", 3, "阿里", "APGC"],
            ],
        })
        eqs = RackParser(path).get_equipment()
        assert len(eqs) == 2
        assert "1 项数量为 0" in capsys.readouterr().out


def _material_rows(rows):
    """耗材表最小版式：序号/类型/规格/单位 + 数量列。"""
    return [["序号", "类型", "规格", "单位", "数量"]] + rows


class TestMaterialSheetChoice:
    """多张耗材表（总表 / 分机房表 / 一分二表）的分类与选择规则。"""

    def _workbook(self, tmp_path):
        return _build(tmp_path, {
            "设备清单": [
                ["序号", "设备名称", "单位", "数量"],
                [1, "GPU 服务器", "台", 2],
            ],
            "本期耗材表-A3栋3F数据机房01（一分二除外）": _material_rows([
                [1, "多模光纤", "LC-LC,OM3,5m", "条", 10],
            ]),
            "本期耗材表-A3栋3F数据机房01（一分二）": _material_rows([
                [1, "多模尾纤1分2Y型", "MPO/MTP-OM4-8芯", "条", 4],
            ]),
            "本期耗材表-A3栋3F数据机房02（一分二除外）": _material_rows([
                [1, "多模光纤", "LC-LC,OM3,10m", "条", 6],
            ]),
            "本期耗材表总表（一分二除外）": _material_rows([
                [1, "多模光纤", "LC-LC,OM3,5m", "条", 10],
                [2, "多模光纤", "LC-LC,OM3,10m", "条", 6],
            ]),
            "本期耗材表总表（一分二）": _material_rows([
                [1, "多模尾纤1分2Y型", "MPO/MTP-OM4-8芯", "条", 4],
            ]),
        })

    def test_candidates_classified(self, tmp_path):
        """总表 / 分机房表要分开，且「一分二除外」不能被当成 ODF 表。"""
        cands = RackParser(self._workbook(tmp_path)).material_sheet_candidates()
        by_name = {c["sheet"]: c for c in cands}

        assert by_name["本期耗材表总表（一分二除外）"]["kind"] == "total"
        assert by_name["本期耗材表总表（一分二除外）"]["odf"] is False   # 「除外」≠ ODF
        assert by_name["本期耗材表总表（一分二）"]["odf"] is True

        assert by_name["本期耗材表-A3栋3F数据机房01（一分二除外）"]["kind"] == "room"
        assert by_name["本期耗材表-A3栋3F数据机房01（一分二除外）"]["room"] == "A3栋3F数据机房01"
        # 总表排在最前，方便前端默认勾选
        assert [c["kind"] for c in cands[:2]] == ["total", "total"]

    def test_default_uses_total_sheets_only(self, tmp_path):
        """有总表时默认只算总表：总表是分表的汇总，一起算会翻倍。"""
        p = RackParser(self._workbook(tmp_path))
        cands = p.material_sheet_candidates()
        assert p.resolve_material_sheets(cands) == [
            "本期耗材表总表（一分二除外）", "本期耗材表总表（一分二）",
        ]
        mats = p.get_materials()
        assert len(mats) == 3                       # 2 条非 ODF + 1 条一分二
        assert {m["room"] for m in mats} == {""}     # 总表跨机房，不硬塞一个机房名

    def test_no_total_falls_back_to_all(self, tmp_path):
        """连总表都没有 → 把所有耗材表汇总。"""
        path = _build(tmp_path, {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "GPU 服务器", "台", 1]],
            "本期耗材表-A3栋3F数据机房01（一分二除外）": _material_rows([
                [1, "多模光纤", "LC-LC,OM3,5m", "条", 10]]),
            "本期耗材表-A3栋3F数据机房02（一分二除外）": _material_rows([
                [1, "多模光纤", "LC-LC,OM3,10m", "条", 6]]),
        })
        p = RackParser(path)
        cands = p.material_sheet_candidates()
        assert len(p.resolve_material_sheets(cands)) == 2
        mats = p.get_materials()
        assert len(mats) == 2
        assert {m["room"] for m in mats} == {"A3栋3F数据机房01", "A3栋3F数据机房02"}

    def test_user_selection_wins(self, tmp_path):
        """用户勾了哪几张就只汇总哪几张。"""
        p = RackParser(self._workbook(tmp_path))
        picked = ["本期耗材表-A3栋3F数据机房01（一分二除外）",
                  "本期耗材表-A3栋3F数据机房01（一分二）"]
        mats = p.get_materials(picked)
        assert len(mats) == 2
        assert sum(m["quantity"] for m in mats) == 14
        assert all(m["sheet"] in picked for m in mats)

    def test_invalid_selection_falls_back(self, tmp_path):
        """勾选的 sheet 已不存在（图纸换版）→ 回落默认，不能返回空清单。"""
        p = RackParser(self._workbook(tmp_path))
        mats = p.get_materials(["不存在的耗材表"])
        assert len(mats) == 3


class TestQtyColumnFallback:
    """「总数量」留空、数量填在「数量1」或机房列的行不能丢。"""

    def test_blank_total_falls_back_to_component_columns(self, tmp_path):
        path = _build(tmp_path, {
            "设备清单": [["序号", "设备名称", "单位", "数量"], [1, "GPU 服务器", "台", 1]],
            "本期耗材表-A3栋3F数据机房01（一分二除外）": [
                ["序号", "类型", "规格", "单位", "业务数量", "带外数量", "总数量"],
                [1, "多模光纤", "LC-LC,OM3,5m", "条", 10, 2, 12],
                [2, "扎带", "", "根", 9705.84, None, None],
                [3, "设备标签", "", None, None, None, None],
            ],
        })
        mats = RackParser(path).get_materials()
        by_type = {m["type"]: m["quantity"] for m in mats}
        assert by_type["多模光纤"] == 12          # 主列优先，不做重复累加
        assert by_type["扎带"] == 9705.84         # 主列空 → 回退到「业务数量」
        assert "设备标签" not in by_type          # 全空行仍然跳过


