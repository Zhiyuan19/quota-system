# 预览页行编辑「本地先行 + 保存时提交」· 计划 1（后端）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让后端接受「按行提交」的新保存契约（每张表的最终行序 + 每行改动过的字段 + 新行解析键），在**一个事务**里写库并返回重建后的快照；同时让旧的行操作即时写库端点退场。

**Architecture:** 三层落地 —— ①四个 bulk-upsert 端点抽出**不提交**的 `replace_*` 内部函数（保住"唯一写入路径"同时拿到事务边界）；②`services/preview_commit.py` 纯逻辑层负责校验、删除差集、段/块排序、设备大类推断（不碰 DB/HTTP）；③`api/preview.py` 薄端点在单事务里"读 DB 原值 → 套补丁 → 解析新行 → 逐表 replace → 一次 commit → 重建快照"。

**Tech Stack:** Python 3.11 / FastAPI / SQLAlchemy(async) / SQLite / openpyxl / pytest + httpx(ASGITransport)

**设计依据：** `docs/superpowers/specs/2026-10-12-preview-local-first-editing-design.md`（commit `680247f`）

---

## Scope Check（为什么拆成两个计划）

| 计划 | 覆盖 | 产出（可独立验证） |
|---|---|---|
**计划 1（本文件）** | spec §5（后端契约）+ §8.1（后端测试迁移） | 后端保存契约 —— `pytest` 可完整验证 |
**计划 2（另写）** | spec §9.1 的 T0 五项验证 + §6（前端本地模型）+ §7（交互）+ §8.2（E2E） | 用户可见的能力 —— 依赖本计划的载荷契约 |

**为什么拆**：计划 2 的 T0 是**五项尚未验证的 Univer 能力**（公式是否随插行平移、facade 写样式/公式的真实方法名、`clearUndoRedo` 与"写样式不记录"的手段、撤销栈容量、`move-rows` 可靠性），结果可能反过来改前端实现细节。后端契约与之完全解耦，可以先落地、先测通，不被前端不确定性阻塞。

**🔴 中间态警告（必须在实施前知道）**：本计划把 `/preview/save` 的请求体换成新形状后，**旧前端（计划 2 落地前）的「保存修改」会一直 400**。两个计划要连续实施完再做人工验收；中途不要演示预览页的保存，也不要只部署后端。

---

## File Structure

| 文件 | 动作 | 职责 |
|---|---|---|
`backend/app/api/budget_materials.py` | Modify (:217-248) | 抽出 `replace_materials(db, session_id, entries)`（删光重插、不提交）；端点改为"调用它 + commit" |
`backend/app/api/budget_equipment.py` | Modify (:196-226) | 同上：`replace_equipment` |
`backend/app/api/integration_workload.py` | Modify (:249-279) | 同上：`replace_workload` |
`backend/app/api/budget_entries.py` | Modify (:397-458) | 同上：`replace_entries(db, session_id, entries, budget_type)` |
`backend/app/services/preview_commit.py` | **Create** | 新载荷的纯逻辑层：形状校验、baseline 比对、列白名单与值域、删除差集、段/块排序、设备大类推断 |
`backend/app/api/preview.py` | **Create** | 新保存端点（同路径 `POST /sessions/{id}/preview/save`）与 `_to_iso` |
`backend/app/api/preview_helpers.py` | **Create** | 从 `agent.py` 搬迁并改名的助手：`rows_by_sheet`（原 `_preview_rows_by_sheet`）、`bulk_replace_sheet`（原 `_bulk_upsert_sheet`，改调不提交的 `replace_*`）、`detach_rows`（原 `_detach`）、`resolve_new_row`（原 `_quota_fields_or_400` + `_resolve_workload_or_400`）、`build_sheet_rows`（原 `_make_new_row` + 补丁套用） |
`backend/app/main.py` | Modify (:29-41) | 注册 `preview.router` |
`backend/app/api/agent.py` | Modify（删 :684-690、:969-1050、:1050-1170、:1172-1270、:1273-1400） | 旧保存端点、旧行操作端点及其私有助手全部退场 |
`backend/tests/test_bulk_replace_no_commit.py` | **Create** | Task 1 的"不提交"断言 |
`backend/tests/test_preview_commit.py` | **Create** | Task 2/3 的纯函数用例 |
`backend/tests/test_preview_commit_api.py` | **Create** | Task 4 的端到端用例（含原子性、陈旧快照） |
`backend/tests/test_preview_rows_api.py` | Modify | Task 5：旧端点用例删除，业务规则用例的替代点在 Task 2/3/4 |
`backend/tests/test_preview_rows.py` | **Delete** | Task 5：`plan_row_op` 退场，其分段语义由 `order_rows` 用例取代 |
`backend/tests/test_preview_save.py` | Modify | Task 6：15 条端到端用例改新载荷 |
`backend/tests/test_preview_edit.py` | Modify | Task 6：`validate_and_plan` 更名为按行校验后的用例迁移 |

**分解理由**：`preview_commit.py`（纯逻辑）与 `preview.py`（薄端点）的切分与既有 `preview_edit.py` / `preview_rows.py` + `agent.py` 端点的分工**同构** —— 语义（分段、排序、删除差集）可脱离 HTTP 与 DB 单测，端点只负责鉴权、查参照库、落库、重建。

---

## 已核实的现状事实（写任务时依赖，**不要重新调查**）

| 事实 | 依据 |
|---|---|
四个 bulk-upsert 端点各自 `await db.commit()` | `budget_materials.py:247`、`budget_equipment.py:226`、`integration_workload.py:278`、`budget_entries.py:457` |
`BudgetEntry` 的 bulk-upsert 里 `sort_order=ent.sort_order if ent.sort_order is not None else i + 1`（1 起始） | `budget_entries.py:450` |
另三张表是 `... if ent.sort_order is not None else i`（**0 起始**，历史口径不动） | `budget_materials.py:244`、`budget_equipment.py:223`、`integration_workload.py:268` |
`BudgetEntry` bulk-upsert 需按 `budget_type` 分段删除；空载荷必须显式给 `budget_type` | `budget_entries.py:410-428` |
列白名单 / 公式列 / 值域转换已存在且同源 writer 常量 | `preview_edit.py:54-70`（`EDITABLE_COLS` / `FORMULA_COLS`）、`:214`（`_convert_value`）、`:104`（`_InvalidValue`） |
`sheet → budget_type` 映射已存在 | `preview_edit.py:83-86`（`BUDGET_TYPE_BY_SHEET`） |
五张表的 DB 记录按 sheet 分组读取的函数已存在 | `agent.py:693-737`（`_preview_rows_by_sheet`） |
`_bulk_upsert_sheet`（唯一写入路径的载荷装配）已存在 | `agent.py:740-855` |
`_detach(db, rows)`（expunge 守卫）已存在 | `agent.py:858-872` |
定额解析 `_quota_fields_or_400`、集成项解析 `_resolve_workload_or_400` 已存在（将被搬迁） | `agent.py:1063-1101` |
表四设备列映射**没有大类列** | `generate_budget.py:2415-2418` |
表四设备大类顺序 = `TABLE4_EQUIPMENT_ROWS` 的键序 `("一","二","三","四","五")` | `generate_budget.py:2112-2119` |
表四主材分段 = 甲供段在前、乙供段在后，未知一律归甲供 | `generate_budget.py:1481-1491` |
路由注册位置 | `main.py:29-41` |
测试用 `httpx.ASGITransport(app=app)` + 真 JWT（`create_access_token({"sub": str(user.id)})`），全程**一次** `asyncio.run` | `tests/test_preview_save.py:107-212` |
`tests/conftest.py` 把 `DATA_DIR` 隔离到临时目录（所有测试文件共享同一套表） | `tests/conftest.py:9-10` |

**测试命令（务必用这个）**：
```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q
```
**改造前基线：281 passed**（2026-10-12 实测，95.9s）。系统 `python3` 缺依赖，不要用。

---

## Task 1: 四个 bulk-upsert 抽出「不提交」的 `replace_*`

**为什么先做这个**：新保存契约要在**一个事务**里写多张表（spec §5.5），所以必须先拿到"能写、但不 commit"的内部函数。这一步**不改变任何对外行为**，是纯重构。

**Files:**
- Modify: `backend/app/api/budget_materials.py:217-248`
- Modify: `backend/app/api/budget_equipment.py:196-226`
- Modify: `backend/app/api/integration_workload.py:249-279`
- Modify: `backend/app/api/budget_entries.py:397-458`
- Test: `backend/tests/test_bulk_replace_no_commit.py`

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_bulk_replace_no_commit.py`：

```python
"""四个 replace_* 内部函数**不提交**事务（spec 2026-10-12 §5.5 的单事务前提）。

怎么断言"没提交"：调用 replace_* 之后 `await db.rollback()`，再开一个新 session 读 ——
若内部 commit 过，改动就回滚不掉，行数会是写入后的值。

每个文件一个用例（四个模块的写入口径不同：BudgetEntry 分 budget_type 段、其余按 session 整表）。
"""
import asyncio

from sqlalchemy import select

from app.agent.models import AgentSession
from app.database import async_session, init_db
from app.models import (
    BudgetEntry,
    BudgetEquipmentEntry,
    BudgetMaterialEntry,
    IntegrationWorkloadEntry,
    User,
)


async def _seed(db):
    user = User(username="t-no-commit", hashed_password="", display_name="x")
    db.add(user)
    await db.commit()
    await db.refresh(user)
    sess = AgentSession(user_id=user.id, project_name="no-commit", file_path="",
                        equipment_confirmed=[])
    db.add(sess)
    await db.commit()
    await db.refresh(sess)
    return sess.id


async def _count(model, session_id):
    async with async_session() as db:
        rows = (await db.execute(
            select(model).where(model.agent_session_id == session_id)
            .execution_options(populate_existing=True)
        )).scalars().all()
        return len(rows)


