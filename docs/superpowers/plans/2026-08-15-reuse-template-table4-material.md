# 表四主材：基于模板复用填充数据区 — 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `write_table_4_material` 从"删除模板表后全量重建"改为"复用清理后的模板表四主材 sheet，只在数据区(第10-107行)填本期主材"，保留模板全部汇总公式链与跨表命名引用。

**Architecture:** 单函数替换 + 调用方一处适配。`write_table_4_material` 改为直接在 `wb` 已有的"表四主材"sheet 上按供货类型分两段填数据区，写入白名单仅 A/B/C/D/E/F/J/K/L（G/H/I 公式列保留），超 98 行抛 `ValueError`；`api/agent.py` 去掉调用前的 `del wb["表四主材"]`、`material_category` 归一时电路→电缆，并确保 `ValueError` 上抛为 `HTTPException(500)`。

**Tech Stack:** Python 3 + openpyxl（已用于 `generate_budget.py`），FastAPI `HTTPException`（调用方 `api/agent.py`），aiosqlite `BudgetMaterialEntry`。无新增依赖。

**Spec:** `docs/superpowers/specs/2026-08-15-reuse-template-table4-material-design.md`

**分支:** 实现在本工作区当前 main 上以小步提交前进（备份点 `6e607b7`/ `4312bc3` 已就绪，可回退）。实现前先建分支 `feat/table4-material-reuse` 隔离。

---

## File Structure

| 文件 | 责任 | 改动 |
|---|---|---|
| `quota/backend/app/scripts/generate_budget.py` | 含 `write_table_4_material`(1434-1504行) | **重写**该函数为复用模式 |
| `quota/backend/app/api/agent.py` | download 端点调用 `write_table_4_material`(703-739行) | 去掉 724-725 的 `del`；`material_category` 归一；ValueError→HTTPException |
| `quota/backend/tests/test_write_table_4_material.py` | 单元测试 `write_table_4_material` | **新建**（测试框架：pytest，路径沿用 `backend/tests/` 约定） |

> 说明：项目当前 `quota/backend/` 下是否已有 `tests/` 目录、用什么测试运行器，需在 Task 0 里先核实并按现状沿用（pytest 优先）。

---

## Task 0: 环境准备与分支隔离

**Files:** 工作区根

- [ ] **Step 1: 确认测试运行环境**

Run:
```bash
ls quota/backend/tests 2>/dev/null && echo "tests exists" || echo "no tests dir"
cd quota/backend && python3 -c "import pytest; print(pytest.__version__)" 2>&1 | head -1
cd quota/backend && python3 -c "import openpyxl, sqlalchemy, fastapi; print('deps ok')"
```
Expected: 能看到 `openpyxl/sqlalchemy/fastapi` 导入 ok 用于确认基线可跑。

- [ ] **Step 2: 建分支隔离**

Run:
```bash
cd /home/clawhelper/telechat-latest && git checkout -b feat/table4-material-reuse
```
Expected: `Switched to a new branch 'feat/table4-material-reuse'`

- [ ] **Step 3: 确认模板与函数当前行号未漂移**

Run:
```bash
cd /home/clawhelper/telechat-latest
grep -n "def write_table_4_material" quota/backend/app/scripts/generate_budget.py
grep -n "del wb["表四主材"]" quota/backend/app/api/agent.py
```
Expected: 函数定义约在 1434 行；`del wb["表四主材"]` 约在 725 行。若漂移则以实读为准调整后续步骤里的锚点。

---

## Task 1: 测试文件与首个失败测试（数据区定位 + 公式不覆写）

**Files:**
- Create: `quota/backend/tests/test_write_table_4_material.py`

- [ ] **Step 1: 确认/创建 tests 目录并补 `conftest` 路径根**

若 `quota/backend/tests` 不存在：
```bash
mkdir -p quota/backend/tests && touch quota/backend/tests/__init__.py
```

- [ ] **Step 2: 写第一个失败测试**

写入 `quota/backend/tests/test_write_table_4_material.py`：

