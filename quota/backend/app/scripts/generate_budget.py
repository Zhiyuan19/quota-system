#!/usr/bin/env python3
"""
装架图 → 表三甲/表三丙 自动生成工具

从装架图 Excel 中提取设备清单和耗材表，
基于预算文件表三甲中学习的映射规律，自动匹配定额，
输出表三甲（工日预算）和表三丙（仪表使用费预算）。

用法:
    python -m app.scripts.generate_budget \\
        --rack "装架图.xlsx" \\
        --output-dir ./output \\
        [--project-name "项目名称"] \\
        [--db data/quota.db] \\
        [--update-rules]
"""
import argparse
import datetime
import json
import re
import sqlite3
import sys
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, Border, Side
from openpyxl.utils import get_column_letter


# ═══════════════════════════════════════════════════════════════
# 第一部分：映射知识库
# ═══════════════════════════════════════════════════════════════

# 设备类型识别（分类器定义在 app.agent.classifier）
from app.agent.classifier import EQUIPMENT_CLASSIFIERS, initial_classify


def extract_project_name(filename: str) -> str:
    """从文件名中智能提取项目名称

    去除扩展名和常见的文件名词缀（装架图、附表、图纸、版本号等），
    尽可能保留纯粹的项目名称。
    """
    name = Path(filename).stem  # 去掉扩展名

    noise_words = {
        "装架图", "施工图", "设计图", "电气图", "系统图", "布线图", "平面图",
        "组网图", "拓扑图", "结构图", "示意图",
        "附表", "附件", "附录",
        "图纸", "草图", "底图",
        "新建设备", "搬迁设备", "拆除设备",
        "最终版", "终稿", "终版", "定稿", "定版",
        "确认版", "提交版", "修订版", "修改版", "调整版", "审核版",
        "初稿", "草案", "送审稿",
        "参考", "备份", "副本",
    }

    # 1. 先去版本号标记（同时也处理装架图20260320v1 中的 v1）
    name = re.sub(r'[_\-\s]*[Vv][\d.]+$', '', name)
    name = re.sub(r'[_\-\s]*版本[\d.]+$', '', name)

    # 2. 循环去尾部噪音词（可能多个叠加：项目_装架图_附表）
    #    也处理噪音词后直接跟日期/数字的情况（装架图20260320 → 装架图去掉）
    prev = None
    while prev != name:
        prev = name
        for w in noise_words:
            # 标准分隔符结尾
            m = re.search(rf'[_\-\s]*{re.escape(w)}\s*$', name)
            if m:
                name = name[:m.start()]
                break
            # 噪音词后紧跟数字（无分隔符，如 装架图20260320）
            m = re.search(rf'[_\-\s]*{re.escape(w)}(?=\d)', name)
            if m:
                name = name[:m.start()]
                break

    # 3. 去开头噪音词（装架图_XX项目 → XX项目）
    prev = None
    while prev != name:
        prev = name
        for w in noise_words:
            m = re.search(rf'^{re.escape(w)}[_\-\s]*', name)
            if m:
                name = name[m.end():]
                break
        else:
            break

    # 4. 切分为 token，过滤掉中间残留的噪音词
    parts = re.split(r'[_\-\s]+', name)
    parts = [p for p in parts if p and p not in noise_words and not re.match(r'^[Vv][\d.]+$', p)]
    name = '_'.join(parts) if any('_' in name for part in parts for _ in [1]) else ' '.join(parts)
    # simpler: join with whatever separator was most common
    # Actually just join with space
    name = ' '.join(parts).strip()

    # 5. 清理残留
    name = name.rstrip('-_ \t.').lstrip('-_ \t.')
    name = re.sub(r'\s+', ' ', name).strip()

    return name if name else "未命名项目"


# ─── 1.2 工序链仅从 DB 加载（无硬编码 fallback）────────────
# 由 app.seed.seed_equipment_mappings() 在启动时自动填充 equipment_mappings 表。

# ─── 1.3 耗材 → 定额映射 ────────────────────────────────────
# (关键词列表, 定额搜索关键词, source_name后缀, 单位)
# 关键词列表为 None 时需动态判断定额
MATERIAL_MAPPINGS = [
    (["多模光纤", "单模光纤"], None, "光纤跳纤布放", "条"),
    (["ROCE", "MPO"], None, "ROCE线缆布放", "条"),
    (["网线", "六类", "RJ45", "管理网线"], "数据电缆 10 芯以下", "数据电缆布放", "百米条"),
    (["理线器"], "安装调测集线器", "理线器安装调测", "台"),
    (["电力电缆", "ZA-RVV"], None, "电力电缆布放", "十米条"),
    # 标签、扎带等小耗材无独立定额，按材料费处理、不生成工日
    (["水晶头", "RJ45头"], "数据电缆 10 芯以下", "网络接头制作", "个"),
    (["铜耳", "铜鼻子", "铜接线端子"], "布放电力电缆.*16mm2以下", "铜接线端子", "个"),
]


# ═══════════════════════════════════════════════════════════════
# 第二部分：定额库查询引擎
# ═══════════════════════════════════════════════════════════════

class QuotaDB:
    """查询定额数据库"""

    def __init__(self, db_path: str):
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row

    @staticmethod
    def _norm(s: str) -> str:
        """去除名称中的空格和换行（数据库中可能存在印刷换行空格）"""
        return s.replace(" ", "").replace("　", "").replace("\n", "").replace("\r", "")

    def search(self, keyword: str, limit: int = 10) -> list[dict]:
        """模糊搜索定额条目（忽略名称中的空格和换行）

        支持 .* 作为通配符（零或多个任意字符），用于放绑光纤/电力电缆等动态定额名。
        """
        norm_kw = self._norm(keyword)
        has_wildcard = ".*" in norm_kw
        if has_wildcard:
            parts = [p for p in norm_kw.split(".*") if p]
        cursor = self.conn.execute(
            "SELECT id, quota_no, name, unit, skilled_labor_days, unskilled_labor_days "
            "FROM quota_entries ORDER BY quota_no"
        )
        results = []
        for r in cursor.fetchall():
            name_clean = self._norm(r["name"])
            if has_wildcard:
                pos = 0
                match = True
                for p in parts:
                    idx = name_clean.find(p, pos)
                    if idx == -1:
                        match = False
                        break
                    pos = idx + len(p)
                if match:
                    results.append(dict(r))
            elif norm_kw in name_clean or norm_kw in r["quota_no"]:
                results.append(dict(r))
            if len(results) >= limit:
                break
        return results

    def get_by_no(self, quota_no: str) -> dict | None:
        cursor = self.conn.execute(
            "SELECT id, quota_no, name, unit, skilled_labor_days, unskilled_labor_days "
            "FROM quota_entries WHERE quota_no = ?", (quota_no,))
        r = cursor.fetchone()
        return dict(r) if r else None

    def get_machines(self, quota_id: int) -> list[dict]:
        """查定额的机械仪表费"""
        cursor = self.conn.execute(
            "SELECT machine_name, unit_price, quantity, unit, fee_type "
            "FROM quota_machines WHERE quota_id = ?", (quota_id,))
        return [dict(r) for r in cursor.fetchall()]

    def close(self):
        self.conn.close()

    def find_best_quota(self, keyword: str) -> dict | None:
        """搜索最佳匹配定额（按关键词在名称中位置排序）"""
        results = self.search(keyword, limit=10)
        if not results:
            return None
        norm_kw = self._norm(keyword)
        has_wildcard = ".*" in norm_kw
        if has_wildcard:
            parts = [p for p in norm_kw.split(".*") if p]
            first_part = parts[0] if parts else ""

        def sort_key(r):
            norm_name = self._norm(r["name"])
            if has_wildcard:
                pos = norm_name.find(first_part) if first_part else 0
                return (pos if pos >= 0 else 999, -len(norm_name))
            pos = norm_name.find(norm_kw)
            # 名称相同位置优先选择 TSY 系列定额（传输工程优先于通信设备）
            series_priority = 0 if r["quota_no"].startswith("TSY") else 1
            return (pos if pos >= 0 else 999, series_priority, len(r["name"]))
        results.sort(key=sort_key)
        return results[0]

    def load_process_chains(self) -> tuple[dict, dict] | None:
        """从 equipment_mappings 表加载工序链，返回 (install_chains, demolition_chains)

        install_chains: {eq_type: [{"conditions": str, "steps": [step]}, ...]}
        demolition_chains: 同上
        """
        try:
            cursor = self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='equipment_mappings'"
            )
            if not cursor.fetchone():
                return None
            # 确保 conditions 列存在
            try:
                rows = self.conn.execute(
                    "SELECT equipment_type, grade, conditions, process_name, quota_no, unit, "
                    "per_device, factor, sort_order, is_demolition, step_type "
                    "FROM equipment_mappings ORDER BY equipment_type, sort_order"
                ).fetchall()
            except Exception:
                # 兼容旧表（无 conditions 列）
                rows = self.conn.execute(
                    "SELECT equipment_type, grade, process_name, quota_no, unit, "
                    "per_device, factor, sort_order, is_demolition, step_type "
                    "FROM equipment_mappings ORDER BY equipment_type, sort_order"
                ).fetchall()
            if not rows:
                return None

            # 按 (equipment_type, conditions) 分组
            groups = {}
            for r in rows:
                r = dict(r)
                cond_str = (r.get("conditions") or "").strip()
                # 旧数据兼容：conditions 为空时从 grade 推导
                if not cond_str or cond_str == "{}":
                    grade = (r["grade"] or "").strip()
                    cond_str = json.dumps({"grade": grade}) if grade else "{}"
                key = (r["equipment_type"], cond_str, r["is_demolition"])
                step = {
                    "quota_no": r["quota_no"],
                    "suffix": r["process_name"],
                    "unit": r["unit"],
                    "per_device": r["per_device"],
                    "step_type": r.get("step_type", "") or "",
                }
                if r["factor"] != 1.0:
                    step["factor"] = r["factor"]
                groups.setdefault(key, []).append(step)

            install_chains = {}
            demolition_chains = {}
            for (eq_type, cond_str, is_demo_raw), steps in groups.items():
                entry = {"conditions": cond_str, "steps": steps}
                if is_demo_raw:
                    demolition_chains.setdefault(eq_type, []).append(entry)
                else:
                    install_chains.setdefault(eq_type, []).append(entry)

            total = sum(len(v) for v in install_chains.values()) + sum(len(v) for v in demolition_chains.values())
            print(f"  [设备映射] 已从数据库加载 {total} 条工序链")
            return install_chains, demolition_chains
        except Exception as e:
            print(f"  [设备映射] 数据库加载失败: {e}")
            return None

    def load_material_mappings(self) -> list[dict] | None:
        """从 material_mappings 表加载耗材映射规则（直接 quota_no 映射）"""
        try:
            cursor = self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='material_mappings'"
            )
            if not cursor.fetchone():
                return None
            # 检查新 schema（有 material_type 列）
            cols = [row[1] for row in self.conn.execute(
                "PRAGMA table_info(material_mappings)"
            ).fetchall()]
            if "material_type" in cols:
                # 兼容有/无 length_condition 列的 schema
                has_odf = "odf" in cols
                select_cols = "material_type, spec_condition, length_condition, process_name, quota_no, unit, sort_order"
                if has_odf:
                    select_cols += ", odf"
                else:
                    select_cols += ", 'no' as odf"
                if "length_condition" in cols:
                    rows = self.conn.execute(
                        f"SELECT {select_cols} FROM material_mappings ORDER BY material_type, sort_order"
                    ).fetchall()
                else:
                    rows = self.conn.execute(
                        f"SELECT {select_cols}, '' as length_condition FROM material_mappings ORDER BY material_type, sort_order"
                    ).fetchall()
            else:
                # 旧 schema 兼容
                return None
            if not rows:
                return None
            print(f"  [耗材映射] 已从数据库加载 {len(rows)} 条映射规则")
            return [dict(r) for r in rows]
        except Exception as e:
            print(f"  [耗材映射] 加载失败: {e}")
            return None


# ═══════════════════════════════════════════════════════════════
# 第三部分：装架图解析器
# ═══════════════════════════════════════════════════════════════

# ── 机房/楼层位置关键词（用于从sheet名/备注推断机房）──
FLOOR_KEYWORDS = ["一楼", "二楼", "三楼", "四楼", "五楼",
                   "一层", "二层", "三层", "四层", "五层",
                   "1F", "2F", "3F", "4F", "5F",
                   "1层", "2层", "3层", "4层", "5层"]
BUILDING_KEYWORDS = ["A1栋", "A2栋", "A3栋"]


def _extract_room_name(header: str) -> str:
    """从'xxx本期耗材表'或'xxx耗材表'提取机房完整名称"""
    name = re.sub(r'本期耗材表.*$', '', header).strip()
    name = re.sub(r'耗材表.*$', '', name).strip()
    return name


def _find_floor_keyword(text: str) -> str:
    """从文本中提取楼层/位置关键词"""
    for kw in FLOOR_KEYWORDS:
        if kw in text:
            return kw
    return ""


def _find_building_keyword(text: str) -> str:
    """从文本中提取楼栋关键词"""
    for kw in BUILDING_KEYWORDS:
        if kw in text:
            return kw
    return ""


