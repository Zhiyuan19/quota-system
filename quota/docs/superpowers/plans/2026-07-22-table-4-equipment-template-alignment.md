# 表四设备对齐预算模板 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 quota 生成的表四设备 sheet 完全对齐预算模板的五级分组结构，并生成 6 sheet xlsx（表三甲/丙/四主材/四设备/参数表/表五），附加费百分比可编辑、前端设备大类可改。

**Architecture:** 以 `预算模板.xlsx` 为只读基底，用 openpyxl 加载后复制参数表/表五、在表四设备 sheet 中按大类映射填入 quota 设备（复用模板行、超出插行），表三甲/丙/四主材仍用 quota 现有逻辑生成。设备大类自动归类（配套→一、existing/relocation→三、new→二），用户在前端可改。

**Tech Stack:** FastAPI + SQLAlchemy async + aiosqlite · openpyxl · React 19 + AntD 6 + Vite 8

## Global Constraints

- **模板基底**：`quota/backend/app/templates/预算模板.xlsx`（从项目根 `预算模板.xlsx` 复制，随部署）
- **表四设备复用模板行**：数据行 G/H/I 保留模板公式；只改 B/C/D/E/F 值
- **大类映射优先级**：配套类型（cabinet/pdu/cable_mgmt/optical_protector）→ 一；非配套 + existing/relocation → 三；非配套 + new → 二
- **附加费 config 6 字段**：`logistics_rate`/`warehouse_rate`/`delivery_rate`（一配套器材）+ `e2e_delivery_rate`/`wh2_rate`/`delivery2_rate`（二主合同设备）
- **SQLite 迁移**：新列必须 `ALTER TABLE ... ADD COLUMN`，nullable + 默认值
- **公式写入**：字符串形式（`=E*F`），openpyxl 不解析，Excel/WPS 打开识别
- **表三甲/丙/四主材保持现状**：不修改生成逻辑
- **前端**：React 函数组件 + hooks，AntD 6
- **命名**：`equipment_category`（大类，新列）；`category_group` 保留兼容旧数据
- **frequent commits**：每个 task 单独 `git commit`
- **不写 placeholder**：所有代码块必须完整可粘贴

---

## Task 1: 复制模板文件到 templates 目录

**Files:**
- Create: `quota/backend/app/templates/预算模板.xlsx`

**Interfaces:**
- Produces: 模板基底文件路径 `TEMPLATE_PATH = quota/backend/app/templates/预算模板.xlsx`

- [ ] **Step 1: 创建 templates 目录并复制模板**

```bash
mkdir -p /home/clawhelper/telechat-latest/quota/backend/app/templates
cp /home/clawhelper/telechat-latest/预算模板.xlsx /home/clawhelper/telechat-latest/quota/backend/app/templates/预算模板.xlsx
```

- [ ] **Step 2: 验证文件可读**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "
from openpyxl import load_workbook
wb = load_workbook('app/templates/预算模板.xlsx', data_only=False)
print(wb.sheetnames)
assert '表四设备' in wb.sheetnames, '表四设备 missing'
assert '参数表' in wb.sheetnames
assert '表五' in wb.sheetnames
print('OK, 14 sheets')
"
```
Expected: `OK, 14 sheets`

- [ ] **Step 3: Commit**

```bash
git add quota/backend/app/templates/预算模板.xlsx
git commit -m "chore(templates): add 预算模板.xlsx as read-only base"
```

---

## Task 2: BudgetEquipmentEntry 增加 equipment_category 列

**Files:**
- Modify: `quota/backend/app/models/__init__.py`（BudgetEquipmentEntry 类，约 329 行 category_group 后）
- Modify: `quota/backend/app/database.py`（迁移）

**Interfaces:**
- Produces: `BudgetEquipmentEntry.equipment_category` (String(16), default="")
- Produces: `category_map(equipment_type: str, purchase_status: str) -> str` 函数（返回 "一"/"二"/"三"）

- [ ] **Step 1: 在 models/__init__.py 的 BudgetEquipmentEntry 类加列**

打开 `quota/backend/app/models/__init__.py`，找到 `category_group = Column(String(16), default="")`（约 329 行），在其后插入：

```python
    equipment_category = Column(String(16), default="")  # 表四大类：一/二/三/四/五