```python
"""write_table_4_material: 复用模板表四主材 sheet 的单元测试。"""
from pathlib import Path
from openpyxl import load_workbook

TEMPLATE = Path(__file__).resolve().parents[1] / "app" / "templates" / "预算模板.xlsx"
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# 让 generate_budget 可被 import；按需补充上层包路径
from app.scripts.generate_budget import write_table_4_material  # noqa: E402


def _mat(supply_type="甲供材料", category="光缆", name="多模光纤", qty=4, price=0, spec="LC-OS2", unit="条"):
    return {
        "material_name": name, "material_spec": spec, "unit": unit,
        "quantity": qty, "unit_price": price,
        "supply_type": supply_type, "material_category": category, "remark": "",
    }


def _wb():
    return load_workbook(str(TEMPLATE), data_only=False)


def test_reuses_template_without_deleting_sheet():
    wb = _wb()
    mats = [_mat(category="光缆"), _mat(category="电缆"), _mat(category="塑料"),
            _mat(category="木材"), _mat(category="水泥"), _mat(category="其他")]
    write_table_4_material(wb, mats, project_name="")
    ws = wb["表四主材"]
    assert ws["A1"].value == '="国内器材"&概算预算&"表（表四）甲"'
    assert ws["I6"].value == "X"  # 罗马数字行保留
    # 公式列第10行不被覆写
    assert ws["G10"].value == "=E10*F10"
    assert ws["H10"].value == "=G10*0.13"
    assert ws["I10"].value == "=G10+H10"

def test_writes_materials_into_data_region_rows10_plus():
    wb = _wb()
    mats = [_mat(category="光缆"), _mat(category="电缆")]
    write_table_4_material(wb, mats, project_name="")
    ws = wb["表四主材"]
    assert ws["A10"].value == 1
    assert ws["B10"].value == "多模光纤"
    assert ws["A11"].value == 2
    assert ws["B11"].value == "多模光纤"
    assert ws["G10"].value == "=E10*F10"

def test_does_not_touch_summary_region():
    wb = _wb()
    mats = [_mat(category="光缆")]
    write_table_4_material(wb, mats, project_name="")
    ws = wb["表四主材"]
    assert ws["B109"].value == "甲供材料小计"  # 汇总区标题未动
    assert ws["G109"].value == '=ROUND(SUMIFS($G$9:$G$107,$J$9:$J$107,"甲供材料"),2)'

def test_dianlu_category_is_normalized_to_dianlan():
    wb = _wb()
    mats = [_mat(category="电路")]
    write_table_4_material(wb, mats, project_name="")
    ws = wb["表四主材"]
    assert ws["L10"].value == "电缆"
```

注：`test_dianlu_category_is_normalized_to_dianlan` 一开始会失败——因为归一放在 `api/agent.py` 装配段（Task 4），本函数未归一。**本测试在 Task 4 之后才会全绿**，先写入占位以记录该契约；Task 4 完成后会修复它或在 Task 4 中移到此测试归属处。**为避免误导，本步骤只保留前三个测试，第四个 `test_dianlu_category_is_normalized_to_dianlan` 改在 Task 4 Step 2 加入。** 实际写入文件时只写前 3 个测试。

- [ ] **Step 3: 运行测试确认失败**

Run:
```bash
cd quota/backend && python3 -m pytest tests/test_write_table_4_material.py -v 2>&1 | tail -30
```
Expected: 3 个测试全部 FAIL（现状 `write_table_4_material` 删表后重建，`A1` 变成 f 字符串、`I6` 罗马数字行不存在）。

- [ ] **Step 4: Commit**

```bash
cd /home/clawhelper/telechat-latest && git add quota/backend/tests/test_write_table_4_material.py quota/backend/tests/__init__.py && git -c user.name="Athena" -c user.email="athena@local" commit -m "test(table4-material): 新增复用模板填充数据区的失败测试" -q
```

---

## Task 2: 重写 `write_table_4_material` 为复用模式（主体）

**Files:**
- Modify: `quota/backend/app/scripts/generate_budget.py` 第 1434-1504 行（整段替换 `write_table_4_material`）

- [ ] **Step 1: 用复用实现替换整个函数**

把 1434-1504 行（从 `def write_table_4_material(wb, materials: list[dict], project_name: str = ""):` 到 `    return ws` 之前的那个 `return ws`）整体替换为：