class RackParser:
    """解析装架图 Excel 文件"""

    def __init__(self, filepath: str):
        self.filepath = filepath
        self.xls = pd.ExcelFile(filepath)
        self._wb = None  # lazy load for hidden row detection
        self._known_rooms: dict[str, str] = {}  # floor_kw → full_room_name
        self._device_room_map: dict[str, dict] = {}  # device_name → {room, status, rack}
        self._discover_rooms()
        self._parse_power_table()

    def _get_hidden_rows(self, sheet_name: str) -> set[int]:
        """返回 sheet 中被隐藏/折叠的行号集合（0-based）"""
        if self._wb is None:
            from openpyxl import load_workbook
            self._wb = load_workbook(self.filepath, read_only=False, data_only=True)
        ws = self._wb[sheet_name]
        hidden = set()
        for row_num, dim in ws.row_dimensions.items():
            if dim.hidden:
                hidden.add(row_num - 1)  # openpyxl 1-based → 0-based
        return hidden

    def _discover_rooms(self):
        """从耗材表区域标题自动发现所有机房名称"""
        if "耗材表" not in self.xls.sheet_names:
            return
        df = pd.read_excel(self.filepath, sheet_name="耗材表", header=None)
        for _, row in df.iterrows():
            col0 = str(row.iloc[0]) if pd.notna(row.iloc[0]) else ""
            if "耗材表" in col0:
                room = _extract_room_name(col0)
                if room:
                    kw = _find_floor_keyword(col0)
                    if kw:
                        self._known_rooms[kw] = room
                    # 也存一份完整的房间名→自身
                    self._known_rooms[room] = room

    def _parse_power_table(self):
        """解析功耗表，建立 设备名称→(机房, 状态) 映射"""
        if "功耗表" not in self.xls.sheet_names:
            return
        df = pd.read_excel(self.filepath, sheet_name="功耗表", header=None)
        current_room = ""
        in_data = False

        for _, row in df.iterrows():
            col0 = str(row.iloc[0]) if pd.notna(row.iloc[0]) else ""
            col1 = str(row.iloc[1]) if len(row) > 1 and pd.notna(row.iloc[1]) else ""

            # 机房标题行
            if ("机房" in col0 or ("层" in col0 and "栋" in col0)) and len(col0) > 5:
                current_room = col0.strip()
                continue

            # 列头行 → 开始数据区
            if "机柜编号" in col0:
                in_data = True
                continue

            if not in_data or not col1:
                continue
            if col1 in ("设备", "厂家型号", "数量", "单位", ""):
                continue

            # 备注列：检查最后几列中的状态关键词
            status = ""
            for ci in range(max(10, len(row) - 5), len(row)):
                v = str(row.iloc[ci]) if pd.notna(row.iloc[ci]) else ""
                for s in ["新增设备", "原有设备", "搬迁设备", "相关设备"]:
                    if s in v:
                        status = s
                        break

            self._device_room_map[col1.strip()] = {
                "room": current_room,
                "status": status,
                "rack": col0.strip() if col0.strip() else "",
            }

    def _lookup_device_room(self, device_name: str) -> str:
        """从功耗表查询设备所在机房"""
        if not device_name:
            return ""

        # 1. 精确匹配
        if device_name in self._device_room_map:
            return self._device_room_map[device_name]["room"]

        # 2. 子串匹配：设备名出现在功耗表条目中
        for name, info in self._device_room_map.items():
            if device_name in name:
                return info["room"]

        # 3. 设备名含功耗表中的条目
        for name, info in self._device_room_map.items():
            if name in device_name:
                return info["room"]

        # 4. 去掉末尾序号再试（-1, -2 等）
        base = re.sub(r'[-–—/\\][\d]+.*$', '', device_name).strip()
        if base != device_name:
            for name, info in self._device_room_map.items():
                if base in name or name in base:
                    return info["room"]

        return ""

    @staticmethod
    def _floors_match(a: str, b: str) -> bool:
        mapping = {
            "二楼": ["二楼", "二层", "2楼", "2层", "2F"],
            "三楼": ["三楼", "三层", "3楼", "3层", "3F"],
            "四楼": ["四楼", "四层", "4楼", "4层", "4F"],
            "五楼": ["五楼", "五层", "5楼", "5层", "5F"],
        }
        for equivalents in mapping.values():
            if a in equivalents and b in equivalents:
                return True
        # 也处理 a/b 直接一样
        return a == b

    def _match_room(self, hint: str) -> str:
        """用位置关键词匹配已发现的机房名；无匹配返回空"""
        if not hint:
            return ""
        # 1. 完全匹配
        if hint in self._known_rooms:
            return self._known_rooms[hint]
        # 2. 已知房间关键词出现在hint中（如 "二层" in "二楼交换机"）
        for kw, room in self._known_rooms.items():
            if kw and len(kw) > 1 and kw in hint:
                return room
        # 3. 同楼层不同写法匹配（"二楼" ↔ "二层"）
        hint_floor = _find_floor_keyword(hint)
        if hint_floor:
            for kw, room in self._known_rooms.items():
                kw_floor = _find_floor_keyword(kw)
                if kw_floor and self._floors_match(hint_floor, kw_floor):
                    return room
        # 4. 楼栋匹配
        hint_building = _find_building_keyword(hint)
        if hint_building:
            for kw, room in self._known_rooms.items():
                if hint_building in kw:
                    return room
        return ""

    def _infer_room(self, source: str, device_name: str = "", fallback: str = "通用") -> str:
        """从来源文本（sheet名/备注）推断机房，优先查功耗表"""
        # 1. 优先从功耗表查询设备位置
        if device_name:
            room = self._lookup_device_room(device_name)
            if room:
                return room

        if not source:
            return fallback

        # 2. sheet名/备注中的楼层关键词匹配
        kw = _find_floor_keyword(source)
        if kw:
            matched = self._match_room(kw)
            if matched:
                return matched
        bk = _find_building_keyword(source)
        if bk:
            matched = self._match_room(bk)
            if matched:
                return matched
        return fallback

    def get_equipment(self) -> list[dict]:
        """解析设备清单"""
        if "设备清单" not in self.xls.sheet_names:
            print("  [警告] 未找到 '设备清单' sheet")
            return []

        df = pd.read_excel(self.filepath, sheet_name="设备清单", header=None)
        hidden_rows = self._get_hidden_rows("设备清单")
        equipments = []
        current_category = ""

        for idx, row in df.iterrows():
            if idx in hidden_rows:
                continue
            vals = [str(v).strip() for v in row if pd.notna(v)]
            row_text = " ".join(vals)

            if not row_text.strip() or "序号" in row_text[:10]:
                continue

            cat_match = re.match(r"(\d+)\.(.+)", row_text)
            if cat_match:
                current_category = cat_match.group(2).strip()
                continue

            col0 = str(row.iloc[0]) if pd.notna(row.iloc[0]) else ""
            col1 = str(row.iloc[1]) if len(row) > 1 and pd.notna(row.iloc[1]) else ""
            col2 = str(row.iloc[2]) if len(row) > 2 and pd.notna(row.iloc[2]) else ""
            col3 = str(row.iloc[3]) if len(row) > 3 and pd.notna(row.iloc[3]) else ""
            col4 = str(row.iloc[4]).strip() if len(row) > 4 and pd.notna(row.iloc[4]) else ""
            col5 = str(row.iloc[5]).strip() if len(row) > 5 and pd.notna(row.iloc[5]) else ""

            if re.match(r"^\d+$", col0):
                # 检查备注列（col6+）是否含机房信息
                remarks = ""
                for ci in range(6, min(len(row), 10)):
                    if pd.notna(row.iloc[ci]):
                        remarks += str(row.iloc[ci])
                room = self._infer_room(remarks, device_name=col1) if remarks.strip() else ""

                # spec = 厂家 + 型号（简洁展示），raw_spec = 完整行用于工具匹配
                spec = f"{col4} {col5}".strip() if col4 or col5 else row_text

                equipments.append({
                    "name": col1,
                    "spec": spec,
                    "raw_spec": row_text,
                    "category": current_category,
                    "unit": col2,
                    "quantity": self._parse_qty(col3),
                    "room": room,
                })

        print(f"  [设备清单] {len(equipments)} 项")
        return equipments

    def get_materials(self) -> list[dict]:
        """解析耗材表所有区域，每条耗材带room字段"""
        if "耗材表" not in self.xls.sheet_names:
            print("  [警告] 未找到 '耗材表' sheet")
            return []

        df = pd.read_excel(self.filepath, sheet_name="耗材表", header=None)
        hidden_rows = self._get_hidden_rows("耗材表")
        materials = []
        in_header = True
        current_room = ""

        for idx, row in df.iterrows():
            if idx in hidden_rows:
                continue
            col0 = str(row.iloc[0]) if pd.notna(row.iloc[0]) else ""
            col1 = str(row.iloc[1]) if len(row) > 1 and pd.notna(row.iloc[1]) else ""
            col2 = str(row.iloc[2]) if len(row) > 2 and pd.notna(row.iloc[2]) else ""
            col3 = str(row.iloc[3]) if len(row) > 3 and pd.notna(row.iloc[3]) else ""

            # 空行跳过
            if not col0.strip():
                continue

            # 区域标题行（如"xxx耗材表"）→ 记录机房名
            if "耗材表" in col0:
                current_room = _extract_room_name(col0)
                in_header = True
                continue

            # 表头行 → 结束表头状态
            if "序号" in col0 and "类型" in col1:
                in_header = False
                continue

            if in_header:
                continue

            # 跳过小计行（序号=0）
            if col0 == "0" or not re.match(r"^\d+$", col0):
                continue

            qty = 0
            for ci in range(4, min(len(row), 6)):
                v = row.iloc[ci]
                if pd.notna(v):
                    try:
                        qty = float(v)
                        if qty > 0:
                            break
                    except (ValueError, TypeError):
                        pass

            if qty <= 0:
                continue

            materials.append({
                "type": col1.strip(),
                "spec": col2.strip(),
                "unit": col3.strip(),
                "quantity": qty,
                "room": current_room,
            })

        print(f"  [耗材表] {len(materials)} 项")
        return materials

    # ── 已知的设备专用sheet（不在设备清单中的设备）──────────
    # sheet名 → (设备分类, 设备行号)
    DEVICE_SHEETS = {
        "IPS": ("security", 1),
        "抗D": ("security", 1),
        "EU": ("optical_protector", 1),
        "存储阵列": ("storage", 1),
    }

    @staticmethod
    def _is_device_name(name: str) -> bool:
        """判断一个值是否为设备名（而非规格参数/型号/单位）"""
        raw = name.strip()
        device_kws = ["交换机", "路由", "服务器", "IPS", "抗D", "存储",
                      "保护器", "磁盘阵列", "板卡", "防火墙", "理线器",
                      "配电", "PDU", "机架", "Roce", "ROCE"]
        if any(kw in raw for kw in device_kws):
            return True
        # 纯规格值 (尺寸/重量/功率等) 排除
        if re.search(r'(mm|Kg|kg|w|W|A$|V$|℃)', raw):
            return False
        # 厂商名+型号（无设备关键词）→ 非设备名（需在 name-≠pattern 前检查）
        manufacturers = ["华为", "新华三", "H3C", "迪普", "光隆", "中兴", "Cisco"]
        if any(raw.startswith(m) for m in manufacturers) and not any(kw in raw for kw in device_kws + ["机架"]):
            return False
        # 模式: 名称-序号 (如 Border-Leaf交换机-1, 25G交换机-1)
        if re.match(r'^[一-龥A-Za-z][^ ]*-[\d]+', raw):
            return True
        # 单字/单属性排除 (是/否/无/交流/国标/前后通风 等)
        generic_words = {"是", "否", "无", "交流", "国标", "直流", "前", "后",
                         "前后", "有", "支架", "托盘", "不支持"}
        if raw in generic_words:
            return False
        if len(raw) <= 2:
            return False
        return False

    def scan_all_sheets(self, existing_names: set | None = None) -> list[dict]:
        """扫描所有sheet的标题行，提取设备清单中未列出的设备"""
        extra_equip = []
        existing = existing_names or set()
        seen_devices = set()

        for sn in self.xls.sheet_names:
            if sn in ("设备清单", "耗材表", "修改说明", "组网", "机房平面图",
                       "功耗表", "引用表", "布线表", "服务器端口", "长度底表",
                       "风冷舱功耗表", "机柜正视图", "机柜正视图（搬迁拆除）",
                       "网管名称", "2台Spine交换机搬迁前后对照表",
                       "设备规格"):
                continue

            try:
                df = pd.read_excel(self.filepath, sheet_name=sn, header=None)
            except Exception:
                continue

            # 确定标题行
            cat, title_row = self.DEVICE_SHEETS.get(sn, ("switch", 1))

            for try_row in range(min(title_row, 3), min(title_row + 2, 6)):
                if try_row >= len(df):
                    continue
                device_vals = [str(v).strip() for v in df.iloc[try_row] if pd.notna(v)]
                if not device_vals:
                    continue
                # 检查是否为设备标题行（含设备关键词）
                if not any(kw in " ".join(device_vals) for kw in
                          ["交换机", "路由", "IPS", "抗D", "存储", "机架", "保护器", "服务器"]):
                    continue

                # 按 3-4 个值一组拆分（name, model, location, [status]）
                groups = []
                i = 0
                while i < len(device_vals):
                    v = device_vals[i]
                    # 机架号单独成组时作为前一设备的location
                    if "机架" in v and groups:
                        groups[-1]["location"] = v
                        i += 1
                        continue
                    # 楼层/机房/建筑位置
                    if re.search(r'栋|号楼|层$|机房|室$|位$|列$|列头柜', v) and groups:
                        groups[-1]["location"] = v
                        i += 1
                        continue
                    # "本期利旧"/"利旧搬迁"/"本期新增" 等状态标记
                    if "利旧" in v or "新增" in v or "搬迁" in v:
                        if groups:
                            groups[-1]["status"] = v
                        i += 1
                        continue
                    # 非设备名（型号/规格/纯厂商名）
                    if not self._is_device_name(v):
                        if groups:
                            # 已有设备 → 作为model
                            groups[-1]["model"] = v
                        # 无设备 → 纯model行，跳过整行
                        i += 1
                        continue
                    # 新设备条目
                    groups.append({"name": v, "model": "", "location": "", "status": ""})
                    i += 1

                for g in groups:
                    name = g["name"].split("\n")[0].strip()
                    if not name:
                        continue
                    # 跳过已在设备清单中的设备
                    if any(existing_name in name or name in existing_name for existing_name in existing):
                        continue
                    dedup_key = re.sub(r'\s+', ' ', name).strip()
                    if dedup_key in seen_devices:
                        continue
                    # 跳过 利旧 设备（不需要新安装）
                    if "利旧" in g.get("status", "") and "搬迁" not in g.get("status", ""):
                        continue

                    seen_devices.add(dedup_key)
                    category = cat
                    # 从sheet名推断分类（仅为元数据标记，实际分类由 classify_equipment 完成）
                    if category == "switch" and "路由" in name:
                        category = "router"
                    elif category == "switch" and "Spine" in name:
                        category = "switch"

                    extra_equip.append({
                        "name": name,
                        "spec": f"来源Sheet: {sn}",
                        "category": category,
                        "unit": "台",
                        "quantity": 1,
                        "room": self._infer_room(sn, device_name=name),
                        "_from_sheet": sn,
                    })

        if extra_equip:
            print(f"  [额外设备] 从 {len(set(e['_from_sheet'] for e in extra_equip))} 个sheet中提取 {len(extra_equip)} 项")

        return extra_equip

    def get_relocation_equipment(self) -> list[dict]:
        """解析搬迁/拆除信息，返回需拆除的设备列表"""
        demo_items = []

        # 来源A: 2台Spine交换机搬迁前后对照表
        if "2台Spine交换机搬迁前后对照表" in self.xls.sheet_names:
            df = pd.read_excel(self.filepath, sheet_name="2台Spine交换机搬迁前后对照表", header=None)
            for _, row in df.iterrows():
                col0 = str(row.iloc[0]) if len(row) > 0 and pd.notna(row.iloc[0]) else ""
                if col0.isdigit() and int(col0) > 0:
                    name_before = str(row.iloc[4]) if len(row) > 4 and pd.notna(row.iloc[4]) else ""
                    if name_before:
                        loc = str(row.iloc[2]) if len(row) > 2 else ""
                        demo_items.append({
                            "name": name_before.strip().split("\n")[0],
                            "quantity": 1,
                            "location": loc,
                            "room": self._infer_room(str(row.iloc[1]) + loc, device_name=name_before) if len(row) > 1 else "",
                        })

        # 来源B: 各设备sheet中的"利旧搬迁"标记
        for sn in self.xls.sheet_names:
            if sn in ("设备清单", "耗材表", "机柜正视图（搬迁拆除）", "2台Spine交换机搬迁前后对照表",
                       "修改说明", "组网", "机房平面图", "布线表"):
                continue
            try:
                df = pd.read_excel(self.filepath, sheet_name=sn, header=None)
            except Exception:
                continue
            for try_row in range(1, 4):
                if try_row >= len(df):
                    continue
                vals = [str(v).strip() for v in df.iloc[try_row] if pd.notna(v)]
                if not vals:
                    continue
                if any("利旧搬迁" in v for v in vals):
                    for v in vals:
                        if any(kw in v for kw in ["交换机", "路由"]) and "利旧" not in v and "搬迁" not in v:
                            name = v.split("\n")[0].strip()
                            demo_items.append({"name": name, "quantity": 1, "location": "", "room": self._infer_room(sn, device_name=name)})
                break

        # 来源C: 机柜正视图（搬迁拆除）- 扫描"搬迁至"标记
        if "机柜正视图（搬迁拆除）" in self.xls.sheet_names:
            df = pd.read_excel(self.filepath, sheet_name="机柜正视图（搬迁拆除）", header=None)
            for _, row in df.iterrows():
                vals = [str(v).strip() for v in row if pd.notna(v)]
                for v in vals:
                    if "搬迁至" in v:
                        break  # 标记找到，但具体设备在上一行（complex parsing skipped for now）

        # 去重合并相同设备
        from collections import Counter
        name_counts = Counter(d["name"] for d in demo_items)
        seen = set()
        unique = []
        for d in demo_items:
            if d["name"] not in seen:
                seen.add(d["name"])
                d["quantity"] = name_counts[d["name"]]
                unique.append(d)

        if unique:
            print(f"  [拆除设备] {len(unique)} 种设备，共 {sum(d['quantity'] for d in unique)} 台")
            for d in unique:
                print(f"    {d['name']} x {d['quantity']}")

        return unique

    @staticmethod
    def _parse_qty(val) -> float:
        try:
            v = float(val)
            return v if v > 0 else 0
        except (ValueError, TypeError):
            return 0


# ═══════════════════════════════════════════════════════════════
# 第四部分：分类与映射生成器
# ═══════════════════════════════════════════════════════════════

# 接口板/接口母板安装定额步骤（工程量直接从用户填的板卡总数取）
BOARD_TOTAL_STEPS = {"TSY3-033", "TSY3-023"}