async def _run_all():
    await init_db()

    async with async_session() as db:
        sid = await _seed(db)
        db.add(BudgetMaterialEntry(agent_session_id=sid, material_name="原主材", unit="条",
                                   quantity=1, unit_price=1, supply_type="甲供材料",
                                   material_category="其他", sort_order=1))
        db.add(BudgetEquipmentEntry(agent_session_id=sid, equipment_name="原设备", unit="台",
                                    quantity=1, unit_price=1, equipment_category="一",
                                    sort_order=1))
        db.add(IntegrationWorkloadEntry(agent_session_id=sid, sort_order=1,
                                        work_item="设备安装", attr="新增", unit="台",
                                        quantity=1, unit_days=1.0, total_days=1.0))
        db.add(BudgetEntry(agent_session_id=sid, budget_type="construction", quota_no="T-1",
                           quota_name="原施工项", unit="项", quantity=1,
                           skilled_days=1.0, unskilled_days=0.5, sort_order=1))
        await db.commit()

    # ① 主材
    from app.api.budget_materials import BudgetMaterialBulkItem, replace_materials
    async with async_session() as db:
        await replace_materials(db, sid, [
            BudgetMaterialBulkItem(material_name="新主材A"),
            BudgetMaterialBulkItem(material_name="新主材B"),
        ])
        assert await _count(BudgetMaterialEntry, sid) == 2, "同一事务内应看得到两行"
        await db.rollback()
    assert await _count(BudgetMaterialEntry, sid) == 1, "replace_materials 不许自己 commit"

    # ② 设备
    from app.api.budget_equipment import BudgetEquipmentBulkItem, replace_equipment
    async with async_session() as db:
        await replace_equipment(db, sid, [BudgetEquipmentBulkItem(equipment_name="新设备")])
        await db.rollback()
    assert await _count(BudgetEquipmentEntry, sid) == 1, "replace_equipment 不许自己 commit"

    # ③ 集成工作量细表
    from app.api.integration_workload import (
        IntegrationWorkloadBulkItem, replace_workload,
    )
    async with async_session() as db:
        await replace_workload(db, sid, [IntegrationWorkloadBulkItem(work_item="调测")])
        await db.rollback()
    assert await _count(IntegrationWorkloadEntry, sid) == 1, "replace_workload 不许自己 commit"

    # ④ 表三甲（BudgetEntry，需显式 budget_type）
    from app.api.budget_entries import BudgetEntryBulkItem, replace_entries
    async with async_session() as db:
        await replace_entries(db, sid, [BudgetEntryBulkItem(quota_no="T-2", quota_name="新")],
                              "construction")
        await db.rollback()
    assert await _count(BudgetEntry, sid) == 1, "replace_entries 不许自己 commit"


def test_replace_functions_do_not_commit():
    asyncio.run(_run_all())
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_bulk_replace_no_commit.py -q`
Expected: FAIL —— `ImportError: cannot import name 'replace_materials'`

- [ ] **Step 3: 改 `budget_materials.py`**

把 `bulk_upsert_materials`（:217-248）拆成"内部函数 + 端点"两部分：

```python
async def replace_materials(db: AsyncSession, session_id: int, entries: list) -> int:
    """整表覆盖主材（删光重插），**不提交** —— 事务边界由调用方掌握。

    为什么把 commit 交给调用方：预览保存一次可能同时改多张表（spec 2026-10-12 §5.5），
    逐表 commit 会在中途失败时留下"前几张表已写、后面的没写"的半成品。
    端点 `bulk_upsert_materials` 与预览保存都调用本函数，只是 commit 时机不同 ——
    写入载荷的构建逻辑仍然只有这一处（保住"唯一写入路径"）。
    """
    await db.execute(
        delete(BudgetMaterialEntry).where(
            BudgetMaterialEntry.agent_session_id == session_id,
        )
    )
    for i, ent in enumerate(entries):
        row = BudgetMaterialEntry(
            agent_session_id=session_id,
            material_name=ent.material_name,
            material_spec=ent.material_spec or "",
            unit=ent.unit or "",
            quantity=ent.quantity or 0,
            unit_price=ent.unit_price or 0,
            supply_type=ent.supply_type or "甲供材料",
            material_category=ent.material_category or "其他",
            remark=ent.remark or "",
            # 用 is not None 而不是真值判断：sort_order=0 是合法值但 0 为 falsy，
            # 会被误判成"未提供"而静默回落成位置序号 i（D2）。
            sort_order=ent.sort_order if ent.sort_order is not None else i,
        )
        db.add(row)
    await db.flush()
    return len(entries)


@router.post("/by-session/{session_id}/bulk-upsert", response_model=dict)
async def bulk_upsert_materials(
    session_id: int,
    req: BulkUpsertRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """整张表覆盖：删除该 session 下所有主材，重写为 req.entries"""
    await _verify_session(session_id, user.id, db)
    count = await replace_materials(db, session_id, req.entries)
    await db.commit()
    return {"ok": True, "count": count}
```

- [ ] **Step 4: 同样改 `budget_equipment.py` 与 `integration_workload.py`**

`budget_equipment.py`：把 `bulk_upsert_equipment`（:196-226）的循环体原样搬进

```python
async def replace_equipment(db: AsyncSession, session_id: int, entries: list) -> int:
    """整表覆盖设备（删光重插），**不提交**。理由见 budget_materials.replace_materials。"""
    await db.execute(
        delete(BudgetEquipmentEntry).where(
            BudgetEquipmentEntry.agent_session_id == session_id,
        )
    )
    for i, ent in enumerate(entries):
        row = BudgetEquipmentEntry(
            agent_session_id=session_id,
            equipment_name=ent.equipment_name,
            equipment_spec=ent.equipment_spec or "",
            unit=ent.unit or "",
            quantity=ent.quantity or 0,
            unit_price=ent.unit_price or 0,
            material_code=ent.material_code or "",
            needs_installation=ent.needs_installation,
            category_group=ent.category_group or "",
            equipment_category=ent.equipment_category or "",
            remark=ent.remark or "",
            sort_order=ent.sort_order if ent.sort_order is not None else i,
        )
        db.add(row)
    await db.flush()
    return len(entries)
```

端点改为：

```python
@router.post("/by-session/{session_id}/bulk-upsert", response_model=dict)
async def bulk_upsert_equipment(session_id: int, req: BulkUpsertRequest,
                                user: User = Depends(get_current_user),
                                db: AsyncSession = Depends(get_db)):
    await _verify_session(session_id, user.id, db)
    count = await replace_equipment(db, session_id, req.entries)
    await db.commit()
    return {"ok": True, "count": count}
```

`integration_workload.py`：同样处理 —— 内部函数

```python
async def replace_workload(db: AsyncSession, session_id: int, entries: list) -> int:
    """整表覆盖集成工作量细表（删光重插），**不提交**。理由见 budget_materials.replace_materials。"""
    await db.execute(
        delete(IntegrationWorkloadEntry).where(
            IntegrationWorkloadEntry.agent_session_id == session_id,
        )
    )
    for i, ent in enumerate(entries):
        row = IntegrationWorkloadEntry(
            agent_session_id=session_id,
            sort_order=ent.sort_order if ent.sort_order is not None else i,
            device_name=ent.device_name or "",
            work_item=ent.work_item or "",
            attr=ent.attr or "",
            unit=ent.unit or "",
            quantity=ent.quantity or 0,
            unit_days=ent.unit_days or 0,
            total_days=ent.total_days or 0,
        )
        db.add(row)
    await db.flush()
    return len(entries)
```

端点：

```python
@router.post("/by-session/{session_id}/bulk-upsert", response_model=dict)
async def bulk_upsert_workload(session_id: int, req: BulkUpsertRequest,
                               user: User = Depends(get_current_user),
                               db: AsyncSession = Depends(get_db)):
    """整张表覆盖：删除该 session 下所有细表行，重写为 req.entries"""
    await _verify_session(session_id, user.id, db)
    count = await replace_workload(db, session_id, req.entries)
    await db.commit()
    return {"ok": True, "count": count}
```

- [ ] **Step 5: 改 `budget_entries.py`（分段语义要一起搬）**

```python
async def replace_entries(db: AsyncSession, session_id: int, entries: list,
                          budget_type: str | None = None) -> int:
    """整表覆盖某个 budget_type 段的预算条目（删光重插），**不提交**。

    分段：非空载荷沿用"取 entries[0]"的既有契约；空载荷必须显式指定 budget_type ——
    表三甲（construction）与表三丙（instrument）**共用** budget_entries，只按 session
    删会把另一段一起删光（用户删掉某段最后一行时，那段载荷就是空的）。
    """
    bt = entries[0].budget_type if entries else budget_type
    if bt is None:
        raise HTTPException(400, detail={"rejected": [{"code": "missing_budget_type"}]})

    await db.execute(
        delete(BudgetEntry).where(
            BudgetEntry.agent_session_id == session_id,
            BudgetEntry.budget_type == bt,
        )
    )
    for i, ent in enumerate(entries):
        # skilled_days / unskilled_days 已是"单位工日定额"（与生成脚本回填、
        # 单条 create_entry 的语义一致），直接存前端传来的定额值。
        db.add(BudgetEntry(
            agent_session_id=session_id,
            quota_no=ent.quota_no,
            quota_name=ent.quota_name,
            unit=ent.unit,
            quantity=ent.quantity,
            skilled_days=round4(ent.skilled_days or 0),
            unskilled_days=round4(ent.unskilled_days or 0),
            labor_cost=ent.labor_cost,
            material_cost=ent.material_cost,
            machine_cost=ent.machine_cost,
            instrument_cost=ent.instrument_cost,
            total_cost=ent.total_cost,
            budget_type=ent.budget_type,
            sort_order=ent.sort_order if ent.sort_order is not None else i + 1,
            machine_name=ent.machine_name or "",
            machine_qty_per_unit=ent.machine_qty_per_unit or 0,
            machine_unit_price=ent.machine_unit_price or 0,
        ))
    await db.flush()
    return len(entries)


@router.post("/by-session/{session_id}/bulk-upsert", response_model=dict)
async def bulk_upsert(session_id: int, req: BulkUpsertRequest,
                      user: User = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)):
    """整张表覆盖：删除该 session 下指定 budget_type 的所有条目，重写为 req.entries"""
    await _verify_session(session_id, user.id, db)
    count = await replace_entries(db, session_id, req.entries, req.budget_type)
    await db.commit()
    return {"ok": True, "count": count}
```

⚠️ 注意：`entries[0].budget_type` 为空的场景保持不变（`BudgetEntryBulkItem.budget_type` 有默认值），不要"顺手修"。

- [ ] **Step 6: 跑测试**

Run: `./.venv/bin/python -m pytest tests/test_bulk_replace_no_commit.py -q`
Expected: PASS（1 passed）

Run: `./.venv/bin/python -m pytest tests/ -q`
Expected: **282 passed**（281 + 新增 1）。若有失败，是本步重构改坏了行为 —— 先修，不要继续。

- [ ] **Step 7: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/app/api/budget_materials.py quota/backend/app/api/budget_equipment.py \
        quota/backend/app/api/integration_workload.py quota/backend/app/api/budget_entries.py \
        quota/backend/tests/test_bulk_replace_no_commit.py
git commit -m "refactor(api): 四个 bulk-upsert 抽出不提交的 replace_*（为预览单事务保存铺路）"
```

---

## Task 2: `preview_commit.py` —— 载荷校验（形状 / baseline / 列 / 值域 / 删除差集）

**Files:**
- Create: `backend/app/services/preview_commit.py`
- Test: `backend/tests/test_preview_commit.py`

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_preview_commit.py`（纯函数，不需要 DB/HTTP）：

```python
"""新保存载荷的纯逻辑层（spec 2026-10-12 §5）：校验、删除差集、段/块排序。

本文件只喂**手写**的 db_rows_by_sheet（简单对象即可，本层只读
`id` / `equipment_category` / `supply_type` 这类属性）—— 测试替身见 Step 4 的
`tests/commit_helpers.py`。
"""
import pytest

from commit_helpers import Row            # tests/ 已在 sys.path 上（同 xlsx_diff.py 的用法）
from app.services.preview_commit import CommitRejected, plan_commit


def _payload(sheet, rows, baseline):
    return {"sheets": {sheet: {"baseline": baseline, "rows": rows}}}