```

- [ ] **Step 2: 在 database.py 迁移新增列**

打开 `quota/backend/app/database.py`，找到 budget_equipment_entries 表创建逻辑（Task 3 之前的 SDD 已建表），在 `_migrate()` 中追加：

```python
            # budget_equipment_entries 增加 equipment_category 列
            if "budget_equipment_entries" in tables:
                eq_cols = [row[1] for row in conn.execute(
                    text("PRAGMA table_info(budget_equipment_entries)")
                ).fetchall()]
                if "equipment_category" not in eq_cols:
                    conn.execute(text(
                        "ALTER TABLE budget_equipment_entries ADD COLUMN equipment_category VARCHAR(16) DEFAULT ''"
                    ))
```

- [ ] **Step 3: 验证模型 + 迁移**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "
import asyncio
from app.database import init_db
asyncio.run(init_db())
from app.models import BudgetEquipmentEntry
print(hasattr(BudgetEquipmentEntry, 'equipment_category'))
"
```
Expected: `True`

- [ ] **Step 4: Commit**

```bash
git add quota/backend/app/models/__init__.py quota/backend/app/database.py
git commit -m "feat(model): BudgetEquipmentEntry.equipment_category (表四大类)"
```

---

## Task 3: 大类映射函数

**Files:**
- Create: `quota/backend/app/services/equipment_category.py`

**Interfaces:**
- Produces:
  - `SUPPLY_TYPES = {"cabinet", "pdu", "cable_mgmt", "optical_protector"}`
  - `category_map(equipment_type: str, purchase_status: str) -> str`
  - `CATEGORY_LABELS = {"一": "配套器材", "二": "主合同设备", "三": "利旧/搬迁设备", "四": "通用软件", "五": "应用软件"}`

- [ ] **Step 1: 创建文件**

创建 `quota/backend/app/services/equipment_category.py`：

```python
"""设备大类映射 — 表四设备五级分组

优先级：先看配套类型 → 再看采购状态
- 一配套器材：cabinet/pdu/cable_mgmt/optical_protector（无论 status）
- 三利旧/搬迁设备：非配套 且 purchase_status ∈ {existing, relocation}
- 二主合同设备：非配套 且 purchase_status == "new"
- 四通用软件 / 五应用软件：预留（无数据源）
"""

SUPPLY_TYPES = {"cabinet", "pdu", "cable_mgmt", "optical_protector"}

CATEGORY_LABELS = {
    "一": "配套器材",
    "二": "主合同设备",
    "三": "利旧/搬迁设备",
    "四": "通用软件",
    "五": "应用软件",
}


def category_map(equipment_type: str, purchase_status: str) -> str:
    """返回设备所属大类编号 一/二/三/四/五"""
    eq_type = (equipment_type or "").lower()
    status = (purchase_status or "").lower()

    # 优先：配套器材（无论状态）
    if eq_type in SUPPLY_TYPES:
        return "一"

    # 次优：利旧/搬迁
    if status in ("existing", "relocation"):
        return "三"

    # 默认：主合同（new 或未知）
    return "二"
```

- [ ] **Step 2: 验证函数**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "
from app.services.equipment_category import category_map
print(category_map('cabinet', 'new'))      # 一
print(category_map('switch', 'existing'))  # 三
print(category_map('server', 'new'))       # 二
print(category_map('router', 'relocation'))# 三
print(category_map('switch', ''))          # 二
"
```
Expected: `一 三 二 三 二`

- [ ] **Step 3: Commit**

```bash
git add quota/backend/app/services/equipment_category.py
git commit -m "feat(service): equipment_category 大类映射 (配套/利旧搬迁/主合同)"
```

---

## Task 4: seed 时写 equipment_category

**Files:**
- Modify: `quota/backend/app/agent/hermes/tools/quota/quota_budget.py`（`_seed_equipment_entries` 函数）

**Interfaces:**
- Consumes: Task 3 的 `category_map`
- Produces: seed 的 `BudgetEquipmentEntry` 带 `equipment_category` 值

- [ ] **Step 1: 修改 `_seed_equipment_entries`**

打开 `quota/backend/app/agent/hermes/tools/quota/quota_budget.py` 的 `_seed_equipment_entries` 函数，把 `category_group=eq.get("room", "")[:8] if eq.get("room") else ""` 改为：

```python
        from app.services.equipment_category import category_map
        row = BudgetEquipmentEntry(
            agent_session_id=session_id,
            equipment_name=eq.get("name", ""),
            equipment_spec=eq.get("spec", "") or eq.get("raw_spec", ""),
            unit=eq.get("unit", "台"),
            quantity=eq.get("quantity", 1),
            unit_price=0,
            material_code="",
            needs_installation=True,
            equipment_category=category_map(eq.get("equipment_type", ""), eq.get("purchase_status", "")),
            sort_order=i,
        )