class MappingGenerator:
    """设备和材料的分类、定额匹配、映射生成"""

    def __init__(self, db: QuotaDB):
        self.db = db
        self.mappings: list[dict] = []  # 最终映射结果（含定额信息）
        self.unmatched: list[str] = []  # 未匹配项记录
        # 从数据库加载工序链
        db_chains = db.load_process_chains()
        self.install_chains: dict[str, list[dict]] = {}
        self.demolition_chains: dict[str, list[dict]] = {}
        if db_chains is not None:
            self.install_chains, self.demolition_chains = db_chains
        if not self.install_chains:
            print("  [错误] equipment_mappings 表为空或加载失败，无法生成预算")
            sys.exit(1)

        # 从数据库加载耗材映射规则
        self.material_mappings = db.load_material_mappings()

    @staticmethod
    def _matches_conditions(conditions_str: str, equipment: dict) -> bool:
        """检查设备确认数据是否满足映射条件的全部约束"""
        if not conditions_str or conditions_str == "{}":
            return True
        try:
            conditions = json.loads(conditions_str)
        except (json.JSONDecodeError, TypeError):
            return True
        for key, expected_value in conditions.items():
            actual_value = equipment.get(key, "")
            if str(actual_value).strip() != str(expected_value).strip():
                return False
        return True

    # ── 规格解析工具 ──

    @staticmethod
    def extract_length_from_spec(spec: str) -> int | None:
        """从耗材规格中提取长度（米）"""
        m = re.search(r'(\d+)\s*m(?!m)', spec.strip())
        if m:
            return int(m.group(1))
        return None

    @staticmethod
    def extract_cable_section(spec: str) -> str | None:
        """从电力电缆规格提取截面积 '3×16mm²' → '16mm²'"""
        m = re.search(r'(\d+)\s*mm', spec)
        if m:
            return m.group(0)
        return None

    # ── 设备映射 ──

    def process_equipment(self, equipments: list[dict]):
        for eq in equipments:
            if not eq.get("include_in_budget", True):
                print(f"    ⏭️ 跳过不计工程量: {eq['name']}")
                continue

            # 优先使用用户确认的 equipment_type，没有则自动分类
            eq_type = eq.get("equipment_type")
            grade = eq.get("grade", "")
            if not eq_type:
                result = initial_classify(eq["name"])
                if not result:
                    self.unmatched.append(f"设备无法分类: {eq['name']}")
                    continue
                eq_type, grade = result

            # 安装和调测独立因子
            install_method = eq.get("install_method", "工程队安装")
            cm = eq.get("commissioning_method") or ""
            commission_factor = 0.3 if cm in ("厂家调测", "厂家直装") else 1.0
            # 服务器/路由器调测定额已是配合调测的完整工日，不额外打折
            if eq_type in ("server", "router"):
                commission_factor = 1.0
            install_factor = 0.3 if install_method == "厂家直装" else 1.0
            if install_method == "厂家直装":
                print(f"    ⏭️ 厂家安装，安装工日×{int(install_factor*100)}%: {eq['name']}")
            if cm in ("厂家调测", "厂家直装"):
                print(f"    ⏭️ 厂家调测，调测工日×{int(commission_factor*100)}%: {eq['name']}")

            # 遍历该设备类型的工序链，按 conditions 匹配
            chain = None
            for candidate in self.install_chains.get(eq_type, []):
                if self._matches_conditions(candidate["conditions"], eq):
                    chain = candidate["steps"]
                    break
            if not chain:
                self.unmatched.append(f"设备无工序链: {eq['name']} (type={eq_type})")
                continue

            for step in chain:
                quota = self.db.get_by_no(step["quota_no"])
                if not quota:
                    self.unmatched.append(f"定额编号不存在: {step['quota_no']} (来自 {eq['name']})")
                    continue

                qty = eq["quantity"]
                if step.get("quota_no") in BOARD_TOTAL_STEPS and eq.get("board_total"):
                    qty = eq["board_total"]
                elif "per_device" in step:
                    qty = eq["quantity"] * step["per_device"]

                # 根据 step_type 判断步骤类型，应用对应因子
                st = step.get("step_type", "")
                if not st:
                    # 兼容旧数据（无 step_type 时通过名称判断）
                    suffix = step.get("suffix") or quota["name"]
                    st = "commission" if "调测" in suffix else "install"
                if st == "commission":
                    factor = commission_factor
                else:
                    factor = install_factor

                self.mappings.append({
                    "source_name": eq["name"],
                    "source_category": eq_type,
                    "quota_no": quota["quota_no"],
                    "quota_name": quota["name"],
                    "_install_factor": factor if factor < 1 else None,
                    "unit": step["unit"],
                    "quantity": qty,
                    "skilled_days": round((quota["skilled_labor_days"] or 0) * factor, 4),
                    "unskilled_days": round((quota["unskilled_labor_days"] or 0) * factor, 4),
                    "room": eq.get("room", ""),
                })

    # ── 拆除设备映射 ──

    def process_demolition(self, items: list[dict]):
        """生成拆除定额映射"""
        for item in items:
            eq_type = item.get("equipment_type")
            if not eq_type:
                result = initial_classify(item["name"])
                if not result:
                    self.unmatched.append(f"拆除设备无法分类: {item['name']}")
                    continue
                eq_type = result[0]

            # 优先从拆除链匹配，回退到安装链
            chain = None
            use_install_chain = False
            for candidate in self.demolition_chains.get(eq_type, []):
                if self._matches_conditions(candidate["conditions"], item):
                    chain = candidate["steps"]
                    break
            if not chain:
                for candidate in self.install_chains.get(eq_type, []):
                    if self._matches_conditions(candidate["conditions"], item):
                        chain = candidate["steps"]
                        use_install_chain = True
                        break
            if not chain:
                self.unmatched.append(f"拆除设备无工序链: {item['name']} (type={eq_type})")
                continue

            for step in chain:
                quota = self.db.get_by_no(step["quota_no"])
                if not quota:
                    self.unmatched.append(f"拆除定额编号不存在: {step['quota_no']} (来自 {item['name']})")
                    continue

                qty = item["quantity"]
                if "per_device" in step:
                    qty = item["quantity"] * step["per_device"]

                factor = step.get("factor", 0.3) if not use_install_chain else 0.3
                self.mappings.append({
                    "source_name": item["name"],
                    "source_category": f"拆除_{eq_type}",
                    "quota_no": quota["quota_no"],
                    "quota_name": f"拆除{quota['name']} (拆除按照*{int(factor*100)}%)",
                    "unit": step["unit"],
                    "quantity": qty,
                    "skilled_days": (quota["skilled_labor_days"] or 0) * factor,
                    "unskilled_days": (quota["unskilled_labor_days"] or 0) * factor,
                    "room": item.get("room", ""),
                })

    # ── 耗材映射 ──

    @staticmethod
    def _match_length_condition(condition: str, spec: str) -> bool:
        """检查耗材规格是否满足长度/截面积条件

        支持 "15m以下/以上"（长度比较）、"16mm²以下/以上"（截面积比较）
        """
        if not condition:
            return True
        spec_lower = spec.lower()
        m = re.match(r'(\d+)m(以[下上])', condition)
        if m:
            threshold = int(m.group(1))
            direction = m.group(2)
            length = MappingGenerator.extract_length_from_spec(spec)
            if length is not None:
                return length <= threshold if direction == "以下" else length > threshold
            return condition.lower() in spec_lower
        m = re.match(r'(\d+)mm²?(以[下上])', condition)
        if m:
            threshold = int(m.group(1))
            direction = m.group(2)
            section = MappingGenerator.extract_cable_section(spec)
            if section:
                nums = re.findall(r'(\d+)', section.replace('mm²', '').replace('mm', ''))
                if nums:
                    max_section = max(int(n) for n in nums)
                    return max_section <= threshold if direction == "以下" else max_section > threshold
            return condition.lower() in spec_lower
        return condition.lower() in spec_lower

    def process_materials(self, materials: list[dict]):
        """用 material_type + spec_condition(型号) + length_condition 匹配耗材→定额"""
        mat_mappings = self.material_mappings
        if not mat_mappings:
            print("  [警告] material_mappings 表为空，无耗材映射")
            return

        for mat in materials:
            mat_type = mat["type"].lower()
            mat_spec = mat.get("spec", "").lower()
            candidates = []

            for mm in mat_mappings:
                if mm["material_type"].lower() not in mat_type:
                    continue
                # 规格型号匹配：非空时检查是否为 spec 子串
                sc = mm.get("spec_condition") or ""
                if sc and sc.lower() not in mat_spec:
                    continue
                # 长度条件匹配
                lc = mm.get("length_condition") or ""
                if lc and not self._match_length_condition(lc, mat_spec):
                    continue
                candidates.append(mm)

            if not candidates:
                self.unmatched.append(f"耗材未匹配: {mat['type']} {mat.get('spec', '')}")
                continue

            # odf=是的规则仅在用户确认该物料接ODF时生效
            mat_odf = mat.get("odf", False)
            if not mat_odf:
                candidates = [c for c in candidates if c.get("odf") != "yes"]

            if not candidates:
                self.unmatched.append(f"耗材未匹配: {mat['type']} {mat.get('spec', '')}")
                continue

            def specificity(mm):
                return (
                    0 if mm.get("spec_condition") else 1,
                    0 if mm.get("length_condition") else 1,
                    mm.get("sort_order", 0),
                )
            candidates.sort(key=specificity)

            matched = False
            used_quotas = set()

            for mm in candidates:
                qn = mm["quota_no"]
                if qn in used_quotas:
                    continue
                used_quotas.add(qn)
                unit = mm["unit"]
                qty = mat["quantity"]
                # ODF 线路端对测仅测本站端，数量减半
                if qn == "TSY2-059":
                    qty = round(qty / 2, 0)
                if unit == "百米条":
                    length = self.extract_length_from_spec(mat["spec"])
                    if length:
                        qty = round(qty * length / 100, 4)
                quota = self.db.get_by_no(qn)
                if quota:
                    self.mappings.append({
                        "source_name": mat["spec"] if mat["spec"] else mat["type"],
                        "source_category": mat["type"],
                        "quota_no": quota["quota_no"],
                        "quota_name": quota["name"],
                        "unit": unit,
                        "quantity": qty,
                        "skilled_days": quota["skilled_labor_days"] or 0,
                        "unskilled_days": quota["unskilled_labor_days"] or 0,
                        "room": mat.get("room", ""),
                    })
                    matched = True

            if not matched:
                self.unmatched.append(f"耗材未匹配: {mat['type']} {mat.get('spec', '')}")

    # ── 打印摘要 ──

    def print_summary(self):
        print(f"\n{'='*60}")
        print(f"映射规则生成完成")
        print(f"{'='*60}")
        print(f"  生成映射: {len(self.mappings)} 条")
        print(f"  未匹配项: {len(self.unmatched)} 条")
        if self.unmatched:
            print(f"\n未匹配详情:")
            for u in self.unmatched:
                print(f"  ⚠ {u}")


# ═══════════════════════════════════════════════════════════════
# 第五部分：mapping_rules 同步
# ═══════════════════════════════════════════════════════════════

def sync_mapping_rules(db: QuotaDB, mappings: list[dict], user_id: int = 1):
    """将新映射写入 mapping_rules 表，已存在的跳过"""
    conn = db.conn
    inserted = 0
    skipped = 0
    for m in mappings:
        quota = db.get_by_no(m["quota_no"])
        if not quota:
            skipped += 1
            continue

        # 检查是否已存在 (source_name + quota_id)
        cur = conn.execute(
            "SELECT id FROM mapping_rules WHERE source_name = ? AND quota_id = ?",
            (m["source_name"], quota["id"]))
        if cur.fetchone():
            skipped += 1
            continue

        notes = f"自动生成: {m.get('source_category', '')} → {m['quota_no']} {m['quota_name'][:60]}"
        conn.execute(
            "INSERT INTO mapping_rules "
            "(source_name, source_category, quota_id, unit_ratio, confidence, notes, created_by, is_auto, created_at) "
            "VALUES (?, ?, ?, 1.0, 1.0, ?, ?, 1, ?)",
            (m["source_name"], m.get("source_category", ""),
             quota["id"], notes, user_id,
             datetime.datetime.utcnow().isoformat()))
        inserted += 1

    conn.commit()
    print(f"  mapping_rules: 新增 {inserted} 条, 跳过 {skipped} 条")


# ═══════════════════════════════════════════════════════════════
# 第六部分：Excel 输出
# ═══════════════════════════════════════════════════════════════

THIN_BORDER = Border(bottom=Side(style="thin"))
BOLD_FONT = Font(bold=True)
CENTER_ALIGN = Alignment(horizontal="center", vertical="center")


def _aggregate_per_room(mappings: list[dict]) -> dict[str, list[dict]]:
    """按机房分组聚合映射（每机房内按定额编号+拆除标志合并）"""
    from collections import OrderedDict
    room_groups: dict[str, OrderedDict] = {}
    for m in mappings:
        room = m.get("room", "") or ""
        if room not in room_groups:
            room_groups[room] = OrderedDict()
        groups = room_groups[room]

        is_demo = m.get("source_category", "").startswith("拆除_")
        key = (m["quota_no"], is_demo)
        if key in groups:
            g = groups[key]
            g["quantity"] += m["quantity"]
        else:
            groups[key] = dict(m)
            groups[key]["quantity"] = m["quantity"]

    # 计算合计值
    result = {}
    for room, groups in room_groups.items():
        merged = list(groups.values())
        for g in merged:
            g["skilled_total"] = round((g["skilled_days"] or 0) * g["quantity"], 4)
            g["unskilled_total"] = round((g["unskilled_days"] or 0) * g["quantity"], 4)
        result[room] = merged
    return result


def _set_header_row(ws, row, headers):
    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=row, column=col, value=h)
        cell.font = BOLD_FONT
        cell.alignment = CENTER_ALIGN
        cell.border = THIN_BORDER


def _write_room_section_3a(ws, mappings: list[dict], start_row: int, room_name: str,
                            seq_start: int = 1) -> tuple[int, int, int]:
    """写入一个机房的数据行，返回 (下一行号, 下一序号, 技工合计, 普工合计)"""
    row = start_row
    seq = seq_start
    room_skilled = 0
    room_unskilled = 0

    for m in mappings:
        ws.cell(row=row, column=1, value=seq)
        ws.cell(row=row, column=2, value=m["quota_no"])
        name_cell = m["quota_name"] + (f" (厂家直装{int(m['_install_factor']*100)}%)" if m.get("_install_factor") else "")
        ws.cell(row=row, column=3, value=name_cell)
        ws.cell(row=row, column=4, value=m["unit"])
        for col in (5, 6, 7):
            ws.cell(row=row, column=col).number_format = '0.00'
        ws.cell(row=row, column=5, value=m["quantity"])
        ws.cell(row=row, column=6, value=m["skilled_days"])
        ws.cell(row=row, column=7, value=m["unskilled_days"])
        for col in (8, 9):
            ws.cell(row=row, column=col).number_format = '0.00'
        ws.cell(row=row, column=8, value=f"=F{row}*E{row}")
        ws.cell(row=row, column=9, value=f"=G{row}*E{row}")
        # Keep totals for grand summary
        room_skilled += m["skilled_total"]
        room_unskilled += m["unskilled_total"]
        row += 1
        seq += 1

    return row, seq, round(room_skilled, 2), round(room_unskilled, 2)


def generate_table_3a(mappings: list[dict], project_name: str = ""):
    """输出表三甲 sheet，返回 workbook"""
    wb = Workbook()
    ws = wb.active
    ws.title = "表三甲"

    room_data = _aggregate_per_room(mappings)

    ws.merge_cells("A1:I1")
    ws["A1"] = "建筑安装工程量预算表（表三）甲"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A1"].alignment = CENTER_ALIGN

    ws.merge_cells("A2:I2")
    ws["A2"] = f"项目名称: {project_name}"

    _set_header_row(ws, 4, ["序号", "定额编号", "项目名称", "单位", "数量",
                             "技工(工日)", "普工(工日)", "技工合计", "普工合计"])

    row = 5
    grand_skilled = 0
    grand_unskilled = 0

    for room, items in room_data.items():
        if not items:
            continue
        ws.cell(row=row, column=1, value=room).font = Font(bold=True, size=11)
        row += 1
        row, _, room_skilled, room_unskilled = _write_room_section_3a(ws, items, row, room)
        grand_skilled += room_skilled
        grand_unskilled += room_unskilled

    ws.cell(row=row, column=1, value="合计").font = BOLD_FONT
    data_start = 5
    for room, items in room_data.items():
        if items:
            data_start += 1
            break
    data_end = row - 1
    ws.cell(row=row, column=8).number_format = '0.00'
    ws.cell(row=row, column=8).value = f"=SUM(H{data_start}:H{data_end})"
    ws.cell(row=row, column=9).number_format = '0.00'
    ws.cell(row=row, column=9).value = f"=SUM(I{data_start}:I{data_end})"

    col_widths = {"A": 8, "B": 14, "C": 40, "D": 10, "E": 10,
                  "F": 12, "G": 12, "H": 12, "I": 12}
    for col, w in col_widths.items():
        ws.column_dimensions[col].width = w

    total_items = sum(len(v) for v in room_data.values())
    print(f"  表三甲: {total_items} 项定额, {len(room_data)} 个机房")
    return wb