def test_patch_only_touches_submitted_columns():
    plans = plan_commit(
        _payload("表三甲", [{"record_id": 96, "cells": {"E": 12}}], [96]),
        db_rows_by_sheet={"表三甲": {96: Row(id=96, budget_type="construction")}},
    )
    assert plans["表三甲"] == [
        {"record_id": 96, "cells": {"quantity": 12}, "resolve": None, "segment": None,
         "category": None},
    ]
```

> `Row`（`tests/commit_helpers.py` 或 `preview_commit` 导出的测试替身）在 Step 3 定义；这里的形状就是本层的完整输出契约。

其余用例（同样写在 `test_preview_commit.py`，每个都直接可跑）：

```python
def test_baseline_mismatch_is_rejected():
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表三甲", [{"record_id": 96, "cells": {}}], [96, 97]),
            db_rows_by_sheet={"表三甲": {96: Row(id=96)}},
        )
    assert exc.value.errors == [{"sheet": "表三甲", "reason": "stale_snapshot",
                                 "detail": "看到的行与库里的不一致（2 vs 1）"}]


def test_unknown_record_is_rejected():
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表三甲", [{"record_id": 999, "cells": {}}], [96, 999]),
            db_rows_by_sheet={"表三甲": {96: Row(id=96)}},
        )
    assert exc.value.errors[0]["reason"] == "unknown_record"


def test_duplicate_record_is_rejected():
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表三甲", [{"record_id": 96, "cells": {}}, {"record_id": 96, "cells": {}}],
                     [96]),
            db_rows_by_sheet={"表三甲": {96: Row(id=96)}},
        )
    assert exc.value.errors[0]["reason"] == "duplicate_record"


def test_formula_column_and_not_editable_column_are_rejected():
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表三甲", [{"record_id": 96, "cells": {"H": 1, "Z": 2}}], [96]),
            db_rows_by_sheet={"表三甲": {96: Row(id=96)}},
        )
    reasons = sorted(e["reason"] for e in exc.value.errors)
    assert reasons == ["formula_column", "not_editable"]


def test_invalid_value_is_rejected():
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表三甲", [{"record_id": 96, "cells": {"E": -1}}], [96]),
            db_rows_by_sheet={"表三甲": {96: Row(id=96)}},
        )
    assert exc.value.errors[0]["reason"] == "invalid_value"


def test_delete_is_expressed_by_absence():
    plans = plan_commit(
        _payload("表三甲", [{"record_id": 96, "cells": {}}], [96, 97]),
        db_rows_by_sheet={"表三甲": {96: Row(id=96), 97: Row(id=97)}},
    )
    assert [r["record_id"] for r in plans["表三甲"]] == [96]   # 97 缺省 = 删除


def test_empty_rows_means_clear_the_sheet():
    plans = plan_commit(
        _payload("表三甲", [], [96]),
        db_rows_by_sheet={"表三甲": {96: Row(id=96)}},
    )
    assert plans["表三甲"] == []


def test_new_row_needs_quota_no():
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表三甲", [{"record_id": None, "cells": {"E": 1}}], []),
            db_rows_by_sheet={"表三甲": {}},
        )
    assert exc.value.errors[0]["reason"] == "missing_quota_no"


def test_new_row_carries_resolve_key():
    plans = plan_commit(
        _payload("表三甲", [{"record_id": None, "quota_no": "TXL7-029", "cells": {"E": 3}}], []),
        db_rows_by_sheet={"表三甲": {}},
    )
    assert plans["表三甲"][0]["resolve"] == {"quota_no": "TXL7-029"}
    assert plans["表三甲"][0]["cells"] == {"quantity": 3}


def test_material_new_row_requires_legal_supply_type():
    with pytest.raises(CommitRejected) as exc:
        plan_commit(
            _payload("表四主材", [{"record_id": None, "cells": {"B": "主材"}}], []),
            db_rows_by_sheet={"表四主材": {}},
        )
    assert exc.value.errors[0]["reason"] == "missing_supply_type"


def test_unknown_sheet_is_rejected():
    with pytest.raises(CommitRejected) as exc:
        plan_commit({"sheets": {"表九": {"baseline": [], "rows": []}}}, db_rows_by_sheet={})
    assert exc.value.errors[0]["reason"] == "unknown_sheet"


def test_malformed_payload_is_rejected():
    for bad in (None, {}, {"sheets": {}}, {"sheets": []}):
        with pytest.raises(CommitRejected) as exc:
            plan_commit(bad, db_rows_by_sheet={})
        assert exc.value.errors[0]["reason"] == "malformed_payload"
```

> ⚠️ 实施时修正：测试导入须写 `from tests.commit_helpers import Row`（`tests/` 是包，同 `xlsx_diff.py`）；`stale_snapshot` 的 `detail` 实际措辞为「提交里多出 [..] / 库里多出 [..]」，非「（2 vs 1）」。见提交 8d8bd76 / 12904df。

- [ ] **Step 2: 跑测试，确认失败**

Run: `./.venv/bin/python -m pytest tests/test_preview_commit.py -q`
Expected: FAIL —— `ModuleNotFoundError: No module named 'app.services.preview_commit'`

- [ ] **Step 3: 实现 `preview_commit.py`（本任务只做校验；排序在 Task 3）**

```python
"""新保存契约（按行提交）的纯逻辑层 —— 与 preview_edit.py 对称。

契约与理由见 specs/2026-10-12-preview-local-first-editing-design.md §5：
行清单 = 该表的**最终行序**（顺序即位置），每行只带**改动过的列**；
删除的表达是"该行不出现在清单里"；每张表带 baseline（进页面时看到的既有 record_id
集合）用于挡住陈旧快照 —— 否则客户端缺的那些行会被当成"用户删掉的"而静默删除。

本模块**不碰 DB、不碰 HTTP**：db_rows_by_sheet 由调用方给出（只读它的属性），
新行的解析（定额 / 集成项）由调用方在拿到 plan 之后做。
"""
from __future__ import annotations

from typing import Any

from app.services.preview_edit import (
    EDITABLE_COLS,
    FORMULA_COLS,
    _InvalidValue,
    _convert_value,
)

#: 五张表的权威清单 —— 与 preview_edit.EDITABLE_COLS 同源（不另起一份）。
SHEETS: tuple[str, ...] = tuple(EDITABLE_COLS)

#: 新行必须携带的解析键（值为 None 表示该表的新行不需要解析）
RESOLVE_KEYS: dict[str, tuple[str, ...]] = {
    "表三甲": ("quota_no",),
    "表三丙": ("quota_no",),
    "集成工作量细表": ("work_item",),
    "表四主材": (),
    "表四设备": (),
}

#: 表四主材的合法供货类型（与前端 SUPPLY_TYPES / writer 的 SEG_* 一致）
SUPPLY_TYPES: tuple[str, ...] = ("甲供材料", "乙供材料", "自购")


class CommitRejected(Exception):
    """载荷被拒绝。``errors`` 与端点返回的 ``rejected`` 同形。"""

    def __init__(self, errors: list[dict]) -> None:
        super().__init__(f"{len(errors)} 处被拒绝")
        self.errors = errors


def _err(reason: str, *, sheet=None, record_id=None, row_index=None, col=None, **extra):
    out = {"sheet": sheet, "reason": reason}
    if record_id is not None:
        out["record_id"] = record_id
    if row_index is not None:
        out["row_index"] = row_index
    if col is not None:
        out["col"] = col
    out.update(extra)
    return out


def _cells_to_fields(sheet: str, cells, errors: list[dict], *, record_id=None, row_index=None):
    """列字母 → 字段名 + 值域转换（沿用 preview_edit 的同一套转换表）。"""
    out: dict[str, Any] = {}
    if cells is None:
        return out
    if not isinstance(cells, dict):
        errors.append(_err("malformed_change", sheet=sheet, record_id=record_id,
                           row_index=row_index))
        return out
    for col, value in cells.items():
        col_key = col.strip().upper() if isinstance(col, str) else None
        cols = EDITABLE_COLS[sheet]
        if col_key is None or col_key not in cols:
            reason = ("formula_column" if col_key is not None
                      and col_key in FORMULA_COLS.get(sheet, ()) else "not_editable")
            errors.append(_err(reason, sheet=sheet, record_id=record_id,
                               row_index=row_index, col=col))
            continue
        field = cols[col_key]
        try:
            out[field] = _convert_value(field, value)
        except _InvalidValue as exc:
            errors.append(_err(exc.reason, sheet=sheet, record_id=record_id,
                               row_index=row_index, col=col))
    return out


def plan_commit(payload: Any, *, db_rows_by_sheet: dict) -> dict[str, list[dict]]:
    """校验整份载荷并产出「每张表的最终行清单」。

    Returns:
        ``{sheet: [row_plan, ...]}``；``row_plan = {"record_id",
        "cells"(字段名→值), "resolve"(新行的解析键或 None), "segment", "category"}``。
        行序尚未按段/块重排（Task 3 的 ``order_plans`` 负责）。

    Raises:
        CommitRejected: 任一条不合规。``errors`` 里逐条给出原因，**不做部分成功**。
    """
    errors: list[dict] = []
    if not isinstance(payload, dict) or not isinstance(payload.get("sheets"), dict) \
            or not payload["sheets"]:
        raise CommitRejected([_err("malformed_payload")])

    plans: dict[str, list[dict]] = {}

    for sheet, spec in payload["sheets"].items():
        if sheet not in SHEETS:
            errors.append(_err("unknown_sheet", sheet=sheet))
            continue
        if not isinstance(spec, dict) or not isinstance(spec.get("rows"), list):
            errors.append(_err("malformed_payload", sheet=sheet))
            continue

        db_rows: dict = db_rows_by_sheet.get(sheet) or {}
        baseline = spec.get("baseline")
        if not isinstance(baseline, list) or sorted(baseline) != sorted(db_rows):
            errors.append(_err("stale_snapshot", sheet=sheet,
                               detail=f"看到的行与库里的不一致"
                                      f"（{len(baseline) if isinstance(baseline, list) else '?'}"
                                      f" vs {len(db_rows)}）"))
            continue

        seen: set[int] = set()
        rows_out: list[dict] = []
        for idx, raw in enumerate(spec["rows"]):
            if not isinstance(raw, dict):
                errors.append(_err("malformed_change", sheet=sheet, row_index=idx))
                continue
            record_id = raw.get("record_id")
            if record_id is not None and not isinstance(record_id, int):
                errors.append(_err("malformed_change", sheet=sheet, row_index=idx))
                continue

            if record_id is not None:
                if record_id not in db_rows:
                    errors.append(_err("unknown_record", sheet=sheet, record_id=record_id))
                    continue
                if record_id in seen:
                    errors.append(_err("duplicate_record", sheet=sheet, record_id=record_id))
                    continue
                seen.add(record_id)
                cells = _cells_to_fields(sheet, raw.get("cells"), errors,
                                         record_id=record_id)
                rows_out.append({"record_id": record_id, "cells": cells, "resolve": None,
                                 "segment": None, "category": None})
                continue

            # ── 新行 ──
            resolve = {}
            for key in RESOLVE_KEYS[sheet]:
                value = raw.get(key)
                if not isinstance(value, str) or not value.strip():
                    errors.append(_err(f"missing_{key}", sheet=sheet, row_index=idx))
                    break
                resolve[key] = value.strip()
            else:
                if "attr" in raw:
                    resolve["attr"] = raw.get("attr") or ""
                cells = _cells_to_fields(sheet, raw.get("cells"), errors, row_index=idx)
                if sheet == "表四主材":
                    seg = cells.get("supply_type")
                    if seg not in SUPPLY_TYPES:
                        errors.append(_err("missing_supply_type", sheet=sheet, row_index=idx))
                        continue
                rows_out.append({"record_id": None, "cells": cells, "resolve": resolve,
                                 "segment": None, "category": None})

        plans[sheet] = rows_out

    if errors:
        raise CommitRejected(errors)
    return plans
