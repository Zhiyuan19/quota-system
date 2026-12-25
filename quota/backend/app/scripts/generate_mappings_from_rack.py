"""
装架图 → 映射规则 自动生成工具

从装架图 Excel 中提取设备清单和耗材表，
基于教学案例（2017通信工程预算定额）中学习到的映射规律，
自动生成 mapping_rules（映射规则）。

用法:
    python -m app.scripts.generate_mappings_from_rack \\
        --rack "路径/装架图.xlsx" \\
        --output 映射规则.csv
        [--db data/quota.db]
        [--import-db]   # 直接写入数据库

映射知识来源:
    - 预算文件 信息填写表 (410 行) — 线路/管道/设备安装的定额映射模板
    - 预算文件 表三甲 — 网络设备安装工序链
    - 预算文件 表四设备/主材 — 设备与材料的分类
"""

import argparse
import csv
import datetime
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pandas as pd

# ═══════════════════════════════════════════════════════════════
# 第一部份：映射知识库 (从教学案例中学到的映射规律)
# ═══════════════════════════════════════════════════════════════

# ─── 1.1 设备分类 ─────────────────────────────────────────────

# 设备类型识别规则: (关键词列表, 设备类型)
EQUIPMENT_CLASSIFIERS = [
    # 服务器类
    (["超节点", "服务器", "Atlas", "SuperPoD"], "server"),
    # 路由器类（必须在交换机前面，因为 DC-Leaf 路由器包含 "Leaf"）
    (["路由器", "Router", "STN"], "router"),
    # 交换机类
    (["交换机", "Spine", "Leaf", "S6850", "CE16808", "S6805", "S5552"], "switch"),
    # 网络安全设备
    (["防火墙", "IPS", "抗D", "DDOS", "安全设备"], "security"),
    # 存储设备
    (["存储阵列", "存储", "阵列"], "storage"),
    # 光模块
    (["光模块", "400G", "SFP", "QSFP"], "optical_module"),
    # 光纤跳线
    (["光纤", "跳纤", "尾纤", "LC-LC", "LC-SC", "FC-FC"], "fiber_cable"),
    # 网线
    (["网线", "六类", "超五类", "RJ45"], "network_cable"),
    # 电力电缆
    (["电力电缆", "ZA-RVV", "RVV", "铜线耳", "接地"], "power_cable"),
    # 机柜/架类
    (["机柜", "机架", "ODF", "配线架", "综合架", "走线架"], "cabinet"),
    # 理线/标识
    (["理线器", "扎带", "标签"], "cable_mgmt"),
    # PDU/电源分配
    (["PDU", "配电单元", "空开", "电源分配"], "pdu"),
    # 桥架/线槽/管材
    (["桥架", "线槽", "PVC管", "金属线槽", "塑料线槽"], "cable_tray"),
    # RoCE线缆
    (["ROCE", "MPO"], "roce_cable"),
    # 串口/带外管理
    (["串口", "带外管理", "管理汇聚", "管理核心"], "mgmt_device"),
]

# ─── 1.2 设备→工序链映射 (从表三甲/表四学到的) ────────────────