def generate_table_3c(mappings: list[dict], db: QuotaDB, wb: Workbook, project_name: str = ""):
    """输出表三丙（仪器仪表使用费预算表），按机房分组"""
    ws = wb.create_sheet("表三丙")

    ws.merge_cells("A1:J1")
    ws["A1"] = "建筑安装工程仪器仪表使用费预算表（表三）丙"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A1"].alignment = CENTER_ALIGN

    ws.merge_cells("A2:J2")
    ws["A2"] = f"项目名称: {project_name}"

    _set_header_row(ws, 4, ["序号", "定额编号", "项目名称", "单位", "数量",
                             "仪表名称", "台班定额", "单价(元)", "台班合计", "合价(元)"])

    room_data = _aggregate_per_room(mappings)

    row = 5
    seq = 1
    grand_cost = 0

    for room, items in room_data.items():
        if not items:
            continue
        ws.cell(row=row, column=1, value=room).font = Font(bold=True, size=11)
        row += 1
        for m in items:
            quota = db.get_by_no(m["quota_no"])
            if not quota:
                continue
            machines = db.get_machines(quota["id"])
            if not machines:
                continue
            for machine in machines:
                qty_per_unit = machine["quantity"] or 0
                total_qty = round(qty_per_unit * m["quantity"], 4)
                total_price = round(total_qty * machine["unit_price"], 2)
                grand_cost += total_price
                ws.cell(row=row, column=1, value=seq)
                ws.cell(row=row, column=2, value=m["quota_no"])
                ws.cell(row=row, column=3, value=m["quota_name"])
                ws.cell(row=row, column=4, value=m["unit"])
                for col in (5, 7, 8):
                    ws.cell(row=row, column=col).number_format = '0.00'
                ws.cell(row=row, column=5, value=m["quantity"])
                ws.cell(row=row, column=6, value=machine["machine_name"])
                ws.cell(row=row, column=7, value=qty_per_unit)
                ws.cell(row=row, column=8, value=machine["unit_price"])
                for col in (9, 10):
                    ws.cell(row=row, column=col).number_format = '0.00'
                ws.cell(row=row, column=9, value=f"=G{row}*E{row}")
                ws.cell(row=row, column=10, value=f"=I{row}*H{row}")
                row += 1
                seq += 1

    ws.cell(row=row, column=1, value="总计").font = BOLD_FONT
    ws.cell(row=row, column=1, value="总计").font = BOLD_FONT
    # 总计用 SUM 公式
    data_start = 5
    for room, items in room_data.items():
        if items:
            data_start += 1
            break
    data_end = row - 1
    ws.cell(row=row, column=10).number_format = '0.00'
    ws.cell(row=row, column=10).value = f"=SUM(J{data_start}:J{data_end})"
    ws.cell(row=row, column=10).font = BOLD_FONT

    col_widths = {"A": 8, "B": 14, "C": 40, "D": 10, "E": 10,
                  "F": 24, "G": 10, "H": 10, "I": 10, "J": 12}
    for col, w in col_widths.items():
        ws.column_dimensions[col].width = w

    print("  表三丙已添加到工作簿")


# 表四主材可编辑列 → DB 字段（与下方 _write_row 的写入序号一一对应）；G/H/I 是公式列，故不在表内。
TABLE_4_MATERIAL_COLS = {
    "B": "material_name", "C": "material_spec", "D": "unit", "E": "quantity",
    "F": "unit_price", "J": "supply_type", "K": "remark", "L": "material_category",
}


def write_table_4_material(wb, materials: list[dict], project_name: str = "",
                           coord_out: dict | None = None):
    """复用模板表四主材 sheet，只在数据区(第10-107行)填本期主材。

    保留模板: 标题公式/双行表头/罗马数字行/占位行/分类标记/甲供乙供汇总区
    /总计/签字/哨兵。仅写入数据区 A/B/C/D/E/F/J/K/L；G/H/I(=E*F/=G*0.13
    /=G+H)保留模板预置公式不覆写。列映射：J=供货类型(甲供/乙供材料，
    SUMIFS 判别列，必须被 write 以匹配汇总)、K=备注、L=主材类型。主材类
    型 L 列取 {光缆,电缆,塑料,木材,水泥,其他}；本函数不做"电路→电缆"
    归一（归一在调用方装配段做）。

    project_name 参数保留向后兼容；模板 A1 标题用命名单元格 概算预算 自取，
    故本函数不写 A1。

    materials 每项可选键 "_record_id"：该行对应的 DB 主键；只用于 coord_out 登记，
    不写单元格。coord_out（可选传出字典）传入时每写一行登记一条
    {行号: {"record_id": <该行 _record_id 或 None>, "cols": TABLE_4_MATERIAL_COLS}}，
    行号是插行后的最终行号（1 基，与 openpyxl/Excel 一致）。
    """
    if "表四主材" not in wb.sheetnames:
        # 降级：模板被误删，最小化建新表以不崩（非正常路径）
        ws = wb.create_sheet("表四主材")
        ws["A1"] = f"国内器材{project_name or ''}表（表四）甲"
        ws["A2"] = "(国内主材表)"
        print("⚠ 表四主材模板缺失，已降级为最小结构（无汇总公式）")
    else:
        ws = wb["表四主材"]

    # 数据区边界（与汇总 SUMIFS 的 $G$9:$G$107 对齐）
    # 模板分段：甲供段 r10-90（81 行）、段间空行 r91、乙供段 r92-95（4 行）、尾部 spacer r96-107
    DATA_FIRST, DATA_LAST = 10, 107
    JIA_LAST = 90   # 甲供段末行（模板原始行号）
    SEP = 91        # 段间空行
    YI_FIRST = 92   # 乙供段首行
    YI_LAST = 95    # 乙供段末行
    JIA_CAP = JIA_LAST - DATA_FIRST + 1   # 81
    YI_CAP = YI_LAST - YI_FIRST + 1       # 4
    # 汇总区（模板原始行号）：甲供小计 109、甲供各项费用至 118、甲供总计 119
    SUM_JIA_SUBTOTAL, SUM_JIA_LASTFEE, SUM_JIA_TOTAL = 109, 118, 119

    mats = materials or []
    # 分段：甲供段在前，乙供段在后，段间留一空行
    SEG_JIA, SEG_YI = "甲供材料", "乙供材料"
    _KNOWN_SUPPLY = {SEG_JIA, SEG_YI}
    _unknown = [m for m in mats if (m.get("supply_type") or SEG_JIA) not in _KNOWN_SUPPLY]
    if _unknown:
        print(f"⚠ 表四主材：{len(_unknown)} 项 supply_type 非 甲供/乙供，已归入甲供段：{[m.get('supply_type') for m in _unknown[:5]]}")
    SEG_OF = lambda m: (m.get("supply_type") or SEG_JIA)
    seg_yi = [m for m in mats if SEG_OF(m) == SEG_YI]
    # 甲供 + 空 + 未知 supply_type 都归入甲供段（与 spec"归入甲供并 warn"及上面 warn 文案一致）
    seg_jia = [m for m in mats if SEG_OF(m) != SEG_YI]

    # 清空数据区旧值（仅非公式列 A-F,J,K,L；保留 G/H/I 公式）
    _clear_cols_for_rows(ws, DATA_FIRST, DATA_LAST)

    insertions: list = []   # (pos, count)，pos 为插行时的实际行号
    dyn_cells: set = set()  # 本函数动态写入的公式坐标（已用最终行号，移位时跳过）

    def _write_row(r: int, idx: int, m: dict):
        ws.cell(row=r, column=1, value=idx)                       # A 序号
        ws.cell(row=r, column=2, value=m.get("material_name", ""))  # B
        ws.cell(row=r, column=3, value=m.get("material_spec", "")) # C
        ws.cell(row=r, column=4, value=m.get("unit", ""))          # D
        ws.cell(row=r, column=5, value=m.get("quantity", 0) or 0)   # E
        ws.cell(row=r, column=6, value=m.get("unit_price", 0) or 0)  # F
        # 数据行单价/金额列改用普通两位小数格式，避免模板会计格式把 0 显示成横杠"-"
        for _col in (6, 7, 8, 9):  # F/G/H/I：单价、合计除税、增值税、含税
            ws.cell(row=r, column=_col).number_format = "0.00"
        # G/H/I 不写，保留模板公式
        ws.cell(row=r, column=10, value=m.get("supply_type") or SEG_JIA)  # J 供货类型(SUMIFS 判别列)
        ws.cell(row=r, column=11, value=m.get("remark", ""))       # K 备注
        ws.cell(row=r, column=12, value=m.get("material_category") or "其他")  # L 主材类型
        if coord_out is not None:
            # 写一行、记一行：r 已是插行后的最终行号，登记坐标 → DB 记录+字段
            coord_out[r] = {"record_id": m.get("_record_id"), "cols": TABLE_4_MATERIAL_COLS}

    def _fill_inserted(r: int):
        """插行产生的行：补 G/H/I 公式（最终行号）+ 0.00 格式 + thin 全边框。"""
        ws.cell(row=r, column=7, value=f"=E{r}*F{r}")
        ws.cell(row=r, column=8, value=f"=G{r}*0.13")
        ws.cell(row=r, column=9, value=f"=G{r}+H{r}")
        for _col in (6, 7, 8, 9):
            ws.cell(row=r, column=_col).number_format = "0.00"
        dyn_cells.update({f"G{r}", f"H{r}", f"I{r}"})
        from openpyxl.styles import Border as _Border, Side as _Side
        _s = _Side(style="thin")
        for col in range(1, 13):
            ws.cell(row=r, column=col).border = _Border(left=_s, right=_s, top=_s, bottom=_s)

    jia_data_rows: list[int] = []
    yi_data_rows: list[int] = []
    shift = 0
    idx = 0  # 序号全局连续（跨段不重置）

    # ── 甲供段：从 DATA_FIRST 起紧凑填，超出甲供段末行(JIA_LAST)时在段末插行 ──
    for i, m in enumerate(seg_jia):
        idx += 1
        if i < JIA_CAP:
            row = DATA_FIRST + i + shift
        else:
            row = JIA_LAST + shift + 1   # 甲供段末行之后插行（段间空行位置）
            ws.insert_rows(row)
            insertions.append((row, 1))
            shift += 1
            _fill_inserted(row)
        _write_row(row, idx, m)
        jia_data_rows.append(row)

    # ── 乙供段：紧接甲供段末尾留一空行后起填（无甲供时从 DATA_FIRST+1 起，
    #    与原紧凑布局一致），超出乙供段末行(YI_LAST+shift)时在段末插行 ──
    yi_start = (jia_data_rows[-1] + 2) if jia_data_rows else (DATA_FIRST + 1)
    # 乙供段末行的实际位置（只含甲供插行造成的偏移）。乙供自身每插一行也把段末下移
    # 一行，故用运行中的 yi_limit 递增，避免溢出行落到模板尾部 spacer（缺 G/H/I 公式）。
    yi_limit = YI_LAST + shift
    for i, m in enumerate(seg_yi):
        idx += 1
        row = yi_start + i
        if row > yi_limit:
            row = yi_limit + 1
            ws.insert_rows(row)
            insertions.append((row, 1))
            shift += 1
            yi_limit += 1
            _fill_inserted(row)
        _write_row(row, idx, m)
        yi_data_rows.append(row)

    # ── 插行后公式修正（顺序严格：SUMIFS 终点 → 移位扫描 → G119 → 定义名称）──
    if insertions:
        sheet_title = ws.title
        last_data_row = (yi_data_rows or jia_data_rows)[-1]
        # 1) SUMIFS 终点替换：数据区被撑出模板 107 行时，把 14 处 SUMIFS 绝对范围终点
        #    改为最后数据行。"$107" 只出现在 SUMIFS 终点；G119 的 "G107"（无 $）不被误改。
        #    这些公式的起点 $9 在所有插行点之上、无需移位，替换后即为最终形态，
        #    故进 dyn_cells 防步骤 2 二次移位。未撑出 107 时不改，交给移位扫描整体下移。
        if last_data_row > DATA_LAST:
            for row_cells in ws.iter_rows():
                for cell in row_cells:
                    v = cell.value
                    if isinstance(v, str) and "$107" in v:
                        cell.value = v.replace("$107", f"${last_data_row}")
                        dyn_cells.add(cell.coordinate)
        # 2) 移位扫描：模板公式（G116-118 的 =G109*费率、G131 的 SUM 等）按插行点移位
        for row_cells in ws.iter_rows():
            for cell in row_cells:
                v = cell.value
                if isinstance(v, str) and v.startswith("=") and cell.coordinate not in dyn_cells:
                    shifted = _shift_cell_refs(v, sheet_title, insertions)
                    if shifted != v:
                        cell.value = shifted
        # 3) 甲供总计（模板 G119 = ROUND(SUM(G107:G118),2)，起点 G107 是尾部 spacer，
        #    插行后会错）手动重写为 甲供小计行..最后一项甲供费用行；无甲供数据时写 =0。
        jia_total_row = _shift_table4_row(SUM_JIA_TOTAL, insertions)
        if jia_data_rows:
            first = _shift_table4_row(SUM_JIA_SUBTOTAL, insertions)
            last = _shift_table4_row(SUM_JIA_LASTFEE, insertions)
            ws.cell(row=jia_total_row, column=7, value=f"=ROUND(SUM(G{first}:G{last}),2)")
        else:
            ws.cell(row=jia_total_row, column=7, value="=0")
        dyn_cells.add(f"G{jia_total_row}")  # 防二次移位
        # 4) 定义名称移位（乙供小计/甲供总计/乙供总计/总计 跨表间接引用）
        _shift_table4_defined_names(_wb_of(ws), sheet_title, insertions)

    return ws


def _clear_cols_for_rows(ws, first: int, last: int):
    """清空指定行区间的非公式列 (A-F, J, K, L)；保留 G/H/I 公式。"""
    for r in range(first, last + 1):
        for col in (1, 2, 3, 4, 5, 6, 10, 11, 12):
            c = ws.cell(row=r, column=col)
            # 仅当原本是值才清；保留 None 不动
            if c.value is not None:
                c.value = None


def _normalize_material_category(raw: str | None) -> str:
    """归一 material_category: 电路→电缆; 限定 {光缆,电缆,塑料,木材,水泥,其他}; 非白名单/空 -> 其他。"""
    if not raw:
        return "其他"
    raw = raw.strip()
    if raw == "电路":
        return "电缆"
    if raw in {"光缆", "电缆", "塑料", "木材", "水泥", "其他"}:
        return raw
    return "其他"