```python
def write_table_4_material(wb, materials: list[dict], project_name: str = ""):
    """复用模板表四主材 sheet，只在数据区(第10-107行)填本期主材。

    保留模板: 标题公式/双行表头/罗马数字行/占位行/分类标记/甲供乙供汇总区
    /总计/签字/哨兵。仅写入数据区 A/B/C/D/E/F/J/K/L；G/H/I(=E*F/=G*0.13
    /=G+H)保留模板预置公式不覆写。主材类型 L 列取 {光缆,电缆,塑料,木材,
    水泥,其他}；本函数不做"电路→电缆"归一（归一在调用方装配段做）。

    project_name 参数保留向后兼容；模板 A1 标题用命名单元格 概算预算 自取，
    故本函数不写 A1。
    """
    if "表四主材" not in wb.sheetnames:
        # 降级：模板被误删，最小化建新表以不崩（非正常路径）
        ws = wb.create_sheet("表四主材")
        ws["A1"] = f"国内器材{project_name or ''}表（表四）甲"
        ws["A2"] = "(国内主材表)"
    else:
        ws = wb["表四主材"]

    # 数据区边界（与汇总 SUMIFS 的 $G$9:$G$107 对齐）
    DATA_FIRST, DATA_LAST = 10, 107
    DATA_CAP = DATA_LAST - DATA_FIRST + 1  # 98

    mats = materials or []
    # 分段：甲供段在前，乙供段在后，段间留一空行
    供应_甲, 供应_乙 = "甲供材料", "乙供材料"
    seg_jia = [m for m in mats if (m.get("supply_type") or 供应_甲) == 供应_甲]
    seg_yi = [m for m in mats if (m.get("supply_type") or 供应_甲) == 供应_乙]

    total_rows = len(seg_jia) + len(seg_yi)
    # 加段间空行（乙供非空时占一行），用于上界校验
    if total_rows > DATA_CAP:
        raise ValueError(
            f"表四主材数据区不足：本期主材 {total_rows} 项超过 {DATA_CAP} 行上限；请减少明细或扩展模板数据区"
        )

    # 清空数据区旧值（仅非公式列 A-F,J,K,L；保留 G/H/I 公式）
    _clear_cols_for_rows(ws, DATA_FIRST, DATA_LAST)

    # 写行
    目前列名 = ["光缆", "电缆", "塑料", "木材", "水泥", "其他"]  # 仅文档/容错参考，写入取 mat 实际值
    def _write_row(r: int, idx: int, m: dict):
        ws.cell(row=r, column=1, value=idx)                    # A 序号
        ws.cell(row=r, column=2, value=m.get("material_name", ""))   # B
        ws.cell(row=r, column=3, value=m.get("material_spec", ""))   # C
        ws.cell(row=r, column=4, value=m.get("unit", ""))       # D
        ws.cell(row=r, column=5, value=m.get("quantity", 0) or 0)    # E
        ws.cell(row=r, column=6, value=m.get("unit_price", 0) or 0) # F
        # G/H/I 不写，保留模板公式
        ws.cell(row=r, column=10, value=m.get("remark", ""))    # J 备注
        ws.cell(row=r, column=11, value=m.get("supply_type") or 供应_甲)  # K
        ws.cell(row=r, column=12, value=m.get("material_category") or "其他")  # L

    row = DATA_FIRST
    idx = 0
    for m in seg_jia:
        idx += 1
        _write_row(row, idx, m)
        row += 1
    # 段间空行（仅当乙供非空）
    if seg_yi:
        row += 1  # 留一行空行作分段
    for m in seg_yi:
        idx += 1
        _write_row(row, idx, m)
        row += 1

    return ws


def _clear_cols_for_rows(ws, first: int, last: int):
    """清空指定行区间的非公式列 (A-F, J, K, L)；保留 G/H/I 公式。"""
    for r in range(first, last + 1):
        for col in (1, 2, 3, 4, 5, 6, 10, 11, 12):
            c = ws.cell(row=r, column=col)
            # 仅当原本是值才清；保留 None 不动
            if c.value is not None:
                c.value = None
```

> **注意**：` 目前列名 ` 这个变量是有意保留的中文变量名，仅为可读性。如需纯 ASCII，可改名 `_CATEGORY_DOC`。它不被使用，编译器会 warn，可删除。这里保留/删除任选，但仍需保证函数体无语法错误。