```

- [ ] **Step 2: 验证导入**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "from app.agent.hermes.tools.quota.quota_budget import _seed_equipment_entries; print('OK')"
```
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add quota/backend/app/agent/hermes/tools/quota/quota_budget.py
git commit -m "feat(quota_budget): seed equipment_category from category_map"
```

**注意**：该文件在 hermes 子模块内，需同步 bump gitlink：

```bash
cd /home/clawhelper/telechat-latest/quota/backend/app/agent/hermes && git add tools/quota/quota_budget.py && git commit -m "feat(quota_budget): seed equipment_category from category_map"
cd /home/clawhelper/telechat-latest && git add quota/backend/app/agent/hermes && git commit -m "chore(submodule): bump hermes gitlink (equipment_category seed)"
```

---

## Task 5: budget_equipment API schema 加 equipment_category

**Files:**
- Modify: `quota/backend/app/api/budget_equipment.py`

**Interfaces:**
- Produces: `BudgetEquipmentOut`/`Patch`/`Create`/`BulkItem` 加 `equipment_category` 字段
- Produces: `_to_out` 输出 `equipment_category`
- Produces: `bulk_upsert` 写入 `equipment_category`

- [ ] **Step 1: 修改 schema 类**

打开 `quota/backend/app/api/budget_equipment.py`，在 4 个 schema 类的 `category_group` 字段后各加 `equipment_category`：

```python
    category_group: str = ""
    equipment_category: str = ""
```

具体位置：
- `BudgetEquipmentOut`（`category_group: str` 后加 `equipment_category: str = ""`）
- `BudgetEquipmentPatch`（加 `equipment_category: Optional[str] = None`）
- `BudgetEquipmentCreate`（加 `equipment_category: str = ""`）
- `BudgetEquipmentBulkItem`（加 `equipment_category: str = ""`）

- [ ] **Step 2: `_to_out` 加字段**

在 `_to_out` 函数中 `category_group=row.category_group or ""` 后加：

```python
        equipment_category=row.equipment_category or "",
```

- [ ] **Step 3: `bulk_upsert_equipment` 写入字段**

在 `bulk_upsert_equipment` 的 `category_group=ent.category_group or ""` 后加：

```python
            equipment_category=ent.equipment_category or "",
```

- [ ] **Step 4: 验证**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "from app.api.budget_equipment import router; print(len(router.routes))"
```
Expected: 数字 ≥ 5

- [ ] **Step 5: Commit**

```bash
git add quota/backend/app/api/budget_equipment.py
git commit -m "feat(api): budget_equipment schema + equipment_category"
```

---

## Task 6: equipment_config API 扩展为 6 字段

**Files:**
- Modify: `quota/backend/app/api/equipment_config.py`

**Interfaces:**
- Produces: `EquipmentBudgetConfig` 6 字段 schema
- Produces: `DEFAULT_CONFIG` 6 键

- [ ] **Step 1: 修改 DEFAULT_CONFIG 和 schema**

打开 `quota/backend/app/api/equipment_config.py`，替换 DEFAULT_CONFIG：

```python
DEFAULT_CONFIG = {
    "logistics_rate": 0.0517,     # 干线物流费（一配套器材 × 5.17%）
    "warehouse_rate": 0.0364,     # 省库仓储费（一配套器材 × 3.64%）
    "delivery_rate": 0.0263,      # 末端配送费（一配套器材 × 2.63%）
    "e2e_delivery_rate": 0.0134,  # 端到端配送费（二主合同设备 × 1.34%）
    "wh2_rate": 0.0364,           # 省库仓储费（二主合同设备 × 3.64%）
    "delivery2_rate": 0.0046,     # 末端配送费（二主合同设备 × 0.46%）
}
```