# 每类设备的安装工序链: 设备类型 → [(quota_keyword, source_name_suffix, unit, ratio)]
# quota_keyword 用于模糊搜索定额库中的实际条目名称
# 注意: 定额名称中可能含空格（印刷换行导致），搜索时自动忽略空格
EQUIPMENT_PROCESS_CHAINS: dict[str, list[dict]] = {
    "server": [
        {"qkw": "安装服务器", "suffix": "服务器安装", "unit": "台", "ratio": 1.0},
        {"qkw": "配合调测服务器", "suffix": "服务器调测", "unit": "台", "ratio": 1.0},
        {"qkw": "放、绑软光纤 设备机架", "suffix": "设备机架间放绑软光纤", "unit": "条", "ratio": 16.0},
        {"qkw": "线路段光端对测", "suffix": "线路段光端对测", "unit": "方向/系统", "ratio": 2.0},
        {"qkw": "线路段光端对测", "suffix": "线路段光端对测", "unit": "方向/系统", "ratio": 2.0},
    ],
    "switch": [
        {"qkw": "安装低端局 域网交换机", "suffix": "低端交换机安装", "unit": "台", "ratio": 1.0},
        {"qkw": "安装高、中端局域网交换机 安装机箱", "suffix": "高端交换机机箱安装", "unit": "台", "ratio": 1.0},
        {"qkw": "安装高、中端局域网交换机 安装接口板", "suffix": "交换机接口板安装", "unit": "块", "ratio": 4.0},
        {"qkw": "调测局域网交换机 低端", "suffix": "低端交换机调测", "unit": "台", "ratio": 1.0},
        {"qkw": "调测局域网交换机 高、中端", "suffix": "高端交换机调测", "unit": "台", "ratio": 1.0},
        {"qkw": "扩装交换机 板卡", "suffix": "交换机板卡扩容", "unit": "块", "ratio": 2.0},
        {"qkw": "线路段光端对测", "suffix": "光端对测", "unit": "方向/系统", "ratio": 2.0},
    ],
    "router": [
        {"qkw": "安装高端路由器 安装路由器 机箱", "suffix": "高端路由器机箱安装", "unit": "台", "ratio": 1.0},
        {"qkw": "安装高端路由器 安装路由器 接口", "suffix": "高端路由器接口板安装", "unit": "块", "ratio": 4.0},
        {"qkw": "配合调测 路由器", "suffix": "路由器调测", "unit": "套", "ratio": 1.0},
        {"qkw": "线路段光端对测", "suffix": "光端对测", "unit": "方向/系统", "ratio": 4.0},
    ],
    "security": [
        {"qkw": "安装网络安全设备", "suffix": "安全设备安装", "unit": "台", "ratio": 1.0},
        {"qkw": "配合调测网络 安全设备", "suffix": "安全设备调测", "unit": "台", "ratio": 1.0},
    ],
    "storage": [
        {"qkw": "安装调试磁盘阵列", "suffix": "磁盘阵列安装调试", "unit": "台", "ratio": 1.0},
        {"qkw": "放、绑软光纤 设备机架", "suffix": "设备机架间放绑软光纤", "unit": "条", "ratio": 8.0},
    ],
    "cabinet": [
        {"qkw": "室内无源综合架", "suffix": "无源机柜安装", "unit": "个", "ratio": 1.0},
        {"qkw": "安装电源分配架 架顶式", "suffix": "电源分配架安装", "unit": "架", "ratio": 1.0},
    ],
    "optical_module": [
        {"qkw": "扩装板卡、光 模块", "suffix": "光模块安装", "unit": "块", "ratio": 1.0},
    ],
    "mgmt_device": [
        {"qkw": "安装低端局 域网交换机", "suffix": "管理交换机安装", "unit": "台", "ratio": 1.0},
        {"qkw": "调测局域网交换机 低端", "suffix": "管理交换机调测", "unit": "台", "ratio": 1.0},
    ],
    "pdu": [
        {"qkw": "安装电源分配架", "suffix": "PDU/配电单元安装", "unit": "架", "ratio": 1.0},
        {"qkw": "室内布放电力电缆 16mm2", "suffix": "电力电缆布放(16mm2以下)", "unit": "十米条", "ratio": 1.0},
    ],
    "power_cable": [
        {"qkw": "室内布放电力电缆", "suffix": "电力电缆布放", "unit": "十米条", "ratio": 1.0},
        {"qkw": "安装室内接地排", "suffix": "接地排安装", "unit": "个", "ratio": 1.0},
    ],
    "fiber_cable": [
        {"qkw": "放、绑软光纤 设备机架之间", "suffix": "软光纤放绑(机架间)", "unit": "条", "ratio": 1.0},
    ],
    "roce_cable": [
        {"qkw": "放、绑软光纤 设备机架之间", "suffix": "ROCE线缆布放", "unit": "条", "ratio": 1.0},
    ],
    "network_cable": [
        {"qkw": "数据电缆 10 芯以下", "suffix": "数据电缆布放(10芯以下)", "unit": "百米条", "ratio": 1.0},
    ],
}