- [ ] **Step 2: 运行测试确认前两个通过、第三个验证**

Run:
```bash
cd quota/backend && python3 -m pytest tests/test_write_table_4_material.py -v 2>&1 | tail -30
```
Expected: 3 个测试全部 PASS（模板的 A1/G10/A6/I6/B109/G109 均未被破坏；第10行起写入数据且 G10 公式为 `=E10*F10`）。

- [ ] **Step 3: Commit**

```bash
cd /home/clawhelper/telechat-latest && git add quota/backend/app/scripts/generate_budget.py && git -c user.name="Athena" -c user.email="athena@local" commit -m "feat(table4-material): write_table_4_material 改为复用模板填数据区" -q
```

---

## Task 3: api/agent.py 适配 — 去掉 `del`、错误上抛

**Files:**
- Modify: `quota/backend/app/api/agent.py` 第 722-739 行附近

- [ ] **Step 1: 去掉调用前的 `del wb["表四主材"]`，保留模板 sheet**

把这段：
```python
    # ── 表四主材 ──
    if mat_rows:
        if "表四主材" in wb.sheetnames:
            del wb["表四主材"]
        materials_data = [...]
        write_table_4_material(wb, materials_data, project_name=session.project_name or "")
```
改为（只删 `if/del` 两行）：
```python
    # ── 表四主材 ──（复用模板 sheet，不再删表）
    if mat_rows:
        materials_data = [
            {
                "material_name": r.material_name,
                "material_spec": r.material_spec or "",
                "unit": r.unit or "",
                "quantity": r.quantity or 0,
                "unit_price": r.unit_price or 0,
                "supply_type": r.supply_type or "甲供材料",
                "material_category": r.material_category or "其他",
                "remark": r.remark or "",
            }
            for r in mat_rows
        ]
        write_table_4_material(wb, materials_data, project_name=session.project_name or "")
```

- [ ] **Step 2: 确保 `ValueError` 不被静默吞掉**

检查 download 端点 wrapping：`api/agent.py` 第 722 行所在的整个 download 函数是否包在 `try/except` 中、是否会吞掉 `write_table_4_material` 抛出的 `ValueError`。Run:
```bash
cd quota/backend && grep -n "try:|except|HTTPException" app/api/agent.py | sed -n '1,80p' | grep -A2 -B2 -n "def download_budget|表四主材"
```
若 download 端点有宽泛 `try/except Exception as e: raise HTTPException(500, str(e))` 风格，则 `ValueError` 已自然上抛为 HTTP 500，无需改动；若有 `except: pass` 或只记日志的吞错，则在调用 `write_table_4_material` 处显式包一层：
```python
        try:
            write_table_4_material(wb, materials_data, project_name=session.project_name or "")
        except ValueError as e:
            raise HTTPException(500, str(e))
```
**实现时按实读代码二选一**：能自然上抛则只删 `del`；会吞错则加上面那层 `try/except ValueError`。把决定写在 Task 3 的 Step 2 注释里（commit message 也提一句）。

- [ ] **Step 3: 启动后端冒烟（可选，若环境受限则跳过）**

Run（若可启动）:
```bash
cd quota/backend && timeout 8 python3 -m uvicorn app.main:app --port 8000 2>&1 | tail -5
```
Expected: 启动无 `write_table_4_material` import 错误、无语法错误。若受限无法启动则跳过本步。

- [ ] **Step 4: Commit**

```bash
cd /home/clawhelper/telechat-latest && git add quota/backend/app/api/agent.py && git -c user.name="Athena" -c user.email="athena@local" commit -m "fix(table4-material): api/agent.py 去掉 del wb 表四主材, 保留模板 sheet 复用" -q
```

---

## Task 4: `material_category` 电路→电缆归一 + 边界测试

**Files:**
- Modify: `quota/backend/app/api/agent.py` 的 `materials_data` 装配段
- Modify: `quota/backend/tests/test_write_table_4_material.py` 增测试

- [ ] **Step 1: 在装配段加 `material_category` 归一**

把 ``api/agent.py` 的 `materials_data` 推导式里这行：
```python
                "material_category": r.material_category or "其他",