def write_table_4_equipment(wb, equipment: list[dict], config: dict, project_name: str = ""):
    """输出表四设备（国内设备表）sheet

    在明细行末尾追加 3 个附加费行 + 1 个合计行
    附加费税率 6%（交通运输业），与明细行 13% 不同
    """
    if "表四设备" in wb.sheetnames:
        del wb["表四设备"]
    ws = wb.create_sheet("表四设备")

    _BOLD = Font(bold=True, size=11)
    _CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
    _BOLD_RED = Font(bold=True, size=11, color="C00000")

    ws["A1"] = f"国内器材{project_name or ''}表（表四）乙"
    ws["A2"] = "(国内设备表)"
    ws.merge_cells("A1:L1")
    ws.merge_cells("A2:L2")

    headers_top = ["序号", "器材名称", "规格程式", "单位", "数量", "单价(元)", "合计(元)", "", "", "备注", "物料代码", "是否需要安装"]
    headers_sub = [None, None, None, None, None, "除税价", "除税价", "增值税", "含税价", None, None, None]
    for col_idx, h in enumerate(headers_top, start=1):
        c = ws.cell(row=4, column=col_idx, value=h)
        c.font = _BOLD
        c.alignment = _CENTER
    for col_idx, h in enumerate(headers_sub, start=1):
        if h is None:
            continue
        c = ws.cell(row=5, column=col_idx, value=h)
        c.font = _BOLD
        c.alignment = _CENTER
    ws.merge_cells("G4:I4")
    ws.merge_cells("A4:A5")
    ws.merge_cells("B4:B5")
    ws.merge_cells("C4:C5")
    ws.merge_cells("D4:D5")
    ws.merge_cells("E4:E5")
    ws.merge_cells("F4:F5")
    ws.merge_cells("J4:J5")
    ws.merge_cells("K4:K5")
    ws.merge_cells("L4:L5")

    widths = [6, 24, 28, 8, 8, 12, 14, 12, 12, 16, 14, 14]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    # 数据行
    data_start = 6
    data_end = data_start + len(equipment or []) - 1
    for idx, eq in enumerate(equipment or [], start=data_start):
        q = eq.get("quantity", 0) or 0
        p = eq.get("unit_price", 0) or 0
        ws.cell(row=idx, column=1, value=idx - 5)
        ws.cell(row=idx, column=2, value=eq.get("equipment_name", ""))
        ws.cell(row=idx, column=3, value=eq.get("equipment_spec", ""))
        ws.cell(row=idx, column=4, value=eq.get("unit", ""))
        ws.cell(row=idx, column=5, value=q)
        ws.cell(row=idx, column=6, value=p)
        ws.cell(row=idx, column=7, value=f"=E{idx}*F{idx}")
        ws.cell(row=idx, column=8, value=f"=G{idx}*0.13")
        ws.cell(row=idx, column=9, value=f"=G{idx}+H{idx}")
        ws.cell(row=idx, column=10, value=eq.get("remark", ""))
        ws.cell(row=idx, column=11, value=eq.get("material_code", ""))
        ws.cell(row=idx, column=12, value="是" if eq.get("needs_installation", True) else "否")

    # 附加费 3 行
    logistics = config.get("logistics_rate", 0.0517)
    warehouse = config.get("warehouse_rate", 0.0364)
    delivery = config.get("delivery_rate", 0.0263)
    # 小计1 行（明细 G 列之和）
    subtotal_row = data_end + 1
    ws.cell(row=subtotal_row, column=2, value="小计1").font = _BOLD_RED
    ws.cell(row=subtotal_row, column=7, value=f"=SUM(G{data_start}:G{data_end})")
    ws.cell(row=subtotal_row, column=8, value=f"=SUM(H{data_start}:H{data_end})")
    ws.cell(row=subtotal_row, column=9, value=f"=SUM(I{data_start}:I{data_end})")

    # 干线物流费
    r = subtotal_row + 1
    ws.cell(row=r, column=2, value="干线物流费")
    ws.cell(row=r, column=3, value=f"小计1×{logistics*100:.2f}%")
    ws.cell(row=r, column=7, value=f"=G{subtotal_row}*{logistics}")
    ws.cell(row=r, column=8, value=f"=G{r}*0.06")
    ws.cell(row=r, column=9, value=f"=G{r}+H{r}")
    # 省库仓储费
    r2 = r + 1
    ws.cell(row=r2, column=2, value="省库仓储费")
    ws.cell(row=r2, column=3, value=f"小计1×{warehouse*100:.2f}%")
    ws.cell(row=r2, column=7, value=f"=G{subtotal_row}*{warehouse}")
    ws.cell(row=r2, column=8, value=f"=G{r2}*0.06")
    ws.cell(row=r2, column=9, value=f"=G{r2}+H{r2}")
    # 末端配送费
    r3 = r2 + 1
    ws.cell(row=r3, column=2, value="末端配送费")
    ws.cell(row=r3, column=3, value=f"小计1×{delivery*100:.2f}%")
    ws.cell(row=r3, column=7, value=f"=G{subtotal_row}*{delivery}")
    ws.cell(row=r3, column=8, value=f"=G{r3}*0.06")
    ws.cell(row=r3, column=9, value=f"=G{r3}+H{r3}")
    # 合计一
    r4 = r3 + 1
    ws.cell(row=r4, column=2, value="合计一").font = _BOLD_RED
    ws.cell(row=r4, column=3, value="(配套设备合计)")
    ws.cell(row=r4, column=7, value=f"=SUM(G{subtotal_row}:G{r3})")
    ws.cell(row=r4, column=8, value=f"=SUM(H{subtotal_row}:H{r3})")
    ws.cell(row=r4, column=9, value=f"=SUM(I{subtotal_row}:I{r3})")

    return ws


# ═══════════════════════════════════════════════════════════════
# 第六部分：公式缓存值处理（Excel 保留公式，预览可读数值）
# ═══════════════════════════════════════════════════════════════

def _add_cached_values(filepath: str):
    """为 XLSX 中所有公式单元格添加缓存值，使前端 xlsx 库能直接读取"""
    import re, zipfile, io, copy
    from xml.etree.ElementTree import fromstring, tostring, SubElement

    with zipfile.ZipFile(filepath, 'r') as zin:
        files = {}
        for name in zin.namelist():
            files[name] = zin.read(name)

    ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'

    for name in files:
        if not name.startswith('xl/worksheets/sheet') or not name.endswith('.xml'):
            continue

        xml = files[name].decode('utf-8')
        try:
            tree = fromstring(xml)
        except Exception:
            continue

        # 构建单元格值映射 cell_ref → numeric_value
        values: dict[str, float] = {}
        formula_cells: list[dict] = []

        for row in tree.iter(f'{ns}row'):
            for c in row.findall(f'{ns}c'):
                ref = c.get('r', '')
                v_elem = c.find(f'{ns}v')
                f_elem = c.find(f'{ns}f')
                if f_elem is not None:
                    formula_text = f_elem.text or ''
                    cached = float(v_elem.text) if v_elem is not None and v_elem.text else None
                    formula_cells.append({'ref': ref, 'formula': formula_text, 'cached': cached, 'elem': c, 'v_elem': v_elem})
                elif v_elem is not None and v_elem.text:
                    try:
                        values[ref] = float(v_elem.text)
                    except ValueError:
                        pass

        # 计算公式缓存值
        for fc in formula_cells:
            if fc['cached'] is not None:
                continue  # 已有缓存值
            formula = fc['formula']
            ref = fc['ref']
            import re as _re
            result = None

            # 处理 =F{row}*E{row} 和 =G{row}*E{row}
            m = _re.match(r'^([A-Z]+)(\d+)\*([A-Z]+)(\d+)$', formula)
            if m:
                col1, row1, col2, row2 = m.group(1), m.group(2), m.group(3), m.group(4)
                if row1 == row2:
                    v1 = values.get(f'{col1}{row1}')
                    v2 = values.get(f'{col2}{row2}')
                    if v1 is not None and v2 is not None:
                        result = v1 * v2

            # 处理 =I{row}*H{row}
            if result is None:
                m = _re.match(r'^([A-Z]+)(\d+)\*([A-Z]+)(\d+)$', formula)
                if m:
                    col1, row1, col2, row2 = m.group(1), m.group(2), m.group(3), m.group(4)
                    if row1 == row2:
                        v1 = values.get(f'{col1}{row1}')
                        v2 = values.get(f'{col2}{row2}')
                        if v1 is not None and v2 is not None:
                            result = v1 * v2

            # 处理 =SUM(H{start}:H{end}) 和 =SUM(J{start}:J{end})
            if result is None:
                m = _re.match(r'^SUM\(([A-Z]+)(\d+):([A-Z]+)(\d+)\)$', formula)
                if m:
                    col, start_row, _, end_row = m.group(1), int(m.group(2)), m.group(3), int(m.group(4))
                    total = 0
                    all_found = True
                    for r in range(start_row, end_row + 1):
                        v = values.get(f'{col}{r}')
                        if v is not None:
                            total += v
                    if all_found:
                        result = total

            if result is not None:
                result = round(result, 2)
                v_elem = fc.get('v_elem')
                if v_elem is not None:
                    v_elem.text = str(result)
                else:
                    v_elem = SubElement(fc['elem'], f'{ns}v')
                    v_elem.text = str(result)
                values[ref] = result

        if formula_cells:
            files[name] = tostring(tree, encoding='unicode', xml_declaration=False).encode('utf-8')

    # 写回 ZIP
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zout:
        for name, data in files.items():
            zout.writestr(name, data)
    with open(filepath, 'wb') as f:
        f.write(buf.getvalue())


# ═══════════════════════════════════════════════════════════════
# 第七部分：主入口
# ═══════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(description="装架图 → 表三甲/表三丙 自动生成")
    parser.add_argument("--rack", help="装架图 Excel 文件路径（确认模式下可选）")
    parser.add_argument("--output-dir", default=".", help="输出目录")
    parser.add_argument("--db", help="定额数据库路径")
    parser.add_argument("--project-name", default="", help="项目名称")
    parser.add_argument("--update-rules", action="store_true", help="更新 mapping_rules 表")
    parser.add_argument("--confirmed", help="用户确认的设备信息 JSON 文件路径（覆盖解析结果）")
    parser.add_argument("--materials", help="用户确认的完整耗材清单 JSON 文件路径（取代装架图解析）")
    parser.add_argument("--materials-confirmed", help="(已弃用) 用户确认的耗材ODF状态 JSON 文件路径")
    args = parser.parse_args()

    # ── 定额库路径 ──
    if args.db:
        db_path = args.db
    else:
        # 优先使用 config.DATA_DIR(容器部署经 DATA_DIR 环境变量指向 /app/data,
        # 宿主机开发默认 quota/data), 避免 __file__ 四层父目录在容器里解析错位
        from app.config import DATA_DIR
        default_db = Path(DATA_DIR) / "quota.db"
        db_path = str(default_db)

    if not Path(db_path).exists():
        print(f"[错误] 定额库不存在: {db_path}")
        return 1

    db = QuotaDB(db_path)
    print(f"[定额库] {db_path}")

    # ── 输出目录 ──
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # ── 决定数据来源模式 ──
    use_confirmed_only = args.confirmed and args.materials

    if use_confirmed_only:
        # ── 确认数据模式：直接从已确认的 JSON 加载，跳过装架图 ──
        print(f"\n[确认数据模式] 直接从确认数据生成预算（跳过装架图解析）...")

        with open(args.confirmed) as f:
            equipments = json.load(f)
        with open(args.materials) as f:
            materials = json.load(f)

        # 已确认的数据自带分类，无需 initial_classify
        budget_equipments = [eq for eq in equipments if eq.get("include_in_budget", True)]
        skipped_count = len(equipments) - len(budget_equipments)
        if skipped_count:
            print(f"  [过滤] 已排除 {skipped_count} 项不计工程量的设备")

        # 从 purchase_status=relocation 提取拆除数据
        demolition_items = []
        # 如果有原文件，读取搬迁前对照信息获取旧机房
        relocation_map: dict[str, str] = {}
        if args.rack and Path(args.rack).exists():
            try:
                rp = RackParser(args.rack)
                reloc_data = rp.get_relocation_equipment()
                for d in reloc_data:
                    name = d["name"].replace("\n", "").strip()
                    if d.get("room"):
                        relocation_map[name] = d["room"]
                # 也读取搬迁前后对照表的新名称→旧机房映射
                if "2台Spine交换机搬迁前后对照表" in pd.ExcelFile(args.rack).sheet_names:
                    df = pd.read_excel(args.rack, sheet_name="2台Spine交换机搬迁前后对照表", header=None)
                    for _, row in df.iterrows():
                        col0 = str(row.iloc[0]) if len(row) > 0 and pd.notna(row.iloc[0]) else ""
                        if col0.isdigit() and int(col0) > 0:
                            new_name = str(row.iloc[9]).strip().split("\n")[0] if len(row) > 9 and pd.notna(row.iloc[9]) else ""
                            old_room_cell = str(row.iloc[1]) if len(row) > 1 and pd.notna(row.iloc[1]) else ""
                            if new_name and old_room_cell:
                                relocation_map[new_name] = old_room_cell
            except Exception as e:
                print(f"  [警告] 读取搬迁信息失败: {e}")

        for eq in budget_equipments:
            if eq.get("purchase_status") == "relocation":
                eq_name = eq["name"].replace("\n", "").strip()
                # 拆除工日放在搬迁前机房，其他工日放在搬迁后机房
                old_room = ""
                for rname, rroom in relocation_map.items():
                    rname_clean = rname.replace("\n", "").strip()
                    # 关键词匹配：提取共同关键词
                    if rname_clean in eq_name or eq_name in rname_clean:
                        old_room = rroom
                        break
                    # 模糊匹配：去除特殊后缀后比较
                    base = re.sub(r'[-–—][\d]+.*$|（\d+楼）', '', rname_clean).strip()
                    if base and (base in eq_name or eq_name in base):
                        old_room = rroom
                        break
                demolition_items.append({
                    "name": eq["name"],
                    "equipment_type": eq.get("equipment_type", ""),
                    "grade": eq.get("grade", ""),
                    "quantity": eq["quantity"],
                    "location": "",
                    "room": old_room or eq.get("room", ""),
                })
        if demolition_items:
            print(f"  [拆除设备] {len(demolition_items)} 种，共 {sum(d['quantity'] for d in demolition_items)} 台")

    else:
        # ── 原有装架图解析路径 ──
        if not args.rack:
            print("[错误] 未提供 --rack，请指定装架图文件路径")
            db.close()
            return 1
        if not Path(args.rack).exists():
            print(f"[错误] 装架图文件不存在: {args.rack}")
            db.close()
            return 1

        print(f"\n[装架图] {args.rack}")
        parser_r = RackParser(args.rack)
        equipments = parser_r.get_equipment()
        materials = parser_r.get_materials()

        for eq in equipments:
            print(f"    {eq['category']}: {eq['name']} x {eq['quantity']} {eq['unit']}")
            cls = initial_classify(eq["name"])
            if cls:
                eq["equipment_type"] = cls[0]
                eq["grade"] = cls[1]
            else:
                eq["equipment_type"] = ""

        # ── 用户确认数据覆盖 ──
        if args.confirmed:
            conf_path = Path(args.confirmed)
            if conf_path.exists():
                with open(conf_path) as f:
                    confirmed_list = json.load(f)
                for eq in equipments:
                    eq_name_norm = eq["name"].strip().replace("\n", "")
                    conf = next(
                        (c for c in confirmed_list if c["name"].strip().replace("\n", "") == eq_name_norm),
                        None
                    )
                    if conf:
                        eq["room"] = conf.get("room", eq.get("room", ""))
                        eq["equipment_type"] = conf.get("equipment_type", "")
                        eq["grade"] = conf.get("grade", "")
                        eq["purchase_status"] = conf.get("purchase_status", "")
                        eq["include_in_budget"] = conf.get("include_in_budget", True)
                        eq["install_method"] = conf.get("install_method", "工程队安装")
                        eq["commissioning_method"] = conf.get("commissioning_method", "")
                        eq["board_total"] = conf.get("board_total")
                skip_count = sum(1 for eq in equipments if not eq.get("include_in_budget", True))
                matched = sum(1 for eq in equipments if any(
                    c["name"].strip().replace("\n", "") == eq["name"].strip().replace("\n", "")
                    for c in confirmed_list
                ))
                print(f"  [确认数据] 已匹配 {matched}/{len(equipments)} 项设备 ({skip_count} 项不计工程量)")

        # ── 过滤不计工程量的设备 ──
        budget_equipments = [eq for eq in equipments if eq.get("include_in_budget", True)]
        skipped_count = len(equipments) - len(budget_equipments)
        if skipped_count:
            print(f"  [过滤] 已排除 {skipped_count} 项不计工程量的设备")

        # ── 提取拆除/搬迁信息 ──
        print(f"\n[拆除信息] ...")
        demolition_items = parser_r.get_relocation_equipment()
        has_reloc = any(eq.get("purchase_status") == "relocation" for eq in budget_equipments)

        if has_reloc:
            demolition_items = []
            for eq in budget_equipments:
                if eq.get("purchase_status") == "relocation":
                    demolition_items.append({
                        "name": eq["name"],
                        "equipment_type": eq.get("equipment_type", ""),
                        "grade": eq.get("grade", ""),
                        "quantity": eq["quantity"],
                        "location": "",
                        "room": eq.get("room", ""),
                    })
            print(f"  [用户搬迁数据] {len(demolition_items)} 种，共 {sum(d['quantity'] for d in demolition_items)} 台")
        elif demolition_items:
            for d in demolition_items:
                print(f"    拆除: {d['name']} x {d['quantity']}")

    # ── 2. 生成映射 ──
    print(f"\n{'='*60}")
    print(f"生成映射规则...")
    print(f"{'='*60}")

    generator = MappingGenerator(db)

    print(f"\n>> 处理设备清单 ({len(budget_equipments)} 项计入工程量)...")
    generator.process_equipment(budget_equipments)

    if demolition_items:
        print(f"\n>> 处理拆除设备 ({len(demolition_items)} 项)...")
        generator.process_demolition(demolition_items)

    # 合并耗材ODF确认状态（仅在装架图解析路径下需要）
    if not use_confirmed_only and args.materials_confirmed:
        mat_conf_path = Path(args.materials_confirmed)
        if mat_conf_path.exists():
            try:
                mat_conf = json.loads(mat_conf_path.read_text())
                for i, mat in enumerate(materials):
                    entry = mat_conf.get(str(i), {}) if isinstance(mat_conf, dict) else {}
                    mat["odf"] = entry.get("odf", False)
                    if entry.get("type"):
                        mat["type"] = entry["type"]
                    if entry.get("spec"):
                        mat["spec"] = entry["spec"]
                    if entry.get("quantity"):
                        mat["quantity"] = entry["quantity"]
                    if entry.get("unit"):
                        mat["unit"] = entry["unit"]
                print(f"  [耗材ODF] 已合并 {sum(1 for m in materials if m.get('odf'))} 项接ODF")
            except Exception as e:
                print(f"  [警告] 耗材ODF状态加载失败: {e}")

    print(f"\n>> 处理耗材表...")
    generator.process_materials(materials)

    generator.print_summary()

    # ── 3. 更新 mapping_rules ──
    if args.update_rules:
        print(f"\n[数据库] 更新 mapping_rules...")
        sync_mapping_rules(db, generator.mappings)

    # ── 4/5. 输出表三甲+表三丙（合并为一个文件） ──
    output_path = output_dir / "预算表.xlsx"
    print(f"\n[输出] 预算表（表三甲+表三丙）...")
    wb = generate_table_3a(generator.mappings, args.project_name)
    generate_table_3c(generator.mappings, db, wb, args.project_name)
    wb.save(str(output_path))
    _add_cached_values(str(output_path))
    print(f"  已保存: {output_path}")

    db.close()

    print(f"\n{'='*60}")
    print("完成！")
    print(f"{'='*60}")
    print(f"  输出文件:")
    print(f"    {output_path}")
    if args.update_rules:
        print(f"  mapping_rules 已更新")
    return 0