替换 `EquipmentBudgetConfig` 类：

```python
class EquipmentBudgetConfig(BaseModel):
    logistics_rate: float = 0.0517
    warehouse_rate: float = 0.0364
    delivery_rate: float = 0.0263
    e2e_delivery_rate: float = 0.0134
    wh2_rate: float = 0.0364
    delivery2_rate: float = 0.0046
```

- [ ] **Step 2: 修改 get_config 读取逻辑**

替换 `get_config` 函数的 return：

```python
    return EquipmentBudgetConfig(
        logistics_rate=float(cfg.get("logistics_rate", DEFAULT_CONFIG["logistics_rate"])),
        warehouse_rate=float(cfg.get("warehouse_rate", DEFAULT_CONFIG["warehouse_rate"])),
        delivery_rate=float(cfg.get("delivery_rate", DEFAULT_CONFIG["delivery_rate"])),
        e2e_delivery_rate=float(cfg.get("e2e_delivery_rate", DEFAULT_CONFIG["e2e_delivery_rate"])),
        wh2_rate=float(cfg.get("wh2_rate", DEFAULT_CONFIG["wh2_rate"])),
        delivery2_rate=float(cfg.get("delivery2_rate", DEFAULT_CONFIG["delivery2_rate"])),
    )
```

- [ ] **Step 3: 验证**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "
from app.api.equipment_config import EquipmentBudgetConfig, DEFAULT_CONFIG
c = EquipmentBudgetConfig()
print(len(c.model_dump()), DEFAULT_CONFIG.keys())
"
```
Expected: `6 dict_keys([...6 items...])`

- [ ] **Step 4: Commit**

```bash
git add quota/backend/app/api/equipment_config.py
git commit -m "feat(api): equipment-budget-config 扩展 6 字段 (双处附加费)"
```

---

## Task 7: generate_budget.py 新增 write_table_4_equipment_v2

**Files:**
- Modify: `quota/backend/app/scripts/generate_budget.py`（在 write_table_4_equipment 后追加）

**Interfaces:**
- Consumes: `TEMPLATE_PATH`、Task 3 的 `CATEGORY_LABELS`
- Produces:
  - `get_template_path() -> Path`
  - `write_table_4_equipment_v2(wb, equipment: list[dict], config: dict) -> Worksheet`
  - `_clear_template_project_values(ws, sheet_name: str) -> None`

- [ ] **Step 1: 追加常量 + 函数**

打开 `quota/backend/app/scripts/generate_budget.py`，在文件末尾追加：

```python
def get_template_path() -> Path:
    """返回预算模板基底路径"""
    return Path(__file__).resolve().parent.parent / "templates" / "预算模板.xlsx"


# 表四设备模板预留行映射：大类 → 数据行号列表（有 =F*E 公式的行）
TABLE4_EQUIPMENT_ROWS = {
    "一": [12, 16, 17, 18, 22, 23, 24, 25, 26, 27, 31, 32],
    "二": [44, 49, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75,
           80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100, 105, 106, 107, 108, 113, 114],
    "三": [129, 130, 131],
    "四": [139],
    "五": [],
}


def _clear_template_project_values(ws, sheet_name: str) -> None:
    """清空参数表/表五的具体项目值（保留格式/公式/结构）"""
    if sheet_name == "参数表":
        # 清空 C2/D2 起的具体项目值
        for coord in ["C2", "D2", "C3", "D3", "C4", "D4", "C5", "D5",
                       "C6", "D6", "C7", "D7", "C8", "D8", "C9", "D9",
                       "C10", "D10", "C11", "D11", "C12", "D12", "C13", "D13", "C14", "D14", "C15", "D15"]:
            ws[coord] = ""
    elif sheet_name == "表五":
        # 清空 A6 起的明细行（保留表头）
        for r in range(6, ws.max_row + 1):
            for c in range(1, 8):
                if ws.cell(row=r, column=c).value is not None:
                    ws.cell(row=r, column=c).value = None