```

- [ ] **Step 4: 加测试替身 `Row`**

在 `backend/tests/commit_helpers.py` 里定义（**只给测试用**，不放进 app）：

```python
"""preview_commit 的纯函数测试替身：本层只读 DB 行的少数属性。"""
class Row:
    def __init__(self, **kw):
        self.id = kw.pop("id", None)
        self.budget_type = kw.pop("budget_type", "construction")
        self.supply_type = kw.pop("supply_type", "甲供材料")
        self.equipment_category = kw.pop("equipment_category", "一")
        for k, v in kw.items():
            setattr(self, k, v)
```

（`tests/` 已在 `sys.path` 上 —— 既有 `tests/xlsx_diff.py` 就是这么被 import 的。）

- [ ] **Step 5: 跑测试**

Run: `./.venv/bin/python -m pytest tests/test_preview_commit.py -q`
Expected: PASS（12 passed）

- [ ] **Step 6: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/app/services/preview_commit.py quota/backend/tests/test_preview_commit.py \
        quota/backend/tests/commit_helpers.py
git commit -m "feat(preview): 新保存载荷的纯逻辑层（校验 + 删除差集 + 陈旧快照保护）"
```

---

## Task 3: `preview_commit.py` —— 段/块排序与表四设备大类推断

**Files:**
- Modify: `backend/app/services/preview_commit.py`
- Test: `backend/tests/test_preview_commit.py`（追加）

- [ ] **Step 1: 写失败测试（追加到 `test_preview_commit.py`）**

```python
def test_material_rows_are_grouped_by_segment_keeping_submission_order():
    """甲供段在前、乙供段在后；段内保持提交顺序（生成器就是这么落行的）。"""
    sheets = {"表四主材": {"baseline": [1, 2, 3],
                           "rows": [{"record_id": 3, "cells": {}},     # 乙供
                                    {"record_id": 1, "cells": {}},     # 甲供
                                    {"record_id": 2, "cells": {}}]}}   # 甲供
    plans = plan_commit(sheets, db_rows_by_sheet={"表四主材": {
        1: Row(id=1, supply_type="甲供材料"),
        2: Row(id=2, supply_type="甲供材料"),
        3: Row(id=3, supply_type="乙供材料"),
    }})
    assert [r["record_id"] for r in plans["表四主材"]] == [1, 2, 3]


def test_material_segment_follows_the_edited_supply_type():
    """J 列改了供货类型 ⇒ 该行按新段归位（与生成器一致）。"""
    sheets = {"表四主材": {"baseline": [1, 2],
                           "rows": [{"record_id": 1, "cells": {"J": "乙供材料"}},
                                    {"record_id": 2, "cells": {}}]}}
    plans = plan_commit(sheets, db_rows_by_sheet={"表四主材": {
        1: Row(id=1, supply_type="甲供材料"),
        2: Row(id=2, supply_type="甲供材料"),
    }})
    assert [r["record_id"] for r in plans["表四主材"]] == [2, 1]


def test_equipment_rows_are_grouped_by_category():
    sheets = {"表四设备": {"baseline": [1, 2],
                           "rows": [{"record_id": 1, "cells": {}},   # 三
                                    {"record_id": 2, "cells": {}}]}}  # 一
    plans = plan_commit(sheets, db_rows_by_sheet={"表四设备": {
        1: Row(id=1, equipment_category="三"),
        2: Row(id=2, equipment_category="一"),
    }})
    assert [r["record_id"] for r in plans["表四设备"]] == [2, 1]


def test_equipment_new_row_inherits_category_from_row_above():
    sheets = {"表四设备": {"baseline": [2],
                           "rows": [{"record_id": 2, "cells": {}},
                                    {"record_id": None, "cells": {}}]}}
    plans = plan_commit(sheets, db_rows_by_sheet={"表四设备": {
        2: Row(id=2, equipment_category="二"),
    }})
    assert plans["表四设备"][1]["category"] == "二"


def test_equipment_new_row_without_any_row_above_is_rejected():
    sheets = {"表四设备": {"baseline": [],
                           "rows": [{"record_id": None, "cells": {}}]}}
    with pytest.raises(CommitRejected) as exc:
        plan_commit(sheets, db_rows_by_sheet={"表四设备": {}})
    assert exc.value.errors[0]["reason"] == "unknown_category"


def test_equipment_new_row_above_has_no_category_is_rejected():
    sheets = {"表四设备": {"baseline": [2],
                           "rows": [{"record_id": 2, "cells": {}},
                                    {"record_id": None, "cells": {}}]}}
    with pytest.raises(CommitRejected) as exc:
        plan_commit(sheets, db_rows_by_sheet={"表四设备": {
            2: Row(id=2, equipment_category=""),
        }})
    assert exc.value.errors[0]["reason"] == "unknown_category"


def test_other_sheets_keep_submission_order():
    sheets = {"表三甲": {"baseline": [1, 2], "rows": [{"record_id": 2, "cells": {}},
                                                      {"record_id": 1, "cells": {}}]}}
    plans = plan_commit(sheets, db_rows_by_sheet={"表三甲": {1: Row(id=1), 2: Row(id=2)}})
    assert [r["record_id"] for r in plans["表三甲"]] == [2, 1]
```

> ⚠️ 实施时修正：这些排序用例的 `plan_commit` 调用须传 `{"sheets": sheets}` 包装层（示例里直接传 `sheets` 会 `malformed_payload`）；实现另补 `order_plans`「就地写 row_plan」契约说明。见提交 82f9a3e / 72ee700。

- [ ] **Step 2: 跑测试，确认失败**

Run: `./.venv/bin/python -m pytest tests/test_preview_commit.py -q`
Expected: FAIL —— `ImportError: cannot import name 'order_plans'`

- [ ] **Step 3: 实现（追加到 `preview_commit.py`，并让 `plan_commit` 在返回前调用它）**

```python
#: 表四主材的段序：甲供在前、乙供在后；未知一律归甲供段（与 writer 的 warn + 归甲供一致）
MATERIAL_SEGMENT_ORDER: tuple[str, ...] = ("甲供材料", "乙供材料")

#: 表四设备的大类顺序 = 模板预留行的键序
#: （generate_budget.TABLE4_EQUIPMENT_ROWS: "一".."五"）
EQUIPMENT_CATEGORY_ORDER: tuple[str, ...] = ("一", "二", "三", "四", "五")


def _segment_of(sheet: str, plan: dict, db_rows: dict) -> str | None:
    """该行的段落归属（表四主材用）；非分段表返回 None。"""
    if sheet != "表四主材":
        return None
    if plan["record_id"] is not None:
        row = db_rows[plan["record_id"]]
        return plan["cells"].get("supply_type") or getattr(row, "supply_type", None) \
            or "甲供材料"
    return plan["cells"].get("supply_type")


def _category_of(plan: dict, db_rows: dict) -> str | None:
    """该行的设备大类；新行取 ``plan["category"]``（由上方既有行推断而来）。"""
    if plan["record_id"] is not None:
        return getattr(db_rows[plan["record_id"]], "equipment_category", None) or ""
    return plan.get("category") or ""


def _infer_new_row_categories(sheet: str, rows: list[dict], db_rows: dict,
                              errors: list[dict]) -> None:
    """表四设备：新行的大类 = 它**上方最近的既有行**的大类（spec §5.2）。

    为什么用"上方最近的既有行"而不是前端传：`TABLE_4_EQUIPMENT_COLS` 里**没有大类列**
    （generate_budget.py:2415-2418），前端在网格里看不到也传不了它。而操作条只提供
    "插到选中行之后"，所以提交序里新行上方那条既有行就是锚点。
    推断不出来（新行在最前 / 上方既有行没有大类）→ 400 `unknown_category`，不猜。
    """
    if sheet != "表四设备":
        return
    for idx, plan in enumerate(rows):
        if plan["record_id"] is not None:
            continue
        anchor_cat = ""
        for above in reversed(rows[:idx]):
            if above["record_id"] is not None:
                anchor_cat = getattr(db_rows.get(above["record_id"]), "equipment_category",
                                     "") or ""
                break
        if not anchor_cat:
            errors.append(_err("unknown_category", sheet=sheet, row_index=idx,
                               detail="上方没有带大类的既有行，无法推断设备大类"))
            continue
        plan["category"] = anchor_cat


def order_plans(plans: dict[str, list[dict]], db_rows_by_sheet: dict | None = None) -> dict:
    """按段 / 块对每张表的行清单做**稳定排序**（段内保持提交顺序）。

    - 表四主材：甲供段 → 乙供段（生成器就是这么落行的）
    - 表四设备：大类 一→二→三→四→五
    - 其余三张表：原样（提交顺序就是最终顺序）
    """
    out: dict[str, list[dict]] = {}
    for sheet, rows in plans.items():
        db_rows = (db_rows_by_sheet or {}).get(sheet) or {}
        if sheet == "表四主材":
            for r in rows:
                r["segment"] = _segment_of(sheet, r, db_rows)
            out[sheet] = sorted(
                rows,
                key=lambda r: (MATERIAL_SEGMENT_ORDER.index(r["segment"])
                               if r["segment"] in MATERIAL_SEGMENT_ORDER else 0),
            )
        elif sheet == "表四设备":
            for r in rows:
                r["category"] = _category_of(r, db_rows) if r["record_id"] is not None \
                    else r["category"]
            out[sheet] = sorted(
                rows,
                key=lambda r: (EQUIPMENT_CATEGORY_ORDER.index(r["category"])
                               if r["category"] in EQUIPMENT_CATEGORY_ORDER
                               else len(EQUIPMENT_CATEGORY_ORDER)),
            )
        else:
            out[sheet] = list(rows)
    return out
```

`plan_commit` 的收尾改成：

```python
    if errors:
        raise CommitRejected(errors)

    # 表四设备的新行大类在这里推断（会把 unknown_category 追加进 errors）
    for sheet, rows in plans.items():
        _infer_new_row_categories(sheet, rows, db_rows_by_sheet.get(sheet) or {}, errors)
    if errors:
        raise CommitRejected(errors)

    return order_plans(plans, db_rows_by_sheet)
```

⚠️ 注意两点：
1. `_infer_new_row_categories` 必须在**排序前**跑（排序键用到 `category`）；
2. `sorted` 是稳定排序 —— 段内/块内保持提交顺序，不要用 `sort` 加多级键破坏这一点。