if __name__ == "__main__":
    sys.exit(main())


def get_template_path() -> Path:
    """返回预算模板基底路径"""
    return Path(__file__).resolve().parent.parent / "templates" / "预算模板.xlsx"


# 表四设备模板预留行映射：大类 → 数据行号列表（有 =F*E 公式的行）
TABLE4_EQUIPMENT_ROWS = {
    "一": [12, 16, 17, 18, 22, 23, 24, 25, 26, 27, 31, 32],
    "二": [44, 49, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75,
           80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100, 105, 106, 107, 108, 113, 114],
    "三": [130, 131],  # 129 是子组头(纯标题)，数据行从 130 开始
    "四": [139],
    "五": [],
}


# 表四设备插行后的公式行号移位（AG-6）：
# openpyxl 的 insert_rows 只移动单元格值，不会改写其他单元格里残留的行号引用，
# 插行后小计/合计/总计等模板公式必须按各插行点做累积行号移位。
_CELL_REF_RE = re.compile(r"(\$?[A-Za-z]{1,3}\$?)(\d+)")


def _shift_table4_row(row: int, insertions: list) -> int:
    """把表四设备的原始行号按插行点换算为最终行号。

    插行按时间顺序（位置递增）逐个应用：对每个 (pos, count)，若引用行 >= pos 则下移 count。
    这与 openpyxl 依序 insert_rows 的实际结果一致（相邻插行会形成一个连续块，
    例如连续插入 33、34 两行等价于在 33 插入 2 行，原 33 行的内容整体移到 35）。
    """
    for pos, count in sorted(insertions, key=lambda x: x[0]):
        if row >= pos:
            row += count
    return row


def _shift_cell_refs(text: str, sheet_title: str, insertions: list) -> str:
    """重写文本（公式或定义名称地址）里的单元格行号，只移位指向本表(sheet_title)的引用。

    - 裸引用（G33、$G$31、G31:G32、表四设备!G121）视为本表引用，一律按插行点移位；
    - 显式跨表引用（表五!D22、参数表!E5、表一!A3）不受表四设备插行影响，保持原样。
    """
    if not isinstance(text, str):
        return text

    def _repl(m: "re.Match") -> str:
        col = m.group(1)
        row = int(m.group(2))
        prefix = text[: m.start()]
        if prefix.endswith("!"):
            sheet_m = re.search(r"[^\s+\-*/(),=<>]+$", prefix[:-1])
            if sheet_m and sheet_m.group(0) != sheet_title:
                return m.group(0)
        return f"{col}{_shift_table4_row(row, insertions)}"

    return _CELL_REF_RE.sub(_repl, text)


def _shift_table4_defined_names(wb, sheet_title: str, insertions: list) -> None:
    """更新指向表四设备行的定义名称（配套设备费/合同设备费/小计/总计等），
    使跨表公式（如表五引用这些名称）在插行后仍指向正确行。"""
    names = wb.defined_names
    if not insertions or not names:
        return
    for name in names.values():
        attr = name.attr_text if hasattr(name, "attr_text") else None
        if not attr or f"{sheet_title}!" not in attr:
            continue
        new_attr = _shift_cell_refs(attr, sheet_title, insertions)
        if new_attr != attr:
            name.attr_text = new_attr


def _wb_of(ws) -> "Workbook":
    """返回 worksheet 所属的 Workbook（openpyxl 的 ws.parent 即 Workbook）。"""
    return ws.parent


def _clear_template_project_values(ws, sheet_name: str) -> None:
    """清空参数表/表五的具体项目值（保留格式/公式/结构）"""
    if sheet_name == "参数表":
        # 只清空真正属于"本项目"的信息单元格（项目名称/建设单位/人员/日期）。
        # 结构单元格必须保留模板默认值：项目性质 D5（费率链 VLOOKUP(项目性质,
        # 费率查询表,...) 的驱动源）、局站缩写 D11（地方缩写）、概算预算 D13、
        # 是否修正 D14、表格编号 D15、局站名称 D10（公式）等。此前把这些也清空
        # 会导致整本预算（表二/表二下浮后/表五/表一）的费率全部 #N/A。
        for coord in ["D2", "D3", "D4", "D6", "D7", "D8", "D9"]:
            ws[coord] = ""
    elif sheet_name == "表五":
        # 清空 A6 起的明细行：保留费用名称标签(列B)与公式/字符串，
        # 只把硬编码的非零数字值清零（具体项目金额），符合 AG-4「清空具体项目值，保留公式」
        import numbers
        for r in range(6, ws.max_row + 1):
            for c in range(1, 8):
                v = ws.cell(row=r, column=c).value
                if isinstance(v, numbers.Number) and not isinstance(v, bool) and v != 0:
                    ws.cell(row=r, column=c).value = None



# ═══════════════════════════════════════════════════════════════
# 表五 工程用电：从设计图纸功耗表计算本期设备总功耗
# ═══════════════════════════════════════════════════════════════

POWER_SHEET_KEYWORD = "功耗表"  # sheet 名含此关键字即视为功耗表
_POWER_STATUS_KWS = ("原有设备", "新增设备", "搬迁设备", "相关设备")
# 功耗表列布局（0-based）——固定索引仅作表头模糊匹配失败时的兜底：
# 0机柜编号 1设备 2厂家型号 3数量 4单位 5单台功耗 6功耗小计 7机柜总功耗
_POWER_COL_RACK_NO = 0
_POWER_COL_DEVICE = 1
_POWER_COL_SUBTOTAL = 6
_POWER_COL_RACK_TOTAL = 7
_POWER_SKIP_DEVICE = {"设备", "设备名称", "设备型号", "厂家型号", "数量", "单位", ""}

# 表头模糊匹配关键字：不同图纸列名有差异（如 机柜总功耗/机架总功耗/总功耗、
# 功耗小计/小计、机柜编号/机架编号 等），按包含关系匹配。顺序即优先级：
# rack_total 必须最先（"总功耗"同时命中 机柜总功耗/机架总功耗/总功耗），
# 否则 "机柜" 会被 rack_no 抢走。
_POWER_HEADER_KEYWORDS = {
    "rack_total": ["总功耗", "功耗总计", "功耗合计"],
    "subtotal": ["功耗小计", "小计功耗", "小计"],
    "rack_no": ["机柜编号", "机架编号", "机柜号", "机架号", "柜号", "机柜", "机架"],
    "device": ["设备名称", "设备型号", "设备"],
    "per_unit": ["单台功耗", "单台功率"],
}


def _power_parse_num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _power_detect_status(cells):
    """在行各列文本中找状态标记：原有/新增/搬迁/相关设备（跨列模糊匹配）"""
    for c in cells:
        if c is None:
            continue
        s = str(c).strip()
        for k in _POWER_STATUS_KWS:
            if k in s:
                return k
    return ""


def _power_is_rack_no(v) -> bool:
    """功耗表机柜编号行：如 '09-02'、'15-01'（首字符数字且含- 或纯短数字）"""
    if v is None:
        return False
    s = str(v).strip()
    return bool(s) and s[0].isdigit() and ("-" in s or len(s) <= 6)


def _power_find_columns(rows, max_header_rows: int = 10):
    """在前若干行里模糊匹配功耗表表头，返回 (列映射, 表头行号)。

    列映射 key: rack_no / device / subtotal / rack_total / per_unit（找不到的 key 缺省）。
    表头行的判定：至少同时找到 rack_no + device + (rack_total 或 subtotal)。
    """
    def _norm(s):
        return re.sub(r"[\s（）()]", "", str(s))

    for r in range(min(max_header_rows, len(rows))):
        row = rows[r]
        if not row:
            continue
        cols: dict = {}
        for c, v in enumerate(row):
            if v is None:
                continue
            s = _norm(v)
            if not s:
                continue
            for kind, kws in _POWER_HEADER_KEYWORDS.items():
                if kind in cols:
                    continue
                for kw in kws:
                    if kw in s:
                        cols[kind] = c
                        break
        if ("rack_no" in cols and "device" in cols
                and ("rack_total" in cols or "subtotal" in cols)):
            return cols, r
    return {}, None


def _power_sheet_total(ws) -> float:
    """按规则计算单个功耗表 sheet 的总功耗（W）。

    - sheet 中存在"原有设备"标记（机房已有以往项目设备）→ 只累加标记为
      新增设备/搬迁设备（利旧搬迁）的功耗：
        * 整柜都为新增/搬迁 → 用该柜"机柜总功耗"（即机架总功耗，覆盖功耗列写"/"的设备）
        * 混合柜（柜内同时含原有设备）→ 只累加柜内新增/搬迁设备的"功耗小计"
    - sheet 中无"原有设备"（机房全新）→ 累加全部机柜的"机柜总功耗"。
    列位置按表头模糊匹配（机柜总功耗/机架总功耗/总功耗 等变体），匹配失败兜底固定索引。
    """
    rows = list(ws.iter_rows(values_only=True))
    has_original = any(
        "原有设备" in str(c) for row in rows for c in row if c is not None
    )

    cols, _ = _power_find_columns(rows)
    rack_no_col = cols.get("rack_no", _POWER_COL_RACK_NO)
    device_col = cols.get("device", _POWER_COL_DEVICE)
    subtotal_col = cols.get("subtotal", _POWER_COL_SUBTOTAL)
    rack_total_col = cols.get("rack_total", _POWER_COL_RACK_TOTAL)
    per_unit_col = cols.get("per_unit")  # 可选：无功耗小计列时退而用单台功耗

    def _cell(row, idx):
        return row[idx] if idx is not None and len(row) > idx else None

    if not has_original:
        total = 0.0
        for row in rows:
            v = _power_parse_num(_cell(row, rack_total_col))
            if v is not None:
                total += v
        return total

    total = 0.0
    current_rack_total = None
    rack_devs: list = []  # [(status, 功耗小计)]

    def flush():
        nonlocal total, current_rack_total, rack_devs
        if not rack_devs:
            return
        statuses = {s for s, _ in rack_devs}
        if not (statuses & {"新增设备", "搬迁设备"}):
            rack_devs = []
            return
        if "原有设备" in statuses:
            # 混合柜：只加新增/搬迁设备自身的功耗小计
            total += sum(
                sub for st, sub in rack_devs
                if st in ("新增设备", "搬迁设备") and sub is not None
            )
        elif current_rack_total is not None:
            # 整柜都是本期新增/搬迁 → 用机架总功耗
            total += current_rack_total
        else:
            total += sum(
                sub for st, sub in rack_devs
                if st in ("新增设备", "搬迁设备") and sub is not None
            )
        rack_devs = []

    def _add_device(cells):
        dev = _cell(cells, device_col)
        if dev is None:
            return
        d = str(dev).strip()
        if d in _POWER_SKIP_DEVICE:
            return
        st = _power_detect_status(cells)
        sub = _power_parse_num(_cell(cells, subtotal_col))
        if sub is None and per_unit_col is not None:
            sub = _power_parse_num(_cell(cells, per_unit_col))
        rack_devs.append((st, sub))

    for row in rows:
        cells = list(row)
        if not cells:
            continue
        if _power_is_rack_no(_cell(cells, rack_no_col)):
            flush()
            current_rack_total = _power_parse_num(_cell(cells, rack_total_col))
            _add_device(cells)  # 机柜编号行同时是该柜第一台设备行
        elif _cell(cells, device_col):
            _add_device(cells)
    flush()
    return total


def compute_power_sheet_totals(drawing_path) -> list:
    """从设计图纸 Excel 中找出所有功耗表 sheet，按规则计算各 sheet 本期总功耗（W）。

    返回 [(sheet名, 总功耗W), ...]；图纸缺失/无功耗表/读取失败返回 []。
    """
    from openpyxl import load_workbook

    path = Path(drawing_path)
    if not path.exists():
        return []
    try:
        wb = load_workbook(str(path), read_only=True, data_only=True)
    except Exception:
        return []
    results = []
    for sn in wb.sheetnames:
        if POWER_SHEET_KEYWORD in sn:
            try:
                total = _power_sheet_total(wb[sn])
            except Exception:
                continue
            if total and total > 0:
                results.append((sn, round(total, 4)))
    return results


def format_power_term(v: float) -> str:
    """公式里的功耗数字格式化：整数不带小数，其余最多 4 位小数并去尾零"""
    r = round(v, 4)
    if r == int(r):
        return str(int(r))
    return f"{r:.4f}".rstrip("0").rstrip(".")

# 表四设备可编辑列 → DB 字段（与下方两处写入序号一一对应）；G/H/I 是公式列，故不在表内。
# equipment_category 没有对应单元格（只是分区路由字段），因此不在这里。
TABLE_4_EQUIPMENT_COLS = {
    "B": "equipment_name", "C": "equipment_spec", "D": "unit", "E": "quantity",
    "F": "unit_price", "J": "remark", "K": "material_code", "L": "needs_installation",
}