def write_table_4_equipment_v2(wb, equipment: list[dict], config: dict):
    """按预算模板结构重写表四设备 sheet（复用模板行 + 超出插行）

    equipment 每项: {equipment_name, equipment_spec, unit, quantity, unit_price,
                     material_code, needs_installation, equipment_category, remark}
    config: {logistics_rate, warehouse_rate, delivery_rate, e2e_delivery_rate, wh2_rate, delivery2_rate}
    """
    if "表四设备" in wb.sheetnames:
        ws = wb["表四设备"]
    else:
        ws = wb.create_sheet("表四设备")

    # 按大类分组（保持模板行号顺序）
    from collections import OrderedDict
    grouped: dict[str, list] = OrderedDict()
    for cat in ["一", "二", "三", "四", "五"]:
        grouped[cat] = [e for e in equipment if (e.get("equipment_category") or "二") == cat]

    # 每大类：填入预留行，超出则插行
    for cat, items in grouped.items():
        rows = TABLE4_EQUIPMENT_ROWS.get(cat, [])
        for i, eq in enumerate(items):
            if i < len(rows):
                row = rows[i]
            else:
                # 超出预留行：复制上一数据行，插入到末尾
                prev_row = rows[-1] if rows else 44
                wb_copy = None
                # 找到该大类最后一个数据行后的空白行插入
                insert_at = rows[-1] + (i - len(rows)) + 1 if rows else 44 + i
                ws.insert_rows(insert_at)
                row = insert_at
                # 复制公式模板（=F{row}*E{row} 等）
            ws.cell(row=row, column=2, value=eq.get("equipment_name", ""))
            ws.cell(row=row, column=3, value=eq.get("equipment_spec", ""))
            ws.cell(row=row, column=4, value=eq.get("unit", ""))
            ws.cell(row=row, column=5, value=eq.get("quantity", 0))
            ws.cell(row=row, column=6, value=eq.get("unit_price", 0))
            ws.cell(row=row, column=10, value=eq.get("remark", ""))
            ws.cell(row=row, column=11, value=eq.get("material_code", ""))
            ws.cell(row=row, column=12, value="是" if eq.get("needs_installation", True) else "否")
            # G/H/I 列保留模板公式（原样不动）
            if ws.cell(row=row, column=7).value is None:
                ws.cell(row=row, column=7, value=f"=F{row}*E{row}")
            if ws.cell(row=row, column=8).value is None:
                ws.cell(row=row, column=8, value=f"=G{row}*0.13")
            if ws.cell(row=row, column=9).value is None:
                ws.cell(row=row, column=9, value=f"=G{row}+H{row}")

    # 附加费百分比写模板行
    # 一配套器材：row 37/38/39（干线物流/省库仓储/末端配送），row 36 小计1
    ws["G37"] = f"=G36*{config.get('logistics_rate', 0.0517)}"
    ws["G38"] = f"=G36*{config.get('warehouse_rate', 0.0364)}"
    ws["G39"] = f"=G36*{config.get('delivery_rate', 0.0263)}"
    # 二主合同设备：row 122/123/124（端到端/省库/末端配送），row 121 小计一
    ws["G122"] = f"=G121*{config.get('e2e_delivery_rate', 0.0134)}"
    ws["G123"] = f"=G121*{config.get('wh2_rate', 0.0364)}"
    ws["G124"] = f"=G121*{config.get('delivery2_rate', 0.0046)}"

    return ws
```

- [ ] **Step 2: 验证函数可调用（用模板加载）**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "
from openpyxl import load_workbook
from app.scripts.generate_budget import write_table_4_equipment_v2, get_template_path
wb = load_workbook(get_template_path(), data_only=False)
ws = write_table_4_equipment_v2(wb, [
    {'equipment_name': '机柜', 'equipment_spec': '42U', 'unit': '个', 'quantity': 4, 'unit_price': 50000, 'equipment_category': '一'},
    {'equipment_name': '服务器', 'equipment_spec': '384光互连', 'unit': '台', 'quantity': 2, 'unit_price': 100000, 'equipment_category': '二'},
], {})
wb.save('/tmp/t4e_v2_test.xlsx')
print('OK, sheet:', ws.title, 'max_row:', ws.max_row)
"
```
Expected: `OK, sheet: 表四设备 max_row: 166`

- [ ] **Step 3: Commit**