- [ ] **Step 4: 跑测试**

Run: `./.venv/bin/python -m pytest tests/test_preview_commit.py -q`
Expected: PASS（19 passed）

- [ ] **Step 5: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/app/services/preview_commit.py quota/backend/tests/test_preview_commit.py
git commit -m "feat(preview): 新保存载荷的段/块排序与表四设备大类推断"
```

---

## Task 4: 新保存端点（`api/preview.py`，单事务）

**Files:**
- Create: `backend/app/api/preview.py`
- Modify: `backend/app/main.py:29-41`
- Test: `backend/tests/test_preview_commit_api.py`

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_preview_commit_api.py`。**必须覆盖**：改格、插新行（含定额解析）、删除、段/块排序、`stale_snapshot`、**原子性**（两表同批、一张被拒 → 两表都零变化）。

```python
"""POST /preview/save（新载荷）端到端：写库、原子性、陈旧快照保护。

沿用 tests/test_preview_save.py 的写法：httpx ASGITransport + 真 JWT，全部在**一次**
asyncio.run 里跑完（多次 asyncio.run 会换事件循环却复用同一个 engine）。
"""
import asyncio

import httpx
from sqlalchemy import select

from app.agent.models import AgentSession
from app.database import async_session, init_db
from app.main import app
from app.models import BudgetEntry, BudgetEquipmentEntry, User
from app.services.auth import create_access_token

API = "/api/agent"


async def _rows(model, session_id):
    async with async_session() as db:
        return (await db.execute(
            select(model).where(model.agent_session_id == session_id)
            .order_by(model.sort_order, model.id)
            .execution_options(populate_existing=True)
        )).scalars().all()


async def _run_all():
    await init_db()
    async with async_session() as db:
        user = User(username="t-commit", hashed_password="", display_name="x")
        db.add(user)
        await db.commit()
        await db.refresh(user)
        sess = AgentSession(user_id=user.id, project_name="commit", file_path="",
                            equipment_confirmed=[])
        db.add(sess)
        await db.commit()
        await db.refresh(sess)
        sid = sess.id
        db.add_all([
            BudgetEntry(agent_session_id=sid, budget_type="construction", quota_no="A-1",
                        quota_name="甲1", unit="项", quantity=1, skilled_days=1.0,
                        unskilled_days=0.0, sort_order=1),
            BudgetEntry(agent_session_id=sid, budget_type="construction", quota_no="A-2",
                        quota_name="甲2", unit="项", quantity=1, skilled_days=1.0,
                        unskilled_days=0.0, sort_order=2),
            BudgetEntry(agent_session_id=sid, budget_type="instrument", quota_no="B-1",
                        quota_name="丙1", unit="台", quantity=1, sort_order=1),
            BudgetEquipmentEntry(agent_session_id=sid, equipment_name="设备1", unit="台",
                                 quantity=1, unit_price=1, equipment_category="二",
                                 sort_order=1),
        ])
        await db.commit()
        rows = await _rows(BudgetEntry, sid)
        ids = {(r.budget_type, r.quota_no): r.id for r in rows}
        token = create_access_token({"sub": str(user.id)})

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        hdrs = {"Authorization": f"Bearer {token}"}

        async def save(payload):
            return await client.post(f"{API}/sessions/{sid}/preview/save", json=payload,
                                     headers=hdrs)

        async def preview():
            return await client.get(f"{API}/sessions/{sid}/preview", headers=hdrs)

        cm = (await preview()).json()["coord_map"]
        base3a = sorted(cm["表三甲"])
        base3c = sorted(cm["表三丙"])

        # ① 改格 + 插新行（定额解析）+ 删除最后一行 —— 一次提交三件事
        r = await save({"sheets": {
            "表三甲": {
                "baseline": base3a,
                "rows": [
                    {"record_id": ids[("construction", "A-1")], "cells": {"E": 9}},
                    {"record_id": None, "quota_no": "TSY3-031", "cells": {"E": 2}},
                ],
            },
        }})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["snapshot"] and body["coord_map"]

        # ② 陈旧快照：baseline 与库不一致 → 400 且什么都不写
        r = await save({"sheets": {"表三丙": {"baseline": [999999], "rows": []}}})
        assert r.status_code == 400
        assert r.json()["rejected"][0]["reason"] == "stale_snapshot"

        # ③ 原子性：表三丙合法 + 表四设备非法（新行上方无既有行）→ 两张表都零变化
        before3c = [(x.id, x.quantity) for x in await _rows(BudgetEntry, sid)
                    if x.budget_type == "instrument"]
        r = await save({"sheets": {
            "表三丙": {"baseline": base3c,
                       "rows": [{"record_id": ids[("instrument", "B-1")], "cells": {"E": 5}}]},
            "表四设备": {"baseline": [], "rows": [{"record_id": None, "cells": {}}]},
        }})
        assert r.status_code == 400
        assert {e["reason"] for e in r.json()["rejected"]} == {"unknown_category"}
        after3c = [(x.id, x.quantity) for x in await _rows(BudgetEntry, sid)
                   if x.budget_type == "instrument"]
        assert after3c == before3c, "一张表被拒时另一张表也不许写入（单事务）"

        # ④ 新行写在既有行**下方** ⇒ 大类按上方既有行推断（种子设备是"二"）
        r = await save({"sheets": {
            "表四设备": {"baseline": sorted(cm["表四设备"]),
                         "rows": [{"record_id": ids_device, "cells": {}},
                                  {"record_id": None, "cells": {"B": "新设备"}}]},
        }})
        assert r.status_code == 200, r.text
        eqs = await _rows(BudgetEquipmentEntry, sid)
        assert [x.equipment_category for x in eqs] == ["二", "二"]
        assert [x.equipment_name for x in eqs][1] == "新设备"

        # ⑤ 反过来：新行在最前 ⇒ 上方没有既有行 ⇒ 400（不猜大类），且 DB 不变
        before = [x.equipment_name for x in eqs]
        r = await save({"sheets": {
            "表四设备": {"baseline": sorted(x.id for x in eqs),
                         "rows": [{"record_id": None, "cells": {}},
                                  {"record_id": eqs[0].id, "cells": {}}]},
        }})
        assert r.status_code == 400
        assert r.json()["rejected"][0]["reason"] == "unknown_category"
        assert [x.equipment_name for x in await _rows(BudgetEquipmentEntry, sid)] == before

    print("ALL OK")


def test_preview_commit_endpoint():
    asyncio.run(_run_all())
```

⚠️ 种子阶段要一并取出设备行 id，供 ④/⑤ 使用：

```python
        eq_seed = await _rows(BudgetEquipmentEntry, sid)
        ids_device = eq_seed[0].id
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `./.venv/bin/python -m pytest tests/test_preview_commit_api.py -q`
Expected: FAIL（400 `malformed_payload` 或 422 —— 旧端点还在收 `changes`）

- [ ] **Step 3: 创建 `api/preview.py`**

从 `agent.py` **搬迁**（不是复制）：`PreviewSaveRequest`、`_preview_rows_by_sheet`、`_bulk_upsert_sheet`、`_detach`、`_quota_fields_or_400`、`_resolve_workload_or_400`。新模块骨架：

```python
"""预览页的保存端点（新契约：按行提交，见 specs/2026-10-12-…-design.md §5）。

为什么单独成文件：这套契约有三段彼此独立的职责 —— 纯校验/排序（preview_commit.py）、
参照库解析（本文件的两个 resolve 助手）、事务与重建（端点本身）。留在 agent.py 里会
与 1400 行的会话/预算逻辑混在一起（也是 spec §5.5 提到的 M-5 落点）。
"""
from __future__ import annotations

import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.models import AgentSession
from app.database import get_db
from app.models import User
from app.services.auth import get_current_user
from app.services.preview_commit import CommitRejected, plan_commit

router = APIRouter(prefix="/api/agent", tags=["预览保存"])


def _to_iso(dt: datetime.datetime) -> str:
    """与 agent.py 同形的时间串（前端按它显示生成时间）。"""
    return dt.isoformat()


class PreviewSaveRequest(BaseModel):
    """新载荷：``{sheets: {表名: {baseline: [record_id...], rows: [{record_id, cells, ...}]}}}``。

    形状与语义见 spec §5.1；``cells`` 的键是**列字母**（如 ``"E"``），前端不需要知道 DB 字段名。
    """
    sheets: dict = {}


@router.post("/sessions/{session_id}/preview/save")
async def save_preview_budget(session_id: int, req: PreviewSaveRequest,
                              user: User = Depends(get_current_user),
                              db: AsyncSession = Depends(get_db)):
    """保存预览页的本地改动（格编辑 + 行操作），**单事务**，返回重建后的快照。

    流程：
    1. 鉴权 + 读 DB 记录（按 sheet 分组）
    2. plan_commit：校验（含 baseline 陈旧保护）+ 段/块排序
    3. 解析新行（定额 / 集成项）
    4. 逐表：既有行套字段补丁，新行按解析结果建 ORM 实例 → 走 replace_*（不提交）
    5. 一次 commit → 重建快照返回

    响应：200 ``{snapshot, editable, coord_map, applied, generated_at}``
    400 ``{rejected: [...], detail}``（**DB 未被修改**）
    """
    from app.api.preview_helpers import (
        bulk_replace_sheet, build_sheet_rows, detach_rows, resolve_new_row, rows_by_sheet,
    )
    from app.services.budget_workbook import build_budget_workbook, has_budget_entries
    from app.services.xlsx_to_univer import workbook_to_univer_snapshot

    # ① 鉴权
    session = (await db.execute(
        select(AgentSession).where(AgentSession.id == session_id,
                                   AgentSession.user_id == user.id)
    )).scalar_one_or_none()
    if not session:
        raise HTTPException(404, "会话不存在")
    if not await has_budget_entries(db, session_id):
        raise HTTPException(404, "该会话尚未生成预算数据")

    grouped = await rows_by_sheet(db, session_id)

    # ② 校验 + 排序（纯逻辑层；任一不合规 → 整批拒绝）
    try:
        plans = plan_commit({"sheets": req.sheets}, db_rows_by_sheet=grouped)
    except CommitRejected as exc:
        return JSONResponse(status_code=400, content={
            "rejected": exc.errors,
            "detail": f"{len(exc.errors)} 处被拒绝，数据库未做任何修改",
        })

    # ③ 解析新行（定额 / 集成项）——解析失败同样是整批拒绝
    errors: list[dict] = []
    resolved: dict[tuple, dict] = {}
    for sheet, rows in plans.items():
        for idx, row in enumerate(rows):
            if row["resolve"] is None:
                continue
            fields = await resolve_new_row(db, sheet, row["resolve"], errors, idx)
            if fields is not None:
                resolved[(sheet, idx)] = fields
    if errors:
        return JSONResponse(status_code=400, content={
            "rejected": errors,
            "detail": f"{len(errors)} 处被拒绝，数据库未做任何修改",
        })

    # ④ 造行：既有行套补丁、新行按解析结果建实例，然后逐表替换（不提交）
    applied = 0
    for sheet, rows in plans.items():
        payload_rows = build_sheet_rows(sheet, rows, grouped[sheet], resolved)
        applied += len(payload_rows)
        detach_rows(db, payload_rows)
        await bulk_replace_sheet(db, session_id, sheet, payload_rows)

    # ⑤ 一次提交
    await db.commit()

    # ⑥ 重建快照
    new_coord: dict = {}
    wb = await build_budget_workbook(db, session, coord_out=new_coord)
    snapshot = workbook_to_univer_snapshot(
        wb, workbook_id=f"quota-budget-{session_id}",
        name=f"{session.project_name or '预算表'}.xlsx",
    )
    return {
        "snapshot": snapshot,
        "editable": new_coord.get("editable") or {},
        "coord_map": new_coord.get("coord_map") or {},
        "applied": applied,
        "generated_at": _to_iso(datetime.datetime.now(datetime.timezone.utc)),
    }