# ─── 1.3 材料→定额映射 (从信息填写表学到的) ────────────────────

# 耗材/材料的关键词映射: (材料关键词列表, 定额关键词, source_name后缀, 单位)
# 定额关键词用于模糊搜索 DB 中的定额条目
MATERIAL_MAPPINGS = [
    # 光纤类 → TXL4 (敷设管道光缆)
    (["多模光纤", "单模光纤", "OM3", "OM4"], "敷设管道光缆", "管道光缆布放", "米"),
    # 墙壁光缆
    (["墙壁光缆"], "架设吊线式墙壁光缆", "墙壁光缆布放", "米"),
    # 跳纤/跳线类 → TSY1 (放绑软光纤)
    (["跳纤", "跳线", "FC", "SC", "LC", "MPO"], "放、绑软光纤 设备机架之间", "跳纤布放", "条"),
    # ROCE线缆
    (["ROCE"], "放、绑软光纤 设备机架之间", "ROCE线缆布放", "条"),
    # 网线类 → TSY1 (数据电缆)
    (["网线", "六类", "RJ45"], "数据电缆 10 芯以下", "数据电缆布放", "百米条"),
    # 理线器
    (["理线器"], "安装调测集 线器", "理线器安装调测", "台"),
    # 电力电缆 → TSD5
    (["电力电缆", "ZA-RVV", "RVV"], "室内布放电力电缆", "电力电缆布放", "十米条"),
    # 接地/铜线耳
    (["接地", "铜线耳", "铜耳"], "安装室内接地排", "接地排安装", "个"),
    # 光缆终端盒
    (["终端盒"], "安装光缆终端盒", "光缆终端盒安装", "个"),
    # 光分路器
    (["分路器", "分光器"], "机架（箱）内安装光分路器", "光分路器安装", "个"),
    # 走线架 → TSY1
    (["走线架"], "安装电缆走线架", "电缆走线架安装", "米"),
    # 尾纤槽
    (["尾纤槽", "光纤走线"], "安装软光纤走线槽", "软光纤走线槽安装", "米"),
    # 桥架/线槽 → TXL5
    (["桥架"], "安装吊装式桥架", "桥架安装", "米"),
    (["线槽"], "敷设金属线槽", "金属线槽敷设", "米"),
    # ODF
    (["ODF", "分配架"], "安装光分配架 整架", "ODF整架安装", "架"),
    # 标签
    (["标签"], "放、绑软光纤", "标签标识", "个"),
    # 扎带
    (["扎带"], "放、绑软光纤", "扎带捆扎", "包"),
    # 水晶头
    (["水晶头"], "数据电缆", "水晶头制作", "个"),
]


# ═══════════════════════════════════════════════════════════════
# 第二部份：定额库查询引擎
# ═══════════════════════════════════════════════════════════════


class QuotaDB:
    """查询定额数据库，按关键词搜索定额编号"""

    def __init__(self, db_path: str):
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row

    @staticmethod
    def _norm(name: str) -> str:
        """去除定额名称中的所有空格（数据库中存在印刷换行空格）"""
        return name.replace(" ", "").replace("　", "")

    def search(self, keyword: str, limit: int = 10) -> list[dict]:
        """按关键词搜索定额条目（忽略名称中的空格）"""
        norm_kw = self._norm(keyword)
        cursor = self.conn.execute(
            """SELECT id, quota_no, name, unit FROM quota_entries ORDER BY quota_no"""
        )
        results = []
        for r in cursor.fetchall():
            if norm_kw in self._norm(r["name"]) or norm_kw in r["quota_no"]:
                results.append(dict(r))
                if len(results) >= limit:
                    break
        return results

    def exact_search(self, keyword: str) -> list[dict]:
        """精确搜索（不截断，忽略空格）"""
        norm_kw = self._norm(keyword)
        cursor = self.conn.execute(
            """SELECT id, quota_no, name, unit FROM quota_entries ORDER BY quota_no"""
        )
        results = []
        for r in cursor.fetchall():
            if norm_kw in self._norm(r["name"]) or norm_kw in r["quota_no"]:
                results.append(dict(r))
        return results

    def get_by_id(self, quota_id: int) -> dict | None:
        cursor = self.conn.execute(
            "SELECT id, quota_no, name, unit FROM quota_entries WHERE id = ?",
            (quota_id,),
        )
        row = cursor.fetchone()
        return dict(row) if row else None

    def get_by_no(self, quota_no: str) -> dict | None:
        cursor = self.conn.execute(
            "SELECT id, quota_no, name, unit FROM quota_entries WHERE quota_no = ?",
            (quota_no,),
        )
        row = cursor.fetchone()
        return dict(row) if row else None

    def close(self):
        self.conn.close()