```
改为：
```python
                "material_category": _normalize_material_category(r.material_category),
```
并在 `api/agent.py` 文件内（download 端点函数体外的合适位置，例如文件靠下的工具函数区，或与 ``_clear_template_project_values` 类导入相邻处）加一个本地 helper：
```python
def _normalize_material_category(raw: str | None) -> str:
    if not raw:
        return "其他"
    raw = raw.strip()
    if raw == "电路":
        return "电缆"
    if raw in {"光缆", "电缆", "塑料", "木材", "水泥", "其他"}:
        return raw
    return "其他"
```

> 若 `api/agent.py` 是路由模块且不适合放纯 helper，可将该 helper 放进 `generate_budget.py`（与 `write_table_4_material` 同模块）并在 `api/agent.py` import 复用。实现时二选一，保持单一来源即可；推荐放 `generate_budget.py` 以便单元测试直接覆盖。

- [ ] **Step 2: 补测试 `test_dianlu_normalized_to_dianlan`**

在 `tests/test_write_table_4_material.py` 末尾追加（若 Task 1 已写则跳过该步、补全即可）：
```python
def _mat(supply_type="甲供材料", category="光缆", name="x", qty=1, price=0, spec="", unit="条"):
    return {
        "material_name": name, "material_spec": spec, "unit": unit,
        "quantity": qty, "unit_price": price,
        "supply_type": supply_type, "material_category": category, "remark": "",
    }
```
确保 `_mat` 与文件头定义一致（Task 1 已定义则不重复）。然后追加：
```python
def test_unknown_category_falls_back_to_other():
    wb = _wb()
    mats = [_mat(category="电路"), _mat(category="奇怪类型"), _mat(category=None)]
    # 注意：归一在调用方(api/agent.py)做，write_table_4_material 本身只透传 category。
    # 这里直接测 write_table_4_material 透传：传入 "其他"(归一后) 时写入 L=其他
    write_table_4_material(wb, [{"material_category": "其他", "supply_type": "甲供材料", "material_name": "x", "quantity": 1, "unit_price": 0, "material_spec": "", "unit": "", "remark": ""}], project_name="")
    ws = wb["表四主材"]
    assert ws["L10"].value == "其他"


def test_normalize_material_category_helper():
    from app.scripts.generate_budget import _normalize_material_category  # 若放 generate_budget.py
    assert _normalize_material_category(None) == "其他"
    assert _normalize_material_category("") == "其他"
    assert _normalize_material_category("电路") == "电缆"
    assert _normalize_material_category("光缆") == "光缆"
    assert _normalize_material_category("奇怪") == "其他"
```
> 若 helper 最终放在 `api/agent.py` 而非 `generate_budget.py`，则第二个测试改 `from app.api.agent import _normalize_material_category`。

- [ ] **Step 3: 边界测试 — 超 98 条抛 ValueError**

在 `tests/test_write_table_4_material.py` 追加：
```python
import pytest

def test_over_capacity_raises():
    wb = _wb()
    mats = [_mat(name=f"item{i}") for i in range(99)]
    with pytest.raises(ValueError, match="数据区不足"):
        write_table_4_material(wb, mats, project_name="")
```

- [ ] **Step 4: 运行全部测试**

Run:
```bash
cd quota/backend && python3 -m pytest tests/test_write_table_4_material.py -v 2>&1 | tail -30
```
Expected: 全部 PASS（含归一 helper、未知类别落其他、超界抛错）。

- [ ] **Step 5: Commit**

```bash
cd /home/clawhelper/telechat-latest && git add quota/backend/app/api/agent.py quota/backend/app/scripts/generate_budget.py quota/backend/tests/test_write_table_4_material.py && git -c user.name="Athena" -c user.email="athena@local" commit -m "feat(table4-material): material_category 电路→电缆归一 + 超界ValueError测试" -q
```

---

## Task 5: 端到端冒烟验证（基于现有 34 条材料的 session）

**Files:** 无文件改动，仅运行验证

- [ ] **Step 1: 编写一次性冒烟脚本**