```

> 助手放 `app/api/preview_helpers.py`（`rows_by_sheet` / `bulk_replace_sheet` / `detach_rows`
> / `resolve_new_row` / `build_sheet_rows`），把"搬自 agent.py 的 `_preview_rows_by_sheet` /
> `_bulk_upsert_sheet` / `_detach` / `_quota_fields_or_400` / `_resolve_workload_or_400` /
> `_make_new_row`"逐个改名搬过去：
>
> - `rows_by_sheet`：原 `_preview_rows_by_sheet`，**行为一字不改**（按 sheet 分组、读序 = `(budget_type, sort_order, id)`）
> - `bulk_replace_sheet`：原 `_bulk_upsert_sheet` 的四条分支，但末尾调用**本计划 Task 1 的
>   `replace_entries` / `replace_materials` / `replace_equipment` / `replace_workload`**（不提交），
>   不再调用会自己 commit 的端点函数。
>   ⚠️ **空 `rows` = 清空该表**：表三甲/三丙 分支必须把 `budget_type=BUDGET_TYPE_BY_SHEET[sheet]`
>   显式传给 `replace_entries`（载荷为空时端点无法从 entries 推断分段 —— 这正是
>   `test_budget_entries_save_normalises_sort_order_to_payload_order` 那组用例守护的老坑）
> - `detach_rows`：原 `_detach`（`r in db` 守卫必须保留）
> - `resolve_new_row(db, sheet, resolve, errors, idx)`：表三甲/三丙 → `_quota_fields_or_400`；
>   细表 → `_resolve_workload_or_400`；表四主材 / 设备 → 返回 `None`（不需要解析）。
>   解析失败**不抛 HTTPException**，而是 `errors.append({"sheet":…, "row_index":idx, "reason":…})`
>   并返回 `None`（这样多表同批时错误能一次报全）
> - `build_sheet_rows`：既有行 `setattr` 补丁（复用旧 save 的 ⑥ 步逻辑）+ 新行 `_make_new_row`
>   后套上 `resolved` 与 `cells`（**解析结果先写、cells 后覆盖**，见 spec §5.1）

- [ ] **Step 4: 注册路由**

`backend/app/main.py`：在 import 组里加 `preview`，并在 `app.include_router(agent.router)` **之前**加

```python
app.include_router(preview.router)
```

⚠️ 顺序有意义：预览保存的路径与 `agent.router` 同前缀，先注册谁不影响路由匹配（路径不同），但放前面便于阅读。

- [ ] **Step 5: 干掉旧的保存端点**

删掉 `agent.py` 里的旧 `save_preview_budget`（:1273-1400）与 `PreviewSaveRequest`（:684-690）——
新端点在 `preview.py` 里用**同一路径**注册，旧的不删会两个 handler 抢同一路由。

Run: `./.venv/bin/python -m pytest tests/ -q`
Expected: `test_preview_save.py` 的 15 条**全部失败**（它们发的是旧 `changes` 载荷）—— 这是预期的，
Task 6 会迁移它们。其余用例应全绿。

- [ ] **Step 6: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/app/api/preview.py quota/backend/app/api/preview_helpers.py \
        quota/backend/app/api/agent.py quota/backend/app/main.py \
        quota/backend/tests/test_preview_commit_api.py
git commit -m "feat(preview): 按行提交的新保存端点（单事务 + 陈旧快照保护 + 段/块排序）"
```

---

## Task 5: 旧行操作端点退场 + 存量用例处置

**Files:**
- Modify: `backend/app/api/agent.py`（删 `PreviewRowRequest`、`preview_row_op`、`_NEW_ROW_KEY`、`_make_new_row`、`_resolve_new_fields`、`_materialize_workload_prefill`、`_only_prefill_errors`）
- Modify: `backend/tests/test_preview_rows_api.py`
- Delete: `backend/tests/test_preview_rows.py`

- [ ] **Step 1: 删除旧端点及其私有助手**

`agent.py` 里删这一整段（:969-1270）：`_NEW_ROW_KEY`、`_make_new_row`、`PreviewRowRequest`、
`_quota_fields_or_400`、`_resolve_workload_or_400`、`_resolve_new_fields`、`preview_row_op`、
`_materialize_workload_prefill`、`_only_prefill_errors`。

⚠️ `_quota_fields_or_400` / `_resolve_workload_or_400` / `_make_new_row` / `_detach` /
`_preview_rows_by_sheet` / `_bulk_upsert_sheet` 在 Task 4 已搬到
`preview_helpers.py` —— 删之前先 `grep -rn "_quota_fields_or_400\|_make_new_row" backend/app`
确认没有残留引用。

Run: `./.venv/bin/python -m pytest tests/ -q --collect-only | tail -3`
Expected: 收集不报错（`test_preview_rows.py` 仍在，Task 5 Step 2 才删）

- [ ] **Step 2: 删除 `test_preview_rows.py`**

`plan_row_op` / `anchor_index` / `resequence` 随端点退场，这 22 条纯函数用例的**语义继承者**是
`test_preview_commit.py` 的排序用例（Task 3）：段内保持提交顺序、跨段按段分组重排。

```bash
cd /home/clawhelper/telechat-latest
git rm quota/backend/tests/test_preview_rows.py
```

- [ ] **Step 3: 处置 `test_preview_rows_api.py` 的 39 条用例**

逐条按下面这张表处理（**不要整文件删**：前 8 条测的是 bulk-upsert 端点本身，与新契约无关）：

| 用例 | 处置 |
|---|---|
`test_materials_save_normalises_sort_order_to_payload_order` | **保留**（bulk-upsert 端点行为） |
`test_equipment_save_normalises_sort_order_to_payload_order` | **保留** |
`test_workload_save_normalises_sort_order_to_payload_order` | **保留** |
`test_budget_entries_save_normalises_sort_order_to_payload_order` | **保留** |
`test_bulk_upsert_with_empty_rows_clears_the_sheet` | **保留** |
`test_delete_last_row_of_a_segment_keeps_other_segment` | **保留** |
`test_delete_last_row_of_other_segment_keeps_first` | **保留** |
`test_empty_bulk_upsert_without_budget_type_400_and_db_untouched` | **保留** |
`test_preview_rows_http_contract` | **删除**（端点不存在了） |
其余全部 `test_insert_*` / `test_delete_*` / `test_move_*` / `test_unknown_*` / `test_missing_*` / `test_workload_*` | **删除**：它们测的是"传锚点/record_id/direction 的即时写库"，新契约里这些请求形态不存在。业务规则（定额解析、大类继承、段排序、各拒绝码）已在 Task 2/3/4 的用例里覆盖 |
`test_workload_prefill_sort_order_is_one_based` | 先看它是否只依赖 bulk-upsert：是 → 保留；若它调 `/preview/rows` 插细表 → **改写**成新契约的"新行落在指定位置"用例（见 Step 4） |

- [ ] **Step 4: 补一条细表预填行的新用例（替代被删的细表插入用例）**

追加到 `test_preview_commit_api.py`：细表 DB 无记录时，把"预填显示行"当成普通新行提交 ⇒
落库；**不提交**该表 ⇒ 它依旧 0 行（spec §5.4 的"没碰就不落库"由前端保证，服务端只写来件）。
在 `_run_all` 里另建一个干净 session（`AgentSession(user_id=user.id, project_name="prefill",
file_path="", equipment_confirmed=[])`，**不**给细表塞任何记录）：

```python
        # ⑥ 细表预填：没提交 → 仍是 0 行；提交两行 → 落库 2 行
        async def save2(payload, sid2):
            return await client.post(f"{API}/sessions/{sid2}/preview/save", json=payload,
                                     headers=hdrs)

        assert await _rows(IntegrationWorkloadEntry, sid2) == []
        r = await save2({"sheets": {"集成工作量细表": {
            "baseline": [],
            "rows": [
                {"record_id": None, "work_item": "设备安装", "attr": "新增",
                 "cells": {"C": "设备A", "G": 2}},
                {"record_id": None, "work_item": "设备安装", "attr": "新增",
                 "cells": {"C": "设备B", "G": 1}},
            ],
        }}}, sid2)
        assert r.status_code == 200, r.text
        wl = await _rows(IntegrationWorkloadEntry, sid2)
        assert [x.device_name for x in wl] == ["设备A", "设备B"]
        assert [x.sort_order for x in wl] == [1, 2]
        assert wl[0].unit and wl[0].unit_days, "单位与单位定额值由服务端解析带出"
```

（`_rows` 的 model 参数要支持 `IntegrationWorkloadEntry`；把它加到该测试文件的 import 里。）

- [ ] **Step 5: 跑测试**

Run: `./.venv/bin/python -m pytest tests/ -q`
Expected: 失败集合只剩 `test_preview_save.py`（Task 6 处理），其余全绿

- [ ] **Step 6: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/app/api/agent.py quota/backend/tests/test_preview_rows_api.py \
        quota/backend/tests/test_preview_commit_api.py
git rm --cached quota/backend/tests/test_preview_rows.py 2>/dev/null || true
git commit -m "refactor(preview): 旧行操作端点退场；存量用例按新契约处置"
```

- [ ] **Step 7: 记录 —— `_to_iso` 为何保持两份（C10）**

`preview.py::_to_iso`（`preview.py:29`，裸 `dt.isoformat()`）与 `agent.py::_to_iso`（`agent.py:40`，先兜 `None`、对 naive datetime 补 `timezone.utc`）**语义并不等价**（已核实）—— 所以这不是"重复即可去重"，合并前先要定"哪一份是权威"。二者当前在各自调用点上行为一致：预览端点只用它格式化 aware 的 `datetime.now(timezone.utc)`（`preview.py:131`），不欠 `agent` 版的 None/naive 兜底。
"合并会让 `preview.py` 反向依赖庞大的 `agent.py`"这层理由**只部分成立**：两者是**同一层**的兄弟路由模块、无循环依赖，谈不上"反向依赖"；真实代价是 `agent.py` 会连带拉起 orchestrator / hermes_adapter / classifier 一坨重依赖（`agent.py:29-33`），为一个两行助手把整条 agent 栈拖进预览保存端点不划算。故**保持两份**；更干净的抽小工具模块留待 Task 7。

> 同批 Task 7 收尾项（**勿在本任务删**）：`app/services/preview_rows.py` 与 `preview_edit.validate_and_plan` 已无生产引用，属死代码。

---

## Task 6: 迁移 `test_preview_save.py`（15 条）与 `test_preview_edit.py`（21 条）

**Files:**
- Modify: `backend/tests/test_preview_save.py`
- Modify: `backend/tests/test_preview_edit.py`

- [ ] **Step 1: `test_preview_save.py` 改载荷形状**

改动集中在一处 —— 该文件的 `save(changes)` 助手（:210-212）：

```python
        async def save(sheets, session_id=sid, hdrs=headers):
            return await client.post(f"{API}/sessions/{session_id}/preview/save",
                                     json={"sheets": sheets}, headers=hdrs)