def write_table_4_equipment_v2(wb, equipment: list[dict], config: dict,
                               coord_out: dict | None = None):
    """按预算模板结构重写表四设备 sheet（复用模板行 + 超出插行）

    equipment 每项: {equipment_name, equipment_spec, unit, quantity, unit_price,
                     material_code, needs_installation, equipment_category, remark}
    （可选键 "_record_id"：该行对应的 DB 主键；只用于 coord_out 登记，不写单元格）
    config: {logistics_rate, warehouse_rate, delivery_rate, e2e_delivery_rate, wh2_rate, delivery2_rate}

    coord_out: 可选传出字典。传入时每写一条设备登记一条
        {行号: {"record_id": <该条 _record_id 或 None>, "cols": TABLE_4_EQUIPMENT_COLS}}，
        行号是插行后的最终行号（1 基，与 openpyxl/Excel 一致）。行按大类/子组分布，
        不连续；只有数据行登记，大类标题行/子组头/小计行/附加费行都不登记。
    """
    if "表四设备" in wb.sheetnames:
        ws = wb["表四设备"]
    else:
        ws = wb.create_sheet("表四设备")

    # 插行点记录 + 本函数动态写入的公式坐标集合（AG-6）
    # 插行只移动单元格、不改写其他单元格公式；后续按插行点对模板公式做行号移位，
    # 而本函数动态写入的 G/H/I 公式已使用最终行号，需跳过。
    insertions: list = []
    dyn_cells: set = set()
    # 每大类的溢出行号（超出预留行的实际插入行，最终行号）——用于把溢出金额计入
    # 大类最后一个"小计N.M"的 SUM 范围（C1 残余修复）。
    overflow_by_cat: dict[str, list] = {c: [] for c in ["一", "二", "三", "四", "五"]}

    # 按大类分组（保持模板行号顺序）
    from collections import OrderedDict
    grouped: dict[str, list] = OrderedDict()
    for cat in ["一", "二", "三", "四", "五"]:
        grouped[cat] = [e for e in equipment if (e.get("equipment_category") or "二") == cat]

    # 每大类：填入预留行，超出则插行
    # shift 累计 insert_rows 造成的行号偏移：插行会整体下移后续所有行，
    # 因此后面大类（含附加费行）的目标行号都要加上 shift
    shift = 0
    # 记录每大类实际填入的数据行（供 category 三/一 小计 SUM 重写）
    cat_data_rows: dict[str, list] = {c: [] for c in ["一", "二", "三", "四", "五"]}
    # category 一 子组结构：equipment_type → (子组号, 该子组预留数据行列表)
    # 对应模板：1.1 cabinet / 1.2 pdu / 1.3 cable_mgmt / 1.4 optical_protector
    CAT1_SUBGROUPS = {
        "cabinet": ("1.1", [12]),
        "pdu": ("1.2", [16, 17, 18]),
        "cable_mgmt": ("1.3", [22, 23, 24, 25, 26, 27]),
        "optical_protector": ("1.4", [31, 32]),
    }
    # category 二 子组划分：TABLE4_EQUIPMENT_ROWS["二"] 的 51 个预留行按模板 2.1…2.6 分段
    # （2.1[44] 2.2[49] 2.3[54-75] 2.4[80-100] 2.5[105-108] 2.6[113,114]）。
    # CAT2_SUB_OF[i] = 第 i 个设备所属子组号，用于按实际数据行重写各 2.x 小计 SUM
    # （模板小计 SUM 含尾部 spacer 空行，且插行后依赖 spacer 位置，需显式重写）。
    CAT2_SUB_OF = (["2.1"] * 1 + ["2.2"] * 1 + ["2.3"] * 22 + ["2.4"] * 21
                   + ["2.5"] * 4 + ["2.6"] * 2)
    cat2_sub_rows: dict[str, list] = {}
    for cat, items in grouped.items():
        if cat == "一":

            # category 一：按 equipment_type 归入对应子组，每种子组内顺序填
            sub_by_type: dict[str, list] = {}
            for eq in items:
                t = (eq.get("equipment_type") or "").lower()
                sub_by_type.setdefault(t, []).append(eq)
            # 子组顺序：固定 1.1→1.2→1.3→1.4；未知 type 归入 1.1 之后
            ordered_subgroups = []
            for t in ["cabinet", "pdu", "cable_mgmt", "optical_protector"]:
                if t in sub_by_type:
                    ordered_subgroups.append((t, sub_by_type[t]))
            # 未识别的 type 追加到最后一个子组
            for t, eqs in sub_by_type.items():
                if t not in ["cabinet", "pdu", "cable_mgmt", "optical_protector"]:
                    ordered_subgroups.append((t, eqs))
            # 子组号 → 实际填入的数据行（预留 + 插行），供子组小计 SUM 重写
            sub_data_rows: dict[str, list] = {}
            # 每个子组：填预留行，超出插行
            for sub_idx, (t, eqs) in enumerate(ordered_subgroups):
                sub_no, sub_rows = CAT1_SUBGROUPS.get(t, (f"1.{sub_idx + 1}", []))
                if not sub_rows:
                    # 无预留槽位的子组：追加到 category 一 区域末尾（用最后子组末尾）
                    sub_rows = [32]
                for j, eq in enumerate(eqs):
                    if j < len(sub_rows):
                        row = sub_rows[j] + shift
                    else:
                        insert_at = (sub_rows[-1] + shift + 1)
                        ws.insert_rows(insert_at)
                        insertions.append((insert_at, 1))
                        shift += 1
                        row = insert_at
                        overflow_by_cat[cat].append(row)
                    sub_data_rows.setdefault(sub_no, []).append(row)
                    ws.cell(row=row, column=1, value=f"{sub_no}.{j + 1}")
                    cat_data_rows[cat].append(row)
                    ws.cell(row=row, column=2, value=eq.get("equipment_name", ""))
                    ws.cell(row=row, column=3, value=eq.get("equipment_spec", ""))
                    ws.cell(row=row, column=4, value=eq.get("unit", ""))
                    ws.cell(row=row, column=5, value=eq.get("quantity", 0))
                    ws.cell(row=row, column=6, value=eq.get("unit_price", 0))
                    ws.cell(row=row, column=10, value=eq.get("remark", ""))
                    ws.cell(row=row, column=11, value=eq.get("material_code", ""))
                    ws.cell(row=row, column=12, value="是" if eq.get("needs_installation", True) else "否")
                    # 设备数据行单价/金额列统一为两位小数，避免模板会计格式把 0 显示成横杠"-"
                    for _col in (6, 7, 8, 9):
                        ws.cell(row=row, column=_col).number_format = "0.00"
                    ws.cell(row=row, column=7, value=f"=F{row}*E{row}")
                    ws.cell(row=row, column=8, value=f"=G{row}*0.13")
                    ws.cell(row=row, column=9, value=f"=G{row}+H{row}")
                    dyn_cells.update({f"G{row}", f"H{row}", f"I{row}"})
                    if coord_out is not None:
                        # 写一行、记一行：row 已是插行后的最终行号（category 一）
                        coord_out[row] = {"record_id": eq.get("_record_id"),
                                          "cols": TABLE_4_EQUIPMENT_COLS}
            # ── 子组小计 / 汇总 小计1 公式重写 ──
            # AG-6 移位修正只改公式里的行号，无法让小计 SUM 覆盖插入的溢出行；
            # 这里按各子组实际数据行重写子组小计，并按实际小计行号重写汇总 小计1。
            subtotal_rows: dict[str, int] = {}   # B列文本("小计1.1"等) → 实际行号
            agg_row = None
            for r in range(1, ws.max_row + 1):
                b = ws.cell(row=r, column=2).value
                if isinstance(b, str) and b.startswith("小计1."):
                    subtotal_rows[b] = r
                elif isinstance(b, str) and b == "小计1" and agg_row is None:
                    agg_row = r
            # 每个有数据的子组：小计 = SUM(该子组全部实际数据行)
            for sub_no, rows in sub_data_rows.items():
                st_row = subtotal_rows.get(f"小计{sub_no}")
                if st_row is None:
                    continue
                first, last = rows[0], rows[-1]
                ws.cell(row=st_row, column=7, value=f"=SUM(G{first}:G{last})")
                ws.cell(row=st_row, column=8, value=f"=SUM(H{first}:H{last})")
                ws.cell(row=st_row, column=9, value=f"=SUM(I{first}:I{last})")
                dyn_cells.update({f"G{st_row}", f"H{st_row}", f"I{st_row}"})
            # 汇总 小计1：引用 4 个子组小计的实际行号
            if agg_row is not None:
                subs = [subtotal_rows[k] for k in
                        ["小计1.1", "小计1.2", "小计1.3", "小计1.4"] if k in subtotal_rows]
                if len(subs) == 4:
                    ws.cell(row=agg_row, column=7, value="=SUM(" + ",".join(f"G{r}" for r in subs) + ")")
                    ws.cell(row=agg_row, column=8, value="=SUM(" + ",".join(f"H{r}" for r in subs) + ")")
                    ws.cell(row=agg_row, column=9, value="=SUM(" + ",".join(f"I{r}" for r in subs) + ")")
                    dyn_cells.update({f"G{agg_row}", f"H{agg_row}", f"I{agg_row}"})
            continue  # category 一 已单独处理

        rows = TABLE4_EQUIPMENT_ROWS.get(cat, [])
        for i, eq in enumerate(items):
            if i < len(rows):
                # 预留行：模板行号已因之前大类的插行而整体下移
                row = rows[i] + shift
            else:
                # 超出预留行：在大类最后一个数据行之后插入新行
                insert_at = (rows[-1] + shift + 1) if rows else 44 + shift + i
                ws.insert_rows(insert_at)
                insertions.append((insert_at, 1))
                shift += 1
                row = insert_at
                overflow_by_cat[cat].append(row)
            # A 列序号：category 三 用 3.1.1/3.1.2/... 连续编号（3.1 是子组头）
            if cat == "三":
                ws.cell(row=row, column=1, value=f"3.1.{i + 1}")
            cat_data_rows[cat].append(row)
            if cat == "二":
                # 子组号(2.1…2.6) → 实际数据行，供子组小计 SUM 重写（category 二 加固）。
                # 溢出行总落在最后一个子组(2.6)末尾，故 i 超出预留时归入最后子组。
                _sub = CAT2_SUB_OF[i] if i < len(CAT2_SUB_OF) else CAT2_SUB_OF[-1]
                cat2_sub_rows.setdefault(_sub, []).append(row)
            ws.cell(row=row, column=2, value=eq.get("equipment_name", ""))
            ws.cell(row=row, column=3, value=eq.get("equipment_spec", ""))
            ws.cell(row=row, column=4, value=eq.get("unit", ""))
            ws.cell(row=row, column=5, value=eq.get("quantity", 0))
            ws.cell(row=row, column=6, value=eq.get("unit_price", 0))
            ws.cell(row=row, column=10, value=eq.get("remark", ""))
            ws.cell(row=row, column=11, value=eq.get("material_code", ""))
            ws.cell(row=row, column=12, value="是" if eq.get("needs_installation", True) else "否")
            # 设备数据行单价/金额列统一为普通两位小数格式，避免模板会计格式把 0 显示成横杠"-"
            for _col in (6, 7, 8, 9):  # F/G/H/I：单价、合计除税、增值税、含税
                ws.cell(row=row, column=_col).number_format = "0.00"
            # G/H/I 公式一律按实际行号重写：插行后模板公式仍指向旧行号，已失效
            ws.cell(row=row, column=7, value=f"=F{row}*E{row}")
            ws.cell(row=row, column=8, value=f"=G{row}*0.13")
            ws.cell(row=row, column=9, value=f"=G{row}+H{row}")
            dyn_cells.update({f"G{row}", f"H{row}", f"I{row}"})
            if coord_out is not None:
                # 写一行、记一行：row 已是插行后的最终行号（category 二/三/四/五）
                coord_out[row] = {"record_id": eq.get("_record_id"),
                                  "cols": TABLE_4_EQUIPMENT_COLS}

    # ── category 一/三 设备行格式统一 ──
    # 模板 category 一/三 数据行格式内部不一致（category 一 1.3 子组 11号，category 三 131 行 9号，
    # 插行产生的行无边框/默认格式）。统一为 category 二 数据行标准格式：10号宋体 + 列对齐 + thin 全边框。
    _fmt_cats = [c for c in ["一", "三"] if cat_data_rows.get(c)]
    if _fmt_cats:
        from openpyxl.styles import Font as _Font, Alignment as _Alignment, Border as _Border, Side as _Side
        _S = _Side(style="thin")
        _full_border = _Border(left=_S, right=_S, top=_S, bottom=_S)
        # 列 → (水平对齐, 是否 wrap)（参照 category 二 数据行 44）
        _col_style = {
            1: ("center", True), 2: ("left", True), 3: ("justify", True),
            4: ("center", False), 5: ("right", True), 6: ("right", True),
            7: ("right", True), 8: ("right", False), 9: ("right", False),
            10: ("left", True), 11: ("left", True), 12: ("left", True),
        }
        for c in _fmt_cats:
            for row in cat_data_rows[c]:
                ws.row_dimensions[row].height = 14.0
                for col, (halign, wrap) in _col_style.items():
                    cell = ws.cell(row=row, column=col)
                    cell.font = _Font(name="宋体", size=10)
                    cell.alignment = _Alignment(horizontal=halign, vertical="center", wrap_text=wrap)
                    cell.border = _full_border

    # 附加费百分比写模板行（动态定位，避免插行后固定行号偏移）
    # 一配套器材：干线物流费行 r → 小计1(r-1)；省库仓储/末端配送紧随其后
    for r in range(1, ws.max_row + 1):
        if ws.cell(row=r, column=2).value == "干线物流费":
            ws.cell(row=r, column=7, value=f"=G{r-1}*{config.get('logistics_rate', 0.0517)}")
            ws.cell(row=r + 1, column=7, value=f"=G{r-1}*{config.get('warehouse_rate', 0.0364)}")
            ws.cell(row=r + 2, column=7, value=f"=G{r-1}*{config.get('delivery_rate', 0.0263)}")
            dyn_cells.update({f"G{r}", f"G{r+1}", f"G{r+2}"})
            break
    # 二主合同设备：端到端配送费行 r → 小计一(r-1)；省库仓储/末端配送紧随其后
    for r in range(1, ws.max_row + 1):
        if ws.cell(row=r, column=2).value == "端到端配送费":
            ws.cell(row=r, column=7, value=f"=G{r-1}*{config.get('e2e_delivery_rate', 0.0134)}")
            ws.cell(row=r + 1, column=7, value=f"=G{r-1}*{config.get('wh2_rate', 0.0364)}")
            ws.cell(row=r + 2, column=7, value=f"=G{r-1}*{config.get('delivery2_rate', 0.0046)}")
            dyn_cells.update({f"G{r}", f"G{r+1}", f"G{r+2}"})
            break

    # ── category 三 利旧/搬迁设备：小计/合计三 公式动态重写 ──
    # 模板 category 三 的小计(=G130)只引用单台设备，且插行后行号会变。
    # 这里按实际数据行范围重写小计 =SUM(数据行) 和合计三 =小计。
    if cat_data_rows.get("三"):
        rows3 = cat_data_rows["三"]
        first3, last3 = rows3[0], rows3[-1]
        # 定位 category 三 的小计行：B列 == "小计"，且位于 last3 之后
        subtotal3_row = None
        for r in range(last3 + 1, ws.max_row + 1):
            if ws.cell(row=r, column=2).value == "小计":
                subtotal3_row = r
                break
        if subtotal3_row is not None:
            ws.cell(row=subtotal3_row, column=7, value=f"=SUM(G{first3}:G{last3})")
            ws.cell(row=subtotal3_row, column=8, value=f"=SUM(H{first3}:H{last3})")
            ws.cell(row=subtotal3_row, column=9, value=f"=SUM(I{first3}:I{last3})")
            dyn_cells.update({f"G{subtotal3_row}", f"H{subtotal3_row}", f"I{subtotal3_row}"})
            # 合计三引用小计
            for r in range(subtotal3_row + 1, ws.max_row + 1):
                if ws.cell(row=r, column=2).value == "合计三":
                    ws.cell(row=r, column=7, value=f"=G{subtotal3_row}")
                    ws.cell(row=r, column=8, value=f"=H{subtotal3_row}")
                    ws.cell(row=r, column=9, value=f"=I{subtotal3_row}")
                    dyn_cells.update({f"G{r}", f"H{r}", f"I{r}"})
                    break

    # ── category 二 子组小计 公式重写（与 category 一 一致）──
    # 模板各 2.x 小计的 SUM 范围包含尾部 spacer 空行（如 小计2.6 =SUM(G113:G115)，
    # r115 是 spacer 不填设备）；溢出插行发生在最后一个子组(2.6)末尾时，移位后的
    # SUM 既含多余空行、又隐式依赖 spacer 位置。这里按各子组实际数据行显式重写。
    if cat2_sub_rows:
        cat2_subtotal_rows: dict[str, int] = {}
        for r in range(1, ws.max_row + 1):
            b = ws.cell(row=r, column=2).value
            if isinstance(b, str) and b.startswith("小计2."):
                cat2_subtotal_rows[b] = r
        for sub_no, rows2 in cat2_sub_rows.items():
            st_row = cat2_subtotal_rows.get(f"小计{sub_no}")
            if st_row is None:
                continue
            first, last = rows2[0], rows2[-1]
            ws.cell(row=st_row, column=7, value=f"=SUM(G{first}:G{last})")
            ws.cell(row=st_row, column=8, value=f"=SUM(H{first}:H{last})")
            ws.cell(row=st_row, column=9, value=f"=SUM(I{first}:I{last})")
            dyn_cells.update({f"G{st_row}", f"H{st_row}", f"I{st_row}"})

    # ── 插行后公式行号修正（AG-6）──
    # insert_rows 只移动单元格、不重写其他单元格里的公式，模板的小计/合计/总计
    # 等公式仍引用旧行号。此处按各插行点累积移位统一修正；本函数动态写入的
    # G/H/I 公式已使用最终行号，跳过不改。同时更新指向表四设备行的定义名称，
    # 让表五等跨表公式仍指向正确行。
    if insertions:
        sheet_title = ws.title
        for row_cells in ws.iter_rows():
            for cell in row_cells:
                v = cell.value
                if isinstance(v, str) and v.startswith("=") and cell.coordinate not in dyn_cells:
                    shifted = _shift_cell_refs(v, sheet_title, insertions)
                    if shifted != v:
                        cell.value = shifted
        _shift_table4_defined_names(wb, sheet_title, insertions)

    # ── 溢出行 SUM 范围扩展（C1 残余，AG-6 补全）──
    # 移位修正只重写公式里的行号引用，当某大类最后一个"小计N.M"的 SUM 终点
    # < 首个插行点时（如大类一 小计1.4 =SUM(G31:G32) 在 33、34 插行），溢出行的金额
    # 不会被计入该小计。这里把该类最后一个"小计N.M"的 SUM 终点扩展到最后一个溢出行。
    # 安全规则：仅当溢出行紧邻 SUM 终点（first_overflow == sum_end + 1，中间无 spacer）
    # 且溢出行为连续块时才扩展；有大类二/四 那种 trailing spacer 时跳过，避免重复计数。
    if any(overflow_by_cat.values()):
        for cat in ["一", "二", "三", "四", "五"]:
            overflows = overflow_by_cat[cat]
            if not overflows:
                continue
            first_over, last_over, n_over = overflows[0], overflows[-1], len(overflows)
            # 溢出行是连续插入在预留行之后的，最后一个溢出行之后紧邻的就是该大类的
            # 最后一个"小计N.M"（汇总"小计N"还在其后），取其公式做 SUM 终点扩展。
            target = None
            for r in range(last_over + 1, ws.max_row + 1):
                b = ws.cell(row=r, column=2).value
                if isinstance(b, str) and b.startswith("小计"):
                    target = r
                    break
            if target is None:
                continue
            g = ws.cell(row=target, column=7).value
            m = re.match(r"^=SUM\(G(\d+):G(\d+)\)$", g) if isinstance(g, str) else None
            if not m:
                continue
            sum_start, sum_end = int(m.group(1)), int(m.group(2))
            if first_over == sum_end + 1 and last_over == sum_end + n_over:
                ws.cell(row=target, column=7, value=f"=SUM(G{sum_start}:G{last_over})")

    return ws