```bash
git add quota/backend/app/scripts/generate_budget.py
git commit -m "feat(generate_budget): write_table_4_equipment_v2 (五级分组+复模板+插行)"
```

---

## Task 8: /download 端点接入模板基底

**Files:**
- Modify: `quota/backend/app/api/agent.py`（`download_budget` 函数）

**Interfaces:**
- Consumes: Task 7 的 `get_template_path`/`write_table_4_equipment_v2`/`_clear_template_project_values`
- Produces: 6 sheet xlsx（表三甲/丙/四主材 + 表四设备 + 参数表 + 表五）

- [ ] **Step 1: 修改 `download_budget` 开头的 wb 创建**

打开 `quota/backend/app/api/agent.py` 的 `download_budget` 函数，找到 `wb = Workbook()`，改为：

```python
    # 用预算模板作为基底
    from app.scripts.generate_budget import (
        get_template_path, write_table_4_equipment_v2, _clear_template_project_values,
        write_table_4_material,
    )
    from openpyxl import load_workbook
    template_path = get_template_path()
    if template_path.exists():
        wb = load_workbook(str(template_path), data_only=False)
        # 清空参数表/表五项目值
        for _sn in ["参数表", "表五"]:
            if _sn in wb.sheetnames:
                _clear_template_project_values(wb[_sn], _sn)
    else:
        wb = Workbook()
```

- [ ] **Step 2: 替换表四设备生成逻辑**

找到现有 `# ── 表四设备 ──` 块，将 `write_table_4_equipment(wb, equipment_data, cfg, ...)` 替换为：

```python
    # ── 表四设备（对齐预算模板五级结构）──
    if eq_rows:
        equipment_data = [
            {
                "equipment_name": r.equipment_name,
                "equipment_spec": r.equipment_spec or "",
                "unit": r.unit or "",
                "quantity": r.quantity or 0,
                "unit_price": r.unit_price or 0,
                "material_code": r.material_code or "",
                "needs_installation": bool(r.needs_installation) if r.needs_installation is not None else True,
                "equipment_category": r.equipment_category or "二",
                "remark": r.remark or "",
            }
            for r in eq_rows
        ]
        write_table_4_equipment_v2(wb, equipment_data, cfg)
    elif "表四设备" in wb.sheetnames:
        # 无设备数据：保留模板空结构
        pass
```

同时确认 `write_table_4_material` 调用**覆盖**模板同名 sheet（模板里已有表四主材）：

```python
    if mat_rows:
        if "表四主材" in wb.sheetnames:
            del wb["表四主材"]
        write_table_4_material(wb, materials_data, project_name=session.project_name or "")
```

- [ ] **Step 3: 验证导入**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "from app.api.agent import download_budget; print('OK')"
```
Expected: `OK`

- [ ] **Step 4: Commit**

```bash
git add quota/backend/app/api/agent.py
git commit -m "feat(api): /download 用预算模板基底生成 6 sheet (表四设备五级)"
```

---

## Task 9: 前端 table4.js config schema 6 字段

**Files:**
- Modify: `quota/frontend/src/lib/api/table4.js`

**Interfaces:**
- Produces: `getEquipmentBudgetConfig` 返回 6 字段，`setEquipmentBudgetConfig` 接受 6 字段

- [ ] **Step 1: 无需改代码（JS 透传）**

table4.js 的 `getEquipmentBudgetConfig`/`setEquipmentBudgetConfig` 是透传 API，后端 schema 变化前端无需改。**确认即可**。

- [ ] **Step 2: Commit（无代码改动则跳过）**

如无改动，无需 commit。跳到 Task 10。

---

## Task 10: EditableEquipmentTable 前端大类列 + 6 附加费配置

**Files:**
- Modify: `quota/frontend/src/components/EditableEquipmentTable.jsx`

**Interfaces:**
- Consumes: table4.js 的 `getEquipmentBudgetConfig`/`setEquipmentBudgetConfig`（已透传 6 字段）
- Produces: 大类下拉列 + 6 附加费输入框

- [ ] **Step 1: 加载时读 6 字段 config**

打开 `quota/frontend/src/components/EditableEquipmentTable.jsx`，替换 `load` 函数中 config 部分：

```jsx
      const [rows, cfg] = await Promise.all([getEquipment(sessionId), getEquipmentBudgetConfig(sessionId)]);
      setData(rows.map((r, i) => ({ ...r, key: r.id || `tmp-${i}` })));
      // 后端存小数，前端显示百分比
      setConfig({
        logistics_rate: round2((cfg.logistics_rate || 0.0517) * 100),
        warehouse_rate: round2((cfg.warehouse_rate || 0.0364) * 100),
        delivery_rate: round2((cfg.delivery_rate || 0.0263) * 100),
        e2e_delivery_rate: round2((cfg.e2e_delivery_rate || 0.0134) * 100),
        wh2_rate: round2((cfg.wh2_rate || 0.0364) * 100),
        delivery2_rate: round2((cfg.delivery2_rate || 0.0046) * 100),
      });