```

然后每个用例把 `[{"sheet": ..., "row": r, "col": "E", "value": 9}]` 翻译成按行载荷：

```python
        # 旧：changes=[{"sheet": "表三甲", "row": q_row, "col": "E", "value": 9}]
        # 新：先用 coord_map 把行号换成 record_id，再按行提交
        rid = cm0["表三甲"][str(q_row)]["record_id"]
        r = await save({"表三甲": {
            "baseline": [e["record_id"] for e in cm0["表三甲"].values()
                         if e["record_id"] is not None],
            "rows": [{"record_id": rid, "cells": {"E": 9}}],
        }})
```

⚠️ **新载荷的语义是"整表行清单"** —— 只提交改动的那一行 = **把该表其它行全删掉**。
所以每个用例必须把该表**全部**既有行都放进 `rows`（未改动的行 `cells: {}`）。
建议在该文件里加一个助手，避免 15 个用例各写一遍：

```python
def _sheet_payload(cm_sheet, changes):
    """把一张表的 coord_map 变成"全部行都在、只有 changes 指定的行带改动"的载荷。

    changes: {record_id: {"E": 9}}；不在 changes 里的行原样提交（cells 为空）。
    预填显示行（record_id 为 None）不在 baseline 里、也不提交 —— 没碰就不落库（spec §5.4）。
    """
    rows, baseline = [], []
    for entry in cm_sheet.values():
        rid = entry.get("record_id")
        if rid is None:
            continue
        baseline.append(rid)
        rows.append({"record_id": rid, "cells": dict(changes.get(rid, {}))})
    return {"baseline": sorted(baseline), "rows": rows}
```

- [ ] **Step 2: 逐条核对 15 个用例的断言仍然成立**

保持这些断言不变（它们是三条架构底线，与载荷形状无关）：重新 `GET /preview` 看得到新值、
下载的 xlsx 同一格是新值、越权坐标整批拒绝且 **DB 逐字段指纹未变**、D1-b（表四主材 L 列
`电路`、表四设备 L 列 bool 不被渲染值覆盖）。

其中"越权坐标"用例改成越权**列**：`cells: {"H": 1}`（公式列）与 `{"Z": 1}`（矩阵外），
断言 `rejected[].reason` 为 `formula_column` / `not_editable`。

- [ ] **Step 3: `test_preview_edit.py` 的 21 条用例**

`validate_and_plan(changes, coord_map, db_rows_by_sheet=...)` 已由 `plan_commit(sheets, db_rows_by_sheet=...)`
取代。逐条映射：

| 旧断言 | 新对应 |
|---|---|
`unknown_sheet` / `unknown_row` | `unknown_sheet` / `unknown_record`（新契约按 record_id 定位，没有"行号越权"这一说） |
`formula_column` / `not_editable` | 同码，输入从 `{row, col}` 变成 `{cells: {col: v}}` |
`invalid_value` / `text_too_long` | 同码 |
`prefill_row` | **删除**（预填行在新契约里就是普通新行，见 spec §5.4） |
`coord_map_missing` | **删除**（新契约不依赖 coord_map） |
`unknown_record` | 同码（含义变为"提交的 record_id 不属于该表"） |
`does_not_mutate_shared_cols` | **保留**（`EDITABLE_COLS` 仍是同一份对象） |

- [ ] **Step 4: 跑测试**

Run: `./.venv/bin/python -m pytest tests/ -q`
Expected: **全绿**。基线 281 − 删除的旧用例数 + 新增用例数；把这个数字**如实写进提交信息**（不要预测，跑完再填）。

- [ ] **Step 5: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/backend/tests/test_preview_save.py quota/backend/tests/test_preview_edit.py
git commit -m "test(preview): 存量保存用例迁移到按行提交的新载荷"
```

> ⚠️ **实施订正（本段与落地不符，三处）**：① `applied` 口径 = **本次提交的行数之和**（`len(payload_rows)` 累加，非"改动格数"）；
> ② 响应**无** `prefill_materialized` 字段；③ 保存走整表重建，该表既有行的 `record_id` **全部改变**，不保持原值。

---

## Task 7: 全量回归 + 文档收尾

**Files:**
- Modify: `docs/superpowers/specs/2026-09-15-preview-row-editing-design.md`（§12 标注 D2/D8 被取代）
- Modify: `docs/superpowers/plans/2026-10-12-preview-local-first-editing-backend.md`（本文件的落地记录）

- [ ] **Step 1: 全量测试 + 反证测试**

Run: `./.venv/bin/python -m pytest tests/ -q`
Expected: 全绿（记录条数）

对**本计划新增的每一类断言**做一次反证（项目约定）：把被测实现临时改成错误版本，
用例必须 FAILED，然后 `git diff -q` 校验还原。

优先做三条：
1. 把 `replace_materials` 的 `await db.flush()` 后面加回 `await db.commit()` → `test_bulk_replace_no_commit` 必须 FAILED
2. 把 `plan_commit` 里 baseline 比对那行注释掉 → `test_baseline_mismatch_is_rejected` 必须 FAILED
3. 把 `order_plans` 里主材的 `sorted` 去掉 → 段排序用例必须 FAILED

- [ ] **Step 2: 标注前置 spec 的被取代项**

在 `docs/superpowers/specs/2026-09-15-preview-row-editing-design.md` 头部加一行：

```markdown
> ⚠️ **部分被取代（2026-10-12）**：§12 的 **D2**（行操作服务端执行 + 整体重建）与 **D8**
> （脏数据时行操作前端拦截）已被 `specs/2026-10-12-preview-local-first-editing-design.md` 取代；
> §6.1 的 `/preview/rows` 端点契约已删除。其余内容（坐标台账、段/块语义、模板容量等）仍然有效。
```

- [ ] **Step 3: 写落地记录**

在**本文件**末尾追加：

```markdown
---

## 落地记录

| 项 | 实测 |
|---|---|
Task 1 | 真实数据：`pytest` 基线 281 → ?
Task 2/3 | 纯函数用例 ?
Task 4 | 端点用例 ?
Task 5/6 | 删除 ? 条 / 迁移 ? 条，最终总数 ?
反证测试 | 3 条（? 全部按要求 FAILED）
与计划的偏差 | ?
未验证项 | ?
```

⚠️ 只写**跑出来的数字**，不写预期值。

- [ ] **Step 4: 提交**

```bash
cd /home/clawhelper/telechat-latest
git add quota/docs/superpowers/specs/2026-09-15-preview-row-editing-design.md \
        quota/docs/superpowers/plans/2026-10-12-preview-local-first-editing-backend.md
git commit -m "docs(plan): 计划 1 落地记录 + 前置 spec 标注被取代项"
```

---

## 完成后交给计划 2 的东西（交接清单）

| 交接项 | 内容 |
|---|---|
新载荷契约 | `POST /sessions/{id}/preview/save` 收 `{sheets: {表名: {baseline, rows:[{record_id, cells, quota_no?, work_item?, attr?}]}}}`，响应同 `GET /preview` + `applied` |
错误码表 | `malformed_payload` / `unknown_sheet` / `stale_snapshot` / `unknown_record` / `duplicate_record` / `formula_column` / `not_editable` / `invalid_value` / `text_too_long` / `missing_quota_no` / `quota_not_found` / `missing_work_item` / `workload_unresolved` / `missing_supply_type` / `unknown_category`（**前端要把这些翻成中文并在 `rowOps.js` 的 `ERR_TEXT` 里登记**） |
`rejected[]` 的形状 | 既有行按 `record_id` 报；新行按 `row_index`（提交的 `rows` 下标，0 基）报 |
已删除的接口 | `POST /preview/rows`（旧的行操作即时写库）与它的一切错误码（`missing_record_id` / `bad_direction` / `bad_op` / `missing_segment` / `unknown_record` 的旧含义） |

### 残留引用清单（删端点后仍指向旧契约的位置）

`POST …/preview/rows` 已删，但仓库里还有以下引用（行号以落地时仓库状态为准，已 grep 核实）。**并非全部属于计划 2**：前端/E2E 那几条属**计划 2（前端 + E2E 重写）**的范围，本计划不修，仅登记；**后端注释**两处不属计划 2，已随本次文档订正一并改掉（见下方第二张表）。

前端 / E2E（属计划 2 范围）：

| 文件:行 | 残留引用 |
|---|---|
| `frontend/src/lib/api/preview.js:28-29` | `rowOp()` 仍 `POST /agent/sessions/${sessionId}/preview/rows` |
| `frontend/src/components/BudgetWorkbook.jsx:686` | `handleRowOp`（`:675`）里 `await rowOp(sessionId, body)` 调用点（`:36` 亦 import 了 `rowOp`，`:41` import 了 `rowOps`） |
| `frontend/src/lib/preview/rowOps.js:45-52` | `ERR_TEXT` 仍按**旧错误码词汇表**登记：`missing_record_id`(:47) / `missing_segment`(:49) / `bad_direction`(:50) / `bad_op`(:51) |
| `frontend/src/components/PreviewRowToolbar.jsx:91,99,107` | 仍按旧契约产出 `{op:'delete'\|'move', record_id, direction}` 载荷 |
| `frontend/src/lib/preview/rowOps.js:16` | `ROW_OP_SHEETS` 注释称"必须与后端 `_preview_rows_by_sheet` 的键逐字一致（agent.py:731-737）" —— 该函数与 `agent.py` 那段均已删 |
| `frontend/src/components/BudgetWorkbook.jsx:666` | `handleRowOp` docstring 称 `PreviewRowRequest.sheet` 必填 —— 该类已删 |
| `e2e/helpers.py:129,137` | `insert_row_via_api` 仍 `POST …/preview/rows`（**删端点后会 404**） |
| `e2e/helpers.py:143-144` | `delete_row_via_api` 同上 |
| `e2e/test_row_ops.py:15,96,121` | 导入并调用 `insert_row_via_api` |

后端注释（**不属计划 2**，本次文档订正已改）：

| 文件:行 | 残留引用 | 处置 |
|---|---|---|
| `backend/app/api/integration_workload.py:334` | `resolve_workload_entry` docstring 称与 `agent.py::_resolve_workload_or_400` 共用它 —— 该函数已搬进 `preview_helpers.py` | 改为指向 `preview_helpers._resolve_workload_or_400` |
| `backend/app/api/preview_helpers.py:306` | `_resolve_workload_or_400` 注释称 `PreviewRowRequest` 没有 `item_name` 可消歧 —— 该类已删 | 改为"新的 `resolve` 载荷没有 `item_name` 可消歧" |