# ═══════════════════════════════════════════════════════════════
# 第三部份：装架图解析器
# ═══════════════════════════════════════════════════════════════


class RackFileParser:
    """解析装架图 Excel 文件"""

    def __init__(self, filepath: str):
        self.filepath = filepath
        self.xls = pd.ExcelFile(filepath)

    def get_equipment_list(self) -> list[dict]:
        """从 设备清单 sheet 提取设备"""
        if "设备清单" not in self.xls.sheet_names:
            print("  [警告] 未找到 '设备清单' sheet")
            return []

        df = pd.read_excel(self.filepath, sheet_name="设备清单", header=None)
        equipments = []
        current_category = ""

        for i, row in df.iterrows():
            vals = [str(v).strip() for v in row if str(v) != "nan"]
            row_text = " ".join(vals)

            # 跳过空行和表头
            if not row_text.strip() or "序号" in row_text[:10]:
                continue

            # 分类行: "1.服务器" "2.网络设备" 等
            cat_match = re.match(r"(\d+)\.(.+)", row_text)
            if cat_match:
                current_category = cat_match.group(2).strip()
                continue

            # 数据行
            col0 = str(row.iloc[0]) if pd.notna(row.iloc[0]) else ""
            col1 = str(row.iloc[1]) if len(row) > 1 and pd.notna(row.iloc[1]) else ""
            col2 = str(row.iloc[2]) if len(row) > 2 and pd.notna(row.iloc[2]) else ""
            col3 = str(row.iloc[3]) if len(row) > 3 and pd.notna(row.iloc[3]) else ""

            # 检查是否序号行（数字开头）
            if re.match(r"^\d+$", col0):
                equipments.append({
                    "name": col1,
                    "spec": row_text,
                    "category": current_category,
                    "unit": col2,
                    "quantity": self._parse_qty(col3),
                })

        print(f"  [解析] 设备清单: {len(equipments)} 项")
        for eq in equipments:
            print(f"    - {eq['category']}: {eq['name']} x {eq['quantity']} {eq['unit']}")
        return equipments

    def get_materials(self) -> list[dict]:
        """从 耗材表 sheet 提取材料"""
        if "耗材表" not in self.xls.sheet_names:
            print("  [警告] 未找到 '耗材表' sheet")
            return []

        df = pd.read_excel(self.filepath, sheet_name="耗材表", header=None)
        materials = []

        for i, row in df.iterrows():
            col0 = str(row.iloc[0]) if pd.notna(row.iloc[0]) else ""
            col1 = str(row.iloc[1]) if len(row) > 1 and pd.notna(row.iloc[1]) else ""
            col2 = str(row.iloc[2]) if len(row) > 2 and pd.notna(row.iloc[2]) else ""
            col3 = str(row.iloc[3]) if len(row) > 3 and pd.notna(row.iloc[3]) else ""

            # 跳过空行和表头
            if not col1.strip() or "类型" in col1:
                continue

            # 找数量字段（尝试多个可能列）
            qty = 0
            for ci in range(4, min(len(row), 10)):
                v = row.iloc[ci]
                if pd.notna(v):
                    try:
                        qty = float(v)
                        if qty > 0:
                            break
                    except (ValueError, TypeError):
                        pass

            materials.append({
                "type": col1.strip(),
                "spec": col2.strip(),
                "unit": col3.strip(),
                "quantity": qty,
            })

        print(f"  [解析] 耗材表: {len(materials)} 项")
        # 按类型汇总打印
        type_counts = {}
        for m in materials:
            t = m["type"]
            type_counts[t] = type_counts.get(t, 0) + m["quantity"]
        for t, q in sorted(type_counts.items(), key=lambda x: -x[1]):
            print(f"    - {t}: {q:.0f}")
        return materials

    @staticmethod
    def _parse_qty(val: Any) -> float:
        try:
            return float(val)
        except (ValueError, TypeError):
            return 0