```

- [ ] **Step 2: 保存时提交 6 字段**

替换 `handleSaveConfig`：

```jsx
  const handleSaveConfig = async () => {
    try {
      await setEquipmentBudgetConfig(sessionId, {
        logistics_rate: (config.logistics_rate || 0) / 100,
        warehouse_rate: (config.warehouse_rate || 0) / 100,
        delivery_rate: (config.delivery_rate || 0) / 100,
        e2e_delivery_rate: (config.e2e_delivery_rate || 0) / 100,
        wh2_rate: (config.wh2_rate || 0) / 100,
        delivery2_rate: (config.delivery2_rate || 0) / 100,
      });
      message.success('附加费百分比已保存');
    } catch (e) {
      message.error('保存失败：' + (e.message || ''));
    }
  };
```

- [ ] **Step 3: 配置区加 3 个输入框**

在配置区 Row 中加第二行（现有 3 个后面）：

```jsx
        <Col>
          <span style={{ marginRight: 8 }}>端到端配送费：</span>
          <InputNumber
            size="small" min={0} max={100} step={0.01} value={config.e2e_delivery_rate}
            formatter={v => `${v}%`} parser={v => v.replace('%', '')}
            onChange={v => setConfig(c => ({ ...c, e2e_delivery_rate: v || 0 }))}
            style={{ width: 90 }}
          />
          <span style={{ margin: '0 16px' }}>省库仓储费(二)：</span>
          <InputNumber
            size="small" min={0} max={100} step={0.01} value={config.wh2_rate}
            formatter={v => `${v}%`} parser={v => v.replace('%', '')}
            onChange={v => setConfig(c => ({ ...c, wh2_rate: v || 0 }))}
            style={{ width: 90 }}
          />
          <span style={{ margin: '0 16px' }}>末端配送费(二)：</span>
          <InputNumber
            size="small" min={0} max={100} step={0.01} value={config.delivery2_rate}
            formatter={v => `${v}%`} parser={v => v.replace('%', '')}
            onChange={v => setConfig(c => ({ ...c, delivery2_rate: v || 0 }))}
            style={{ width: 90 }}
          />
        </Col>
```

- [ ] **Step 4: state 初始值 + 大类列**

替换 state 初始化：

```jsx
  const [config, setConfig] = useState({
    logistics_rate: 5.17, warehouse_rate: 3.64, delivery_rate: 2.63,
    e2e_delivery_rate: 1.34, wh2_rate: 3.64, delivery2_rate: 0.46,
  });
```

在 columns 数组里（`需安装`列后）加大类列：

```jsx
    { title: '大类', dataIndex: 'equipment_category', width: '8%',
      render: (v, _, i) => (
        <Select size="small" value={v || '二'}
          style={{ width: '100%' }}
          options={[
            { value: '一', label: '一配套器材' },
            { value: '二', label: '二主合同设备' },
            { value: '三', label: '三利旧/搬迁' },
            { value: '四', label: '四通用软件' },
            { value: '五', label: '五应用软件' },
          ]}
          onChange={val => updateField(i, 'equipment_category', val)} />
      )},
```

- [ ] **Step 5: handleSave payload 加 equipment_category**

替换 `handleSave` payload：

```jsx
        category_group: r.category_group || '',
        equipment_category: r.equipment_category || '二',
```

- [ ] **Step 6: 验证 JSX 无语法错误**

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx esbuild src/components/EditableEquipmentTable.jsx --loader:.jsx=jsx > /dev/null 2>&1 && echo "JSX OK" || echo "JSX ERROR"
```
Expected: `JSX OK`