---

## 落地记录

> ⚠️ 本节数字全部是**实测**（跑出来的），未验证的明确标注。**Task 1–6 的 passed/errors 由 Task 7 用临时 `git worktree` 在各自 tip commit 上重跑得到**（分支 tip 即 Task 6 tip，无法在当前工作树回到中间态）；worktree 需软链未纳入版本控制的 `app/agent/hermes` 子模块目录方可收集。

### 各 Task 实测

| Task | tip commit | `pytest tests/ -q` 实测 |
|---|---|---|
| 1（四个 `replace_*` 抽出） | `15fecf1` | **282 passed, 0 error** |
| 2（`preview_commit` 校验层） | `12904df` | **305 passed, 0 error** |
| 3（段/块排序 + 设备大类推断） | `72ee700` | **316 passed, 0 error** |
| 4（新保存端点） | `1d2e175` | **318 passed, 21 error** |
| 5（旧端点退场 + 存量用例处置） | `4e51eb2` | **269 passed, 21 error** |
| 6（存量用例迁移到新载荷） | `5eb4c70` | **284 passed, 0 error** |
| 7（本次收尾） | 见提交 | **283 passed, 0 error** |

Task 4/5 的 21 个 error **全部落在 `tests/test_preview_save.py`**（`KeyError: 'coord_map'`）：该文件此时仍用**旧载荷** `{"changes": [...]}` 打新端点，端点按新契约判 `malformed_payload` → 响应无 `coord_map`。Task 6（`5eb4c70`）迁到 `{"sheets": ...}` 后归零 —— 即**分支在 Task 4→5 区间是红的**，与"每个 Task 全绿"的常规约定不符（如实记录，非本次回归）。

### 反证测试（本项目约定：每类断言至少一次）

| # | 注入 | 结果 |
|---|---|---|
| ① | `budget_materials.replace_materials` 的 `await db.flush()` 后加回 `await db.commit()` | `tests/test_bulk_replace_no_commit.py::test_replace_functions_do_not_commit` **FAILED**（`assert 2 == 1`，消息"replace_materials 不许自己 commit"） |
| ② | `preview_commit.plan_commit` 的 `if set(baseline) != db_ids:` 改成 `if False and ...` | `test_preview_commit.py::test_baseline_mismatch_is_rejected` **FAILED**（`DID NOT RAISE CommitRejected`），连带 `test_baseline_db_extra_row_reports_library_side_detail` **FAILED** |
| ③ | `order_plans` 里表四主材的 `sorted(...)` 改成 `list(rows)` | 3 条段排序用例 **FAILED**：`test_material_rows_are_grouped_by_segment_keeping_submission_order`、`test_material_segment_follows_the_edited_supply_type`、`test_material_self_purchase_falls_into_first_segment` |

三处还原后 `git diff --stat` 对 `budget_materials.py` / `preview_commit.py` **均为空**（完全还原），全量回到 **283 passed, 0 error**。

### 与计划的偏差（实施者修正计划之处，逐条）

（含本次 Task 7 新发现；证据列为提交 SHA 或实测。）

1. Task 1：计划示例**漏抄** `replace_entries` 里已有的契约与历史坑注释 → `e5f01e2` 恢复。
2. Task 1：计划未含"四个 `replace_*` 补事务边界理由 / 元素类型"与"测试注明共享库的隔离依赖" → `15fecf1`。
3. Task 2：计划未要求拒绝 **bool 与混合类型 baseline**、也未提**畸形 attr** → `12904df` 补上（否则在 `sorted` 比较里抛 `TypeError` 冒成 500）。
4. Task 2/5：计划 Task 5 Step 7 称"更干净的（`_to_iso`）抽小工具模块**留待 Task 7**"—— 本次 Task 7 **未**合并（两份语义不等价；合并会把 agent 重依赖栈拖进预览端点）⇒ 仍为偏差（**未做**）。
5. Task 3：设备大类推断的冗余三元简化、段/块排序 **4 处覆盖缺口**补齐 → `72ee700`（计划未列）。
6. Task 4：计划未提 `_rejected_entry` 必须**容忍畸形 detail**（否则 500）→ `1d2e175`。
7. Task 4：计划未提"原子性：逐表 commit 必须被提交计数断言抓到" → `3ca89bc`。
8. Task 4：`row_index` 注释失实被修正（"提交序下标"） → `3ca89bc`。
9. Task 5：计划预期 `test_preview_rows.py`（22 例）"保留/改写分段排序断言" → 实际该文件随 `plan_row_op` 退场**整体删除**（`git rm`）。
10. Task 5：`d618069` 补回"被删用例丢失的 4 条回归保护"（计划未列）。
11. Task 5/6：多处用例 docstring 失实被订正 → `4e51eb2`。
12. Task 1（反证时新发现）：计划点名的用例 `test_bulk_replace_no_commit` **不存在**；实际是 `tests/test_bulk_replace_no_commit.py::test_replace_functions_do_not_commit`。
13. Task 6：计划给的 `save(sheets, ...)` 与新增 `_sheet_payload` 助手为实施者改写/新增；旧断言按"整表行清单"语义逐条重写。
14. Task 7（本次）：计划 Task 7 Step 4 的 `git add` 只列两个 `.md`；实际提交还含后端代码改动（见提交）。
15. Task 7（本次）：残留清单/交接文档称前端 `preview.js` 的 `POST …/preview/rows` 在 `28-29` 行（任务简报另称"第 30 行"）—— 实测 `rowOp` 声明在 **28 行**、POST 在 **29 行**，`28-29` 本就不误 ⇒ **未改**。
16. Task 7（本次）：死代码处置见下节（较计划"Task 7 收尾项"扩围：删 `sheet_for_db_table`/`DB_TABLE_BY_SHEET`/`_normalize_row`/`validate_and_plan`/`preview_rows.py`/未用导入）。
17. Task 4（终审收口补录）：`resolved` 映射键从计划的 `(sheet, idx)` **下标**（见本文件 Task 4 示例 `resolved[(sheet, idx)] = fields`）改为 `id(row_plan)` **对象身份**。为什么：`plan_commit` 的 `order_plans` 会重排行 list（表四主材按供货类型分段、表四设备按大类分块），重排后下标不再等于提交序位置，用下标作键会**错配**（把某行的解析字段安到另一行上）；而 `order_plans` 只重排 list、**共享同一批 `row_plan` dict 对象**，故对象身份在重排后不变。守着它的白盒用例：`tests/test_preview_commit.py::test_order_plans_reorders_lists_but_keeps_the_same_row_plan_objects`（前提"重排共享同一批对象"）+ `tests/test_preview_commit_api.py::test_build_sheet_rows_resolves_by_row_identity_not_position`（契约"按身份取解析结果"）。

### 死代码处置（含"不该删"的判断）

| 符号 / 文件 | 处置 | grep 证据 | 理由 |
|---|---|---|---|
| `preview_edit.validate_and_plan` | **删** | 生产零引用，仅旧文档提及 | 已被 `preview_commit.plan_commit` 取代 |
| `preview_edit._normalize_row` | **删** | 仅被 `validate_and_plan` 调用 | 随同一契约退场 |
| `preview_edit.sheet_for_db_table` | **删** | 生产零引用；仅 `test_preview_edit.py` 用 | 映射的 DB 表名生产已无人用 |
| `preview_edit.DB_TABLE_BY_SHEET` | **删** | 仅被 `sheet_for_db_table` 用 | 同上 |
| `test_preview_edit.py::test_sheet_for_db_table_known_and_unknown` | **删** | 只测上面的死函数 | 映射本身已无消费方，无替代断言可留 |
| `app/services/preview_rows.py` | **删（整文件）** | **零 importer、零测试** | 逻辑随旧 `/preview/rows` 端点退场 |
| `app/api/agent.py:33` `initial_classify` 导入 | **删** | 该文件内零使用；无 `from app.api.agent import …` | 未使用导入（非本次引入） |
| `preview_edit.EDITABLE_COLS` / `FORMULA_COLS` / `_convert_value` / `_InvalidValue` | **留** | 被 `preview_commit.py:15-20` 导入 | 活跃依赖 |
| `preview_edit.BUDGET_TYPE_BY_SHEET` | **留** | 被 `preview_helpers.py:102,164,214,219` 用 | 活跃依赖 |
| `preview_edit.TEXT_MAX_LEN` | **留** | 被 `_to_text` 与 `tests/test_preview_save.py:49` 用 | 活跃依赖 |
| `preview_edit._to_bool_zh` / `_to_number` / `_to_text` / `NUMERIC_FIELDS` / `BOOL_FIELD_ZH` | **留** | 只被 `_convert_value` 用（该函数活跃） | 值域转换的实现细节，不能删 |

配套：`preview_edit.py` 模块 docstring 同步改为描述"剩余内容"（原 docstring 正是描述被删的 `validate_and_plan`，留着即悬空引用）；`tests/test_preview_commit.py:81` 注释原引 `preview_edit._normalize_row`，随删除改为不点名该符号（各一行）。

### 已知偏差 / 观察（owner 知情）

1. **新保存路径下落库的新细表行 `total_days` 恒为 0**（数量 × 单位工日非 0）。机制：`preview_helpers.resolve_new_row` 对"集成工作量细表"只回 `{work_item, attr, unit, unit_days}`；`integration_workload.WORKLOAD_COLS`（`{C:device_name,…,H:unit_days}`）**没有合计列**，载荷传不了；`preview_helpers.py:265` 用 `total_days=fields.get("total_days", 0)` 建行 ⇒ 恒 0。渲染侧合计是**公式列**、writer 不读该字段（`budget_workbook.py:230` 把它塞进 rows dict，但 writer 只写 G/H），故**暂无用户可见后果**；**是否有下游依赖 —— 未验证**。
2. **D1-b 的 `"" → "其他"` 归一：沿袭既有行为、非本次回归**（实测核实）。证据：`preview_helpers.py:113` 的 `material_category=r.material_category or "其他"` 与计划实施前 `agent.py:770`（`434bf21`）**逐字相同**；`tests/test_preview_save.py` 的 `assert d["m2_material_category"] == "其他"` 及其注释与 `434bf21` 版**逐字相同**（`git diff 434bf21 HEAD -- …/test_preview_save.py` 对该断言**无差异行**）。与 spec §5.2/A.3 字面"未改动的字段回写后 DB 原值不变"有出入 ⇒ **需 owner 接受或另立任务修正**。

### 未验证项

- Task 1–6"当时"的 passed/errors 系 Task 7 用临时 worktree **复现**，非实施者当时的原始记录（各提交 message 未记数字）。
- 细表新行 `total_days` **是否有下游依赖** —— 未验证。
- "每类断言至少一次"的反证**未穷尽**：只做了计划指定的 3 条及其连带用例。
- 残留引用清单里**前端 / E2E** 那几条（属计划 2 范围）未验证、未修。
- `_to_iso` 两份**未合并**（见偏差 #4）。