# ═══════════════════════════════════════════════════════════════
# 第四部份：映射规则生成器
# ═══════════════════════════════════════════════════════════════


class MappingGenerator:
    """根据设备和材料生成映射规则"""

    def __init__(self, db: QuotaDB | None = None):
        self.db = db
        self.rules: list[dict] = []
        self.unmatched: list[str] = []

    def classify_equipment(self, name: str) -> str | None:
        """判断设备类型"""
        for keywords, eq_type in EQUIPMENT_CLASSIFIERS:
            if any(kw.lower() in name.lower() for kw in keywords):
                return eq_type
        return None

    def process_equipment(self, equipments: list[dict]):
        """为设备列表生成映射规则"""
        for eq in equipments:
            eq_type = self.classify_equipment(eq["name"])
            if not eq_type:
                self.unmatched.append(f"设备无法分类: {eq['name']}")
                continue

            chain = EQUIPMENT_PROCESS_CHAINS.get(eq_type, [])
            if not chain:
                self.unmatched.append(f"设备无工序链: {eq['name']} (type={eq_type})")
                continue

            for step in chain:
                source_name = f"{{{eq_type}_{step['suffix']}}}"
                quota = self._find_quota(step["qkw"])
                if quota:
                    self.rules.append({
                        "source_name": source_name,
                        "source_category": eq_type,
                        "quota_no": quota["quota_no"],
                        "quota_name": quota["name"],
                        "unit": step["unit"],
                        "unit_ratio": step["ratio"],
                        "confidence": 0.9,
                        "notes": f"自动生成: {eq['name']} → {step['suffix']}",
                    })
                else:
                    self.unmatched.append(
                        f"定额未找到: {step['qkw']} (来自 {eq['name']})"
                    )

    def process_materials(self, materials: list[dict]):
        """为材料列表生成映射规则"""
        for mat in materials:
            matched = False
            for keywords, q_keyword, suffix, unit in MATERIAL_MAPPINGS:
                if any(kw.lower() in mat["type"].lower() for kw in keywords):
                    quota = self._find_quota(q_keyword)
                    if quota:
                        source_name = mat["spec"] if mat["spec"] else mat["type"]
                        self.rules.append({
                            "source_name": f"{{{source_name}}}",
                            "source_category": mat["type"],
                            "quota_no": quota["quota_no"],
                            "quota_name": quota["name"],
                            "unit": unit,
                            "unit_ratio": 1.0,
                            "confidence": 0.8,
                            "notes": f"自动生成: {mat['type']} {mat['spec']}",
                        })
                        matched = True
                        break
            if not matched:
                self.unmatched.append(f"材料未匹配: {mat['type']} {mat.get('spec', '')}")

    def _find_quota(self, keyword: str) -> dict | None:
        """在定额库中搜索最佳匹配

        策略:
        1. 搜索匹配结果
        2. 按关键词在名称中出现的先后顺序排序（越早出现越相关）
        3. 选择匹配位置最靠前的
        """
        if not self.db:
            return {"quota_no": keyword, "name": keyword}
        results = self.db.search(keyword, limit=10)
        if results:
            norm_kw = self.db._norm(keyword)
            # 按关键词在标准化名称中的位置排序（出现越早越匹配）
            def sort_key(r):
                norm_name = self.db._norm(r["name"])
                pos = norm_name.find(norm_kw)
                return (pos if pos >= 0 else 999, len(r["name"]))
            results.sort(key=sort_key)
            return results[0]
        return None

    def print_summary(self):
        """打印生成摘要"""
        print(f"\n{'='*60}")
        print(f"映射规则生成完成")
        print(f"{'='*60}")
        print(f"  生成规则: {len(self.rules)} 条")
        print(f"  未匹配项: {len(self.unmatched)} 条")
        if self.unmatched:
            print(f"\n未匹配详情:")
            for u in self.unmatched:
                print(f"  ⚠ {u}")

    def export_csv(self, output_path: str):
        """导出规则为 CSV（兼容项目现有的导入功能）"""
        fields = [
            "source_name",
            "source_category",
            "quota_no",
            "quota_name",
            "unit",
            "unit_ratio",
            "confidence",
            "notes",
        ]
        with open(output_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            for rule in self.rules:
                writer.writerow({k: rule.get(k, "") for k in fields})
        print(f"\n  CSV 已导出: {output_path} ({len(self.rules)} 条)")

    def export_to_db(self, db_path: str, user_id: int = 1):
        """直接写入数据库 mapping_rules 表"""
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()

        # 先查每个 quota_no 对应的 id
        inserted = 0
        skipped = 0
        for rule in self.rules:
            quota = self.db.get_by_no(rule["quota_no"]) if self.db else None
            if not quota and self.db:
                # 再模糊找
                results = self.db.search(rule["quota_no"], limit=1)
                quota = results[0] if results else None
            if not quota:
                skipped += 1
                continue

            # 检查是否已存在
            cursor.execute(
                """SELECT id FROM mapping_rules
                   WHERE source_name = ? AND quota_id = ?""",
                (rule["source_name"], quota["id"]),
            )
            if cursor.fetchone():
                skipped += 1
                continue

            cursor.execute(
                """INSERT INTO mapping_rules
                   (source_name, source_category, quota_id, unit_ratio,
                    confidence, notes, created_by, is_auto, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)""",
                (
                    rule["source_name"],
                    rule["source_category"],
                    quota["id"],
                    rule["unit_ratio"],
                    rule["confidence"],
                    rule["notes"],
                    user_id,
                    datetime.datetime.utcnow().isoformat(),
                ),
            )
            inserted += 1

        conn.commit()
        conn.close()
        print(f"\n  写入数据库: {inserted} 条 (跳过 {skipped} 条重复/未匹配)")


# ═══════════════════════════════════════════════════════════════
# 主入口
# ═══════════════════════════════════════════════════════════════


def main():
    parser = argparse.ArgumentParser(description="装架图 → 映射规则自动生成")
    parser.add_argument("--rack", required=True, help="装架图 Excel 文件路径")
    parser.add_argument("--output", default="映射规则.csv", help="输出 CSV 文件路径")
    parser.add_argument("--db", help="定额数据库路径 (用于精确匹配定额编号)")
    parser.add_argument("--import-db", action="store_true", help="直接写入数据库")
    args = parser.parse_args()

    # 1. 连接定额库
    db = None
    if args.db:
        db_path = args.db
    else:
        # 尝试项目默认路径
        default_db = Path(__file__).parent.parent.parent.parent / "data" / "quota.db"
        if default_db.exists():
            db_path = str(default_db)
        else:
            db_path = None

    if db_path:
        print(f"[定额库] {db_path}")
        db = QuotaDB(db_path)
    else:
        print("[定额库] 未指定，使用关键词模式匹配")

    # 2. 解析装架图
    rack_path = args.rack
    print(f"\n[装架图] {rack_path}")
    parser_r = RackFileParser(rack_path)

    equipments = parser_r.get_equipment_list()
    materials = parser_r.get_materials()

    # 3. 生成映射规则
    print(f"\n{'='*60}")
    print("生成映射规则...")
    print(f"{'='*60}")

    generator = MappingGenerator(db)

    print("\n>> 处理设备清单...")
    generator.process_equipment(equipments)

    print("\n>> 处理耗材表...")
    generator.process_materials(materials)

    # 4. 输出
    generator.print_summary()
    generator.export_csv(args.output)

    if args.import_db and db:
        generator.export_to_db(db_path)

    if db:
        db.close()

    return 0 if not generator.unmatched else 1


if __name__ == "__main__":
    sys.exit(main())