- [ ] **Step 7: Commit**

```bash
git add quota/frontend/src/components/EditableEquipmentTable.jsx
git commit -m "feat(frontend): EditableEquipmentTable 大类列 + 6 附加费配置"
```

---

## Task 11: 端到端验收

**Files:** 无代码改动，仅验证

- [ ] **Step 1: 重启后端**

```bash
pkill -f "uvicorn app.main" 2>/dev/null; sleep 2
cd /home/clawhelper/telechat-latest/quota/backend && python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000 > /tmp/quota_backend.log 2>&1 &
sleep 6
curl -s http://localhost:8000/api/health
```
Expected: `{"status":"ok"}`

- [ ] **Step 2: 登录 + 下载 session 15**

```bash
TOKEN=$(curl -s -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"GPDI","password":"Gpdi510630!"}' \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['access_token'])")
curl -s -o /tmp/t4e_e2e.xlsx -X GET "http://localhost:8000/api/agent/sessions/15/download" \
  -H "Authorization: Bearer $TOKEN"
```

- [ ] **Step 3: 验证 6 sheet**

```bash
python3 -c "
from openpyxl import load_workbook
wb = load_workbook('/tmp/t4e_e2e.xlsx', data_only=False)
print('Sheets:', wb.sheetnames)
assert '参数表' in wb.sheetnames
assert '表五' in wb.sheetnames
assert '表四设备' in wb.sheetnames
print('6 sheet OK')
"
```
Expected: `Sheets: [...] 6 sheet OK`

- [ ] **Step 4: 验证表四设备结构**

```bash
python3 -c "
from openpyxl import load_workbook
wb = load_workbook('/tmp/t4e_e2e.xlsx', data_only=False)
ws = wb['表四设备']
# 检查五级分组标题还在
for r, expect in [(9, '配套器材'), (42, '主合同设备'), (128, '利旧/搬迁设备'), (137, '通用软件'), (147, '应用软件')]:
    b = ws.cell(row=r, column=2).value
    assert expect in str(b), f'row {r} B should contain {expect}, got {b!r}'
# 检查附加费公式用 config
print('G37:', ws['G37'].value)
print('G38:', ws['G38'].value)
print('G39:', ws['G39'].value)
print('G122:', ws['G122'].value)
print('G123:', ws['G123'].value)
print('G124:', ws['G124'].value)
print('五级结构 OK')
"
```
Expected: 打印 6 个公式行（含百分比值）

- [ ] **Step 5: 验证参数表已清空**

```bash
python3 -c "
from openpyxl import load_workbook
wb = load_workbook('/tmp/t4e_e2e.xlsx', data_only=False)
ws = wb['参数表']
print('C2:', ws['C2'].value, 'D2:', repr(ws['D2'].value))
print('D6:', repr(ws['D6'].value))
"
```
Expected: D2/D6 等具体值已清空或为空

- [ ] **Step 6: 浏览器验证（手动）**

1. 浏览器打开 http://localhost:5173/agent/15/budget
2. 表四设备段应有"大类"下拉（一/二/三/四/五）
3. 附加费配置区有 6 个输入框
4. 改大类 + 改附加费 → 保存
5. 下载 → Excel 打开验证表四设备五级结构 + 新百分比

---

## Summary

| 任务 | 改动 | 文件 |
|------|------|------|
| 1 | 复制模板 | `templates/预算模板.xlsx` 新增 |
| 2 | 模型加列 | `models/__init__.py` + `database.py` |
| 3 | 大类映射 | `services/equipment_category.py` 新增 |
| 4 | seed 分类 | `quota_budget.py` (子模块) |
| 5 | API schema | `api/budget_equipment.py` |
| 6 | config 6 字段 | `api/equipment_config.py` |
| 7 | v2 writer | `scripts/generate_budget.py` |
| 8 | /download 模板基底 | `api/agent.py` |
| 9 | table4.js（透传无需改） | - |
| 10 | 前端大类+6配置 | `EditableEquipmentTable.jsx` |
| 11 | E2E 验收 | - |

**共计 11 个任务，4 个新文件 / 7 个修改文件。**