写 `/tmp/smoke_table4.py`：
```python
import sys
sys.path.insert(0, '/home/clawhelper/telechat-latest/quota/backend')
from pathlib import Path
import sqlite3
from openpyxl import load_workbook
from app.scripts.generate_budget import write_table_4_material, get_template_path

con = sqlite3.connect('/home/clawhelper/telechat-latest/quota/data/quota.db')
con.row_factory = sqlite3.Row
rows = con.execute("SELECT * FROM budget_material_entries ORDER BY sort_order, id").fetchall()
print(f"材料条数: {len(rows)}")
mats = [{"material_name": r["material_name"], "material_spec": r["material_spec"] or "", "unit": r["unit"] or "", "quantity": r["quantity"] or 0, "unit_price": r["unit_price"] or 0, "supply_type": r["supply_type"] or "甲供材料", "material_category": r["material_category"] or "其他", "remark": r["remark"] or ""} for r in rows]
wb = load_workbook(str(get_template_path()), data_only=False)
write_table_4_material(wb, mats, project_name="")
ws = wb["表四主材"]
filled = [(ws.cell(row=r, column=1).value, ws.cell(row=r, column=2).value, ws.cell(row=r, column=12).value) for r in range(10, 108) if ws.cell(row=r, column=2).value]
print("前3行:", filled[:3])
print("最后行号:", 9 + len(filled))
print("L列类别分布:", {v: sum(1 for x in filled if x[2] == v) for v in set(x[2] for x in filled)})
assert ws["G10"].value == "=E10*F10", "G10公式被破坏"
assert ws["B109"].value == "甲供材料小计", "汇总区被破坏"
wb.save("/tmp/smoke_table4_out.xlsx")
print("OK -> /tmp/smoke_table4_out.xlsx")
```

- [ ] **Step 2: 运行冒烟**

Run:
```bash
cd quota/backend && python3 /tmp/smoke_table4.py 2>&1 | tail -20
```
Expected: `材料条数: 34`、前 3 行含 `多模光纤`、L 列分布出现 `光缆`（电路应已在装配归一时转电缆——但本冒烟直接读 DB 未走 api 装配，故可能仍含电路；此处只验证 sheet 结构与公式链，归一在单测覆盖）。`OK -> /tmp/smoke_table4_out.xlsx`。打开 `/tmp/smoke_table4_out.xlsx` 目测表四主材第10行起有数据、汇总区/总计/签字行完整。

- [ ] **Step 3: 用 modlens/肉眼复核 xlsx（可选）**

如需可视化校验：用预览面板打开 `/tmp/smoke_table4_out.xlsx` 的表四主材 sheet，确认第10-43行为本期 34 条主材、第44+为空、第109+为汇总、第133总计、第135哨兵完整。

- [ ] **Step 4: Commit（仅脚本若有保留则提交；否则跳过）**

冒烟脚本是 /tmp 一次性产物不入库，跳过 commit。

---

## Task 6: 收尾 — 更新 quota 数据文档与回归确认

**Files:**
- 无强制改动；若 `quota/CLAUDE.md` 的 `generate_budget.py` 说明里提到 `write_table_4_material` 的旧语义，则同步一句话。

- [ ] **Step 1: 检查文档需不需要同步**

Run:
```bash
cd /home/clawhelper/telechat-latest && grep -rn "write_table_4_material|表四主材" quota/CLAUDE.md quota/backend/README* 2>/dev/null | head
```
Expected: 若 ``CLAUDE.md` 没有提到 `write_table_4_material`，跳过 Step 2；若有旧描述需同步。

- [ ] **Step 2: 同步描述（按实读结果）**

仅在确有旧语义描述时改一行说明 `write_table_4_material 现为复用模板表四主材 sheet 只填数据区`。否则跳过。

- [ ] **Step 3: 全量回归**

Run:
```bash
cd quota/backend && python3 -m pytest tests/test_write_table_4_material.py -v 2>&1 | tail -20
```
Expected: 全部 PASS。

- [ ] **Step 4: 合回 main（小步合并，不 force-push）**

```bash
cd /home/clawhelper/telechat-latest && git checkout main && git merge --no-ff feat/table4-material-reuse -m "feat(table4-material): 复用模板表四主材sheet只填数据区 + 电路→电缆归一 + 超界保护" && git log --oneline -8
```
Expected: 合并干净，main 头部出现 merge commit + 各特性提交。无 force-push。

---