# =====================================================================
# 表三甲 / 表三丙 —— 填模板干净 sheet（保留模板表头/占位行/公式）
# =====================================================================
# 模板行结构依赖（模板 预算模板.xlsx 手工清理后的固定结构，行结构变更需同步更新）：
#   表三甲：r1 标题公式、r2 表号、r3-5 表头+罗马数字、r6 数据占位符、r7 统计项占位符、
#           r8 空、r9-r26 数据区（18 行，H=F*E / I=G*E 预置公式，A-G 空）、
#           r27 小计 =SUBTOTAL(109,H8:H26)/=SUM(I8:I26)、r28 再小计 =H27*改扩建系数*特殊地区人工系数、
#           r29 总计 =ROUND(H28,2)、r30 签字、r32 哨兵
#   表三丙：r1 标题公式、r2 表号、r3-6 表头+罗马数字、r7 数据占位符、r8 统计项占位符、
#           r9 空（A9:C9 合并）、r10-r17 数据区（8 行，I=E*G / J=I*H 预置公式，A-H 空）、
#           r18-20 空、r21 总计 =ROUND(SUBTOTAL(109,J8:J19),2)、r22 再总计 =ROUND(J21,2)、
#           r23 签字、r24 哨兵、r29 F29 模板残留 =0.18*2 需清理


# 表三甲可编辑列 → DB 字段（与下方写入序号一一对应）；H/I 是公式列，故不在表内。
TABLE_3A_COLS = {
    "B": "quota_no", "C": "quota_name", "D": "unit",
    "E": "quantity", "F": "skilled_days", "G": "unskilled_days",
}


def write_table_3a_template(ws, rows: list[dict], coord_out: dict | None = None) -> None:
    """往模板表三甲 sheet 数据区填数据，保留模板表头/占位行/H/I 公式/小计-总计公式。

    rows 每项: {quota_no, quota_name, unit, quantity, skilled_days, unskilled_days}
    （可选键 "_record_id"：该行对应的 DB 主键；只用于 coord_out 登记，不写单元格）
    数据区 r9-r26（18 行），只写 A-G；H(=F*E) I(=G*E) 保留模板公式。
    行数超出 18 时在小计行(27)上方插行，并对模板公式/定义名称做行号移位。

    coord_out: 可选传出字典。传入时每写一行登记一条
        {行号: {"record_id": <该行 _record_id 或 None>, "cols": TABLE_3A_COLS}}。
        行号是插行后的最终行号（1 基，与 openpyxl/Excel 一致）。
    """
    # 数据区边界（与模板小计 =SUBTOTAL(109,H8:H26) 对齐）
    DATA_FIRST, DATA_LAST = 9, 26
    DATA_CAP = DATA_LAST - DATA_FIRST + 1  # 18
    SUBTOTAL_ROW = 27  # 小计（模板原始行号）；再小计=28、总计=29

    _clear_cols_for_rows(ws, DATA_FIRST, DATA_LAST)  # 清 A-F/J/K/L（非公式列）
    for r in range(DATA_FIRST, DATA_LAST + 1):       # 再清 G（普工，值列，_clear_cols_for_rows 不覆盖）
        if ws.cell(row=r, column=7).value is not None:
            ws.cell(row=r, column=7).value = None
    # H/I 是模板公式列，不清（保留预置 =F*E / =G*E）

    data_rows: list[int] = []
    insertions: list = []  # (pos, count)，pos 为模板原始行号位置
    dyn_cells: set = set()  # 本函数动态写入的公式坐标（插行后行号已是最终值，移位时跳过）
    data = rows or []
    shift = 0
    for i, r in enumerate(data):
        if i < DATA_CAP:
            row = DATA_FIRST + i + shift
        else:
            insert_at = DATA_LAST + shift + 1  # 小计行(27)上方插行
            ws.insert_rows(insert_at)
            insertions.append((insert_at, 1))
            shift += 1
            row = insert_at
        data_rows.append(row)
        ws.cell(row=row, column=1, value=i + 1)                                 # A 序号
        ws.cell(row=row, column=2, value=r.get("quota_no", ""))                 # B 定额编号
        ws.cell(row=row, column=3, value=r.get("quota_name", ""))               # C 项目名称
        ws.cell(row=row, column=4, value=r.get("unit", ""))                     # D 单位
        ws.cell(row=row, column=5, value=r.get("quantity", 0) or 0)             # E 数量
        ws.cell(row=row, column=6, value=r.get("skilled_days", 0) or 0)         # F 技工
        ws.cell(row=row, column=7, value=r.get("unskilled_days", 0) or 0)       # G 普工
        # 数值列统一为两位小数格式（模板数据行会计格式，避免 0 显示成横杠"-"）
        ws.cell(row=row, column=5).number_format = "0.00"
        ws.cell(row=row, column=6).number_format = "0.00"
        ws.cell(row=row, column=7).number_format = "0.00"
        if coord_out is not None:
            # 写一行、记一行：行号此时已是插行后的最终行号，登记坐标 → DB 记录+字段
            coord_out[row] = {"record_id": r.get("_record_id"), "cols": TABLE_3A_COLS}
        if row > DATA_LAST:
            # 插行产生的行没有模板预置 H(=F*E)/I(=G*E) 公式，需按最终行号补齐；
            # 预留行(≤DATA_LAST)的 H/I 模板公式已指向自身行，保持不变。
            ws.cell(row=row, column=8, value=f"=F{row}*E{row}")
            ws.cell(row=row, column=9, value=f"=G{row}*E{row}")
            ws.cell(row=row, column=8).number_format = "0.00"
            ws.cell(row=row, column=9).number_format = "0.00"
            dyn_cells.update({f"H{row}", f"I{row}"})
            # openpyxl insert_rows 不复制样式：从模板最后预留行(DATA_LAST)复制
            # 字体/对齐/行高，补 thin 全边框，与模板数据行一致（避免插行行显示
            # 默认 11号 + 无对齐，与预留行字体大小/对齐不一致）。
            import copy as _copy
            from openpyxl.styles import Border as _Border, Side as _Side
            _s = _Side(style="thin")
            _tmpl_row = DATA_LAST  # 模板最后预留行（插行前固定，插行在其后不影响）
            ws.row_dimensions[row].height = ws.row_dimensions[_tmpl_row].height
            for col in range(1, 10):
                _c = ws.cell(row=row, column=col)
                _t = ws.cell(row=_tmpl_row, column=col)
                _c.border = _Border(left=_s, right=_s, top=_s, bottom=_s)
                if _t.font is not None and _t.font != _c.font:
                    _c.font = _copy.copy(_t.font)
                if _t.alignment is not None and _t.alignment != _c.alignment:
                    _c.alignment = _copy.copy(_t.alignment)

    if insertions:
        # insert_rows 只移动单元格、不改写其他单元格公式；对小计/再小计/总计等模板公式
        # 按插行点做行号移位，并更新指向表三甲行的定义名称（表五跨表公式依赖）。
        sheet_title = ws.title
        for row_cells in ws.iter_rows():
            for cell in row_cells:
                v = cell.value
                if isinstance(v, str) and v.startswith("=") and cell.coordinate not in dyn_cells:
                    shifted = _shift_cell_refs(v, sheet_title, insertions)
                    if shifted != v:
                        cell.value = shifted
        _shift_table4_defined_names(_wb_of(ws), sheet_title, insertions)

    # 小计 SUM 范围：仅在溢出把数据区扩到模板范围(H8:H26)之外时重写到实际最后数据行；
    # 未溢出时保留模板公式不动。再小计/总计引用小计行已随移位自动正确。
    last_data = data_rows[-1] if data_rows else DATA_FIRST
    if last_data > DATA_LAST:
        subtotal = _shift_table4_row(SUBTOTAL_ROW, insertions)  # 插行后小计行实际行号
        ws.cell(row=subtotal, column=8, value=f"=SUBTOTAL(109,H8:H{last_data})")
        ws.cell(row=subtotal, column=9, value=f"=SUM(I8:I{last_data})")


# 表三丙可编辑列 → DB 字段（与下方写入序号一一对应）；I/J 是公式列，故不在表内。
TABLE_3C_COLS = {
    "B": "quota_no", "C": "quota_name", "D": "unit", "E": "quantity",
    "F": "machine_name", "G": "machine_qty_per_unit", "H": "machine_unit_price",
}


def write_table_3c_template(ws, rows: list[dict], coord_out: dict | None = None) -> None:
    """往模板表三丙 sheet 数据区填数据。

    rows 每项: {quota_no, quota_name, unit, quantity, machine_name,
                machine_qty_per_unit, machine_unit_price}
    （可选键 "_record_id"：该行对应的 DB 主键；只用于 coord_out 登记，不写单元格）
    数据区 r10-r17（8 行），只写 A-H；I(=E*G) J(=I*H) 保留模板公式。
    行数超出 8 时在总计行(21)上方插行 + 公式移位。同时按区域清理模板 F29 残留
    (=0.18*2)，插行会把它下移，故从 r29 起迭代到 ws.max_row 清除。

    coord_out: 可选传出字典。传入时每写一行登记一条
        {行号: {"record_id": <该行 _record_id 或 None>, "cols": TABLE_3C_COLS}}。
        行号是插行后的最终行号（1 基，与 openpyxl/Excel 一致）。
    """
    DATA_FIRST, DATA_LAST = 10, 17
    DATA_CAP = DATA_LAST - DATA_FIRST + 1  # 8
    TOTAL_ROW = 21  # 总计（模板原始行号）；再总计=22

    # 清 A-H（非公式列），保留 I/J 公式。模板数据行 A-H 为空，这里按需清以免残留旧值
    for r in range(DATA_FIRST, DATA_LAST + 1):
        for col in (1, 2, 3, 4, 5, 6, 7, 8):
            c = ws.cell(row=r, column=col)
            if c.value is not None:
                c.value = None

    data_rows: list[int] = []
    insertions: list = []
    dyn_cells: set = set()  # 本函数动态写入的公式坐标（插行后行号已是最终值，移位时跳过）
    data = rows or []
    shift = 0
    for i, r in enumerate(data):
        if i < DATA_CAP:
            row = DATA_FIRST + i + shift
        else:
            insert_at = DATA_LAST + shift + 1  # 总计行(21)上方插行
            ws.insert_rows(insert_at)
            insertions.append((insert_at, 1))
            shift += 1
            row = insert_at
        data_rows.append(row)
        ws.cell(row=row, column=1, value=i + 1)                                 # A 序号
        ws.cell(row=row, column=2, value=r.get("quota_no", ""))                 # B 定额编号
        ws.cell(row=row, column=3, value=r.get("quota_name", ""))               # C 项目名称
        ws.cell(row=row, column=4, value=r.get("unit", ""))                     # D 单位
        ws.cell(row=row, column=5, value=r.get("quantity", 0) or 0)             # E 数量
        ws.cell(row=row, column=6, value=r.get("machine_name", ""))             # F 仪表名称
        ws.cell(row=row, column=7, value=r.get("machine_qty_per_unit", 0) or 0)  # G 消耗量(台班)
        ws.cell(row=row, column=8, value=r.get("machine_unit_price", 0) or 0)   # H 单价(元)
        # 数值列统一为两位小数格式（模板数据行会计格式，避免 0 显示成横杠"-"）
        ws.cell(row=row, column=5).number_format = "0.00"
        ws.cell(row=row, column=7).number_format = "0.00"
        ws.cell(row=row, column=8).number_format = "0.00"
        if coord_out is not None:
            # 写一行、记一行：行号此时已是插行后的最终行号，登记坐标 → DB 记录+字段
            coord_out[row] = {"record_id": r.get("_record_id"), "cols": TABLE_3C_COLS}
        if row > DATA_LAST:
            # 插行产生的行没有模板预置 I(=E*G)/J(=I*H) 公式，需按最终行号补齐；
            # 预留行(≤DATA_LAST)的 I/J 模板公式已指向自身行，保持不变。
            ws.cell(row=row, column=9, value=f"=E{row}*G{row}")
            ws.cell(row=row, column=10, value=f"=I{row}*H{row}")
            ws.cell(row=row, column=9).number_format = "0.00"
            ws.cell(row=row, column=10).number_format = "0.00"
            dyn_cells.update({f"I{row}", f"J{row}"})
            # openpyxl insert_rows 不复制样式：从模板最后预留行(DATA_LAST)复制
            # 字体/对齐/行高，补 thin 全边框，与模板数据行一致（避免插行行显示
            # 默认 11号 + 无对齐，与预留行字体大小/对齐不一致）。
            import copy as _copy
            from openpyxl.styles import Border as _Border, Side as _Side
            _s = _Side(style="thin")
            _tmpl_row = DATA_LAST  # 模板最后预留行（插行前固定，插行在其后不影响）
            ws.row_dimensions[row].height = ws.row_dimensions[_tmpl_row].height
            for col in range(1, 11):
                _c = ws.cell(row=row, column=col)
                _t = ws.cell(row=_tmpl_row, column=col)
                _c.border = _Border(left=_s, right=_s, top=_s, bottom=_s)
                if _t.font is not None and _t.font != _c.font:
                    _c.font = _copy.copy(_t.font)
                if _t.alignment is not None and _t.alignment != _c.alignment:
                    _c.alignment = _copy.copy(_t.alignment)

    if insertions:
        sheet_title = ws.title
        for row_cells in ws.iter_rows():
            for cell in row_cells:
                v = cell.value
                if isinstance(v, str) and v.startswith("=") and cell.coordinate not in dyn_cells:
                    shifted = _shift_cell_refs(v, sheet_title, insertions)
                    if shifted != v:
                        cell.value = shifted
        _shift_table4_defined_names(_wb_of(ws), sheet_title, insertions)

    # 总计 SUM 范围：仅在溢出把数据区扩到模板范围(J8:J19)之外时重写到实际最后数据行；
    # 未溢出时保留模板公式不动。再总计引用总计行已随移位自动正确。
    last_data = data_rows[-1] if data_rows else DATA_FIRST
    if last_data > DATA_LAST:
        total = _shift_table4_row(TOTAL_ROW, insertions)  # 插行后总计行实际行号
        ws.cell(row=total, column=10, value=f"=ROUND(SUBTOTAL(109,J8:J{last_data}),2)")

    # 模板残留清理：模板 F29 残留 =0.18*2 公式（该行在本函数数据区之下）。
    # 溢出插行会把该残留随插行下移（溢出 1 行 → F30，溢出 4 行 → F33），
    # 因此不能用绝对行号锚定，改为从残留起始行(29)迭代到 ws.max_row，
    # 清除 F 列所有残留公式（含 0.18 的 = 公式）。
    # 只清含 0.18 的公式：签字(CONCATENATE, r23)/哨兵(r24)在 r29 之上且不含 0.18，
    # 新插行数据行的 I/J 公式(=E*G/=I*H)在 I/J 列且不含 0.18，均不会被误清。
    for r in range(29, ws.max_row + 1):
        v = ws.cell(row=r, column=6).value
        if isinstance(v, str) and v.startswith("=") and "0.18" in v:
            ws.cell(row=r, column=6).value = None
