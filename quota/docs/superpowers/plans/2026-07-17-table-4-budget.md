# 表四主材 / 表四设备 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 quota 项目中新增表四主材和表四设备两张预算 sheet，复用表三甲/丙的「DB 单真源 + AntD 可编辑 + 公式保留下载」架构。

**Architecture:** 同一 agent tool `quota_generate_budget` 在生成表三甲/丙的同一调用里，额外生成两个 sheet（表四主材 + 表四设备），并把 `session.materials_raw` / `session.equipment_confirmed` 自动批量写入两张新 DB 表（`BudgetMaterialEntry` / `BudgetEquipmentEntry`，单价留空）。前端 `BudgetEditorPage` 新增两段可编辑表格组件，用户填单价 / 改附加费百分比 → bulk-upsert → 下载时重新生成 xlsx。

**Tech Stack:** FastAPI + SQLAlchemy async + aiosqlite · openpyxl · React 19 + Ant Design 6 + Vite 8

## Global Constraints

- **后端 Python 3.10+**，类型注解兼容 Pydantic v2
- **数据库**：SQLite (aiosqlite) — 任何新列必须用 `ALTER TABLE ... ADD COLUMN`，nullable + 默认值兼容旧库
- **前端**：React 函数组件 + hooks，无 Class 组件
- **AntD 列宽**：用百分比字符串（`'10%'`），加 `tableLayout="fixed"` + `scroll.x` 防止错位
- **公式列写入**：用 `cell.value = "=E7*F7"` 字符串形式写入；`openpyxl` 不解析为公式但 Excel/WPS 打开会自动识别
- **路由前缀**：所有新 API 用 `/api/agent/...` 前缀，仿 `budget_entries.py`
- **命名约定**：`material_*`（主材字段）/ `equipment_*`（设备字段），避免与 `BudgetEntry` 已有的 `machine_*` 混淆
- **不允许破坏现有功能**：表三甲/丙生成、预览、下载路径必须保持完全向后兼容
- **DB 单真源**：所有持久化数据走 SQLAlchemy ORM + `async_session`，禁止在内存里维护权威副本
- **frequent commits**：每个 task 结束单独 `git commit`
- **不写 placeholder**：所有代码块必须是最终可粘贴运行的内容

## File Structure

| 文件 | 状态 | 职责 |
|------|------|------|
| `backend/app/models/__init__.py` | 改 | 加 `BudgetMaterialEntry` + `BudgetEquipmentEntry` 模型 |
| `backend/app/agent/models.py` | 改 | `AgentSession` 加 `equipment_budget_config` JSON 列 |
| `backend/app/database.py` | 改 | 迁移：新表 2 个、新列 1 个 |
| `backend/app/api/budget_materials.py` | 新建 | 主材 CRUD（list/patch/post/delete/bulk-upsert） |
| `backend/app/api/budget_equipment.py` | 新建 | 设备 CRUD |
| `backend/app/api/equipment_config.py` | 新建 | 附加费百分比读写 |
| `backend/app/main.py` | 改 | 注册 3 个 router |
| `backend/app/scripts/generate_budget.py` | 改 | 新增 `write_table_4_material()` + `write_table_4_equipment()` |
| `backend/app/agent/hermes/tools/quota/quota_budget.py` | 改 | `_generate_budget()` 末尾调 2 个新 `_xlsx_to_*_entries` |
| `backend/app/api/agent.py` | 改 | `/download` 端点重写 xlsx 4 sheet |
| `frontend/src/lib/api/table4.js` | 新建 | 前端 API helpers（materials/equipment/config） |
| `frontend/src/components/EditableMaterialTable.jsx` | 新建 | 主材编辑表 |
| `frontend/src/components/EditableEquipmentTable.jsx` | 新建 | 设备编辑表 + 附加费配置 |
| `frontend/src/pages/BudgetEditorPage.jsx` | 改 | 集成 4 段表格 |

---

## Task 1: 数据模型 — 新增 BudgetMaterialEntry / BudgetEquipmentEntry

**Files:**
- Modify: `backend/app/models/__init__.py`（追加到 BudgetEntry 之后）

**Interfaces:**
- Consumes: 现有 `Base`、`AgentSession` 外键引用
- Produces:
  - `BudgetMaterialEntry`（表名 `budget_material_entries`）
  - `BudgetEquipmentEntry`（表名 `budget_equipment_entries`）

- [ ] **Step 1: 打开 `backend/app/models/__init__.py`，在 `BudgetEntry` 类定义之后追加**

```python
class BudgetMaterialEntry(Base):
    """预算主材（表四甲）

    字段映射到 xlsx 表四主材列：
    - material_name   → B 器材名称
    - material_spec   → C 规格程式
    - unit            → D 单位
    - quantity        → E 数量
    - unit_price      → F 单价(元)除税价（用户填）
    - 公式列 G/H/I 在 xlsx 中由 openpyxl 写入字符串 "=E*F" 等，不进 DB
    - supply_type     → K 供货类型（甲供材料/乙供材料/自购）
    - material_category → L 主材类型（光缆/电路/塑料/木材/水泥/其他）
    - remark          → J 备注
    """
    __tablename__ = "budget_material_entries"

    id = Column(Integer, primary_key=True, index=True)
    agent_session_id = Column(Integer, ForeignKey("agent_sessions.id"), nullable=True, index=True)
    material_name = Column(String(512), nullable=False)
    material_spec = Column(String(512), default="", nullable=False)
    unit = Column(String(32), default="", nullable=False)
    quantity = Column(Float, default=0)
    unit_price = Column(Float, default=0)
    supply_type = Column(String(16), default="甲供材料")
    material_category = Column(String(16), default="其他")
    remark = Column(String(512), default="")
    sort_order = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class BudgetEquipmentEntry(Base):
    """预算设备（表四乙）

    字段映射到 xlsx 表四设备列：
    - equipment_name  → B 器材名称
    - equipment_spec  → C 规格程式
    - unit            → D 单位
    - quantity        → E 数量
    - unit_price      → F 单价(元)除税价（用户填）
    - material_code   → K 物料代码
    - needs_installation → L 是否需要安装
    """
    __tablename__ = "budget_equipment_entries"

    id = Column(Integer, primary_key=True, index=True)
    agent_session_id = Column(Integer, ForeignKey("agent_sessions.id"), nullable=True, index=True)
    equipment_name = Column(String(512), nullable=False)
    equipment_spec = Column(String(512), default="", nullable=False)
    unit = Column(String(32), default="", nullable=False)
    quantity = Column(Float, default=0)
    unit_price = Column(Float, default=0)
    material_code = Column(String(64), default="")
    needs_installation = Column(Boolean, default=True)
    category_group = Column(String(16), default="")
    remark = Column(String(512), default="")
    sort_order = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
```

- [ ] **Step 2: 验证 SQLAlchemy 模型无语法错误**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "from app.models import BudgetMaterialEntry, BudgetEquipmentEntry; print(BudgetMaterialEntry.__tablename__, BudgetEquipmentEntry.__tablename__)"
```
Expected: `budget_material_entries budget_equipment_entries`

- [ ] **Step 3: Commit**

```bash
git add backend/app/models/__init__.py
git commit -m "feat(model): add BudgetMaterialEntry + BudgetEquipmentEntry"
```

---

## Task 2: AgentSession 加 equipment_budget_config JSON 列

**Files:**
- Modify: `backend/app/agent/models.py:13-38`

**Interfaces:**
- Consumes: 现有 `AgentSession`
- Produces: 新列 `equipment_budget_config` (JSON, default `{"logistics_rate": 0.0517, "warehouse_rate": 0.0364, "delivery_rate": 0.0263}`)

- [ ] **Step 1: 在 `equipment_confirmed` 列后追加**

打开 `backend/app/agent/models.py`，在第 28 行（`materials_confirmed = Column(...)`）之后插入：

```python
    equipment_budget_config = Column(JSON, default=dict)  # 表四设备 3 个附加费百分比
        # 默认值: {"logistics_rate": 0.0517, "warehouse_rate": 0.0364, "delivery_rate": 0.0263}
```

- [ ] **Step 2: 验证模型导入不报错**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "from app.agent.models import AgentSession; print(hasattr(AgentSession, 'equipment_budget_config'))"
```
Expected: `True`

- [ ] **Step 3: Commit**

```bash
git add backend/app/agent/models.py
git commit -m "feat(model): AgentSession.equipment_budget_config (3 个附加费百分比)"
```

---

## Task 3: 数据库迁移 — 建新表 + 加新列

**Files:**
- Modify: `backend/app/database.py:22-132`

**Interfaces:**
- Consumes: 已有的 `_migrate(conn)` 函数
- Produces:
  - 自动 `CREATE TABLE IF NOT EXISTS budget_material_entries` (SQLAlchemy metadata 已会创建，但 SQLite ALTER 仍需手动兼容)
  - 显式 `CREATE TABLE IF NOT EXISTS budget_equipment_entries`
  - 给 `agent_sessions` 表 `ALTER TABLE ADD COLUMN equipment_budget_config`

- [ ] **Step 1: 在 `_migrate()` 函数内找到 `if "agent_sessions" in tables:` 块，在 `materials_confirmed` 添加之后插入**

打开 `backend/app/database.py`，找到这一段（在 `if "agent_sessions" in tables:` 块里、`if "materials_confirmed" not in cols:` 之后）：

```python
                if "materials_confirmed" not in cols:
                    conn.execute(text(
                        "ALTER TABLE agent_sessions ADD COLUMN materials_confirmed TEXT DEFAULT '[]'"
                    ))
```

在它后面插入：

```python
                if "equipment_budget_config" not in cols:
                    conn.execute(text(
                        "ALTER TABLE agent_sessions ADD COLUMN equipment_budget_config TEXT DEFAULT '{}'"
                    ))
```

- [ ] **Step 2: 在 `_migrate()` 函数最后（`await conn.run_sync(_migrate)` 之前）追加新表创建逻辑**

在 `await conn.run_sync(_migrate)` 调用前的位置（即 `_migrate` 函数体最后）追加：

```python
            # ── 表四：主材表 ──
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS budget_material_entries ("
                "id INTEGER PRIMARY KEY,"
                "agent_session_id INTEGER REFERENCES agent_sessions(id),"
                "material_name VARCHAR(512) NOT NULL,"
                "material_spec VARCHAR(512) DEFAULT '',"
                "unit VARCHAR(32) DEFAULT '',"
                "quantity FLOAT DEFAULT 0,"
                "unit_price FLOAT DEFAULT 0,"
                "supply_type VARCHAR(16) DEFAULT '甲供材料',"
                "material_category VARCHAR(16) DEFAULT '其他',"
                "remark VARCHAR(512) DEFAULT '',"
                "sort_order INTEGER DEFAULT 0,"
                "created_at TIMESTAMP"
                ")"
            ))
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_budget_material_entries_agent_session_id "
                "ON budget_material_entries (agent_session_id)"
            ))

            # ── 表四：设备表 ──
            conn.execute(text(
                "CREATE TABLE IF NOT EXISTS budget_equipment_entries ("
                "id INTEGER PRIMARY KEY,"
                "agent_session_id INTEGER REFERENCES agent_sessions(id),"
                "equipment_name VARCHAR(512) NOT NULL,"
                "equipment_spec VARCHAR(512) DEFAULT '',"
                "unit VARCHAR(32) DEFAULT '',"
                "quantity FLOAT DEFAULT 0,"
                "unit_price FLOAT DEFAULT 0,"
                "material_code VARCHAR(64) DEFAULT '',"
                "needs_installation BOOLEAN DEFAULT 1,"
                "category_group VARCHAR(16) DEFAULT '',"
                "remark VARCHAR(512) DEFAULT '',"
                "sort_order INTEGER DEFAULT 0,"
                "created_at TIMESTAMP"
                ")"
            ))
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_budget_equipment_entries_agent_session_id "
                "ON budget_equipment_entries (agent_session_id)"
            ))
```

- [ ] **Step 3: 重启后端触发迁移**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "
import asyncio
from app.database import init_db
asyncio.run(init_db())
print('migrated OK')
"
```
Expected: `migrated OK`

- [ ] **Step 4: 验证 SQLite 实际表结构**

```bash
sqlite3 /home/clawhelper/telechat-latest/quota/data/quota.db ".schema budget_material_entries" 2>&1 | head -20
```
Expected: 输出含 `budget_material_entries` 的 CREATE TABLE 语句

```bash
sqlite3 /home/clawhelper/telechat-latest/quota/data/quota.db ".schema budget_equipment_entries" 2>&1 | head -20
```
Expected: 输出含 `budget_equipment_entries` 的 CREATE TABLE 语句

```bash
sqlite3 /home/clawhelper/telechat-latest/quota/data/quota.db "PRAGMA table_info(agent_sessions);" 2>&1 | grep equipment_budget_config
```
Expected: `30|equipment_budget_config|TEXT|0||0`（或类似含列名的输出）

- [ ] **Step 5: Commit**

```bash
git add backend/app/database.py
git commit -m "feat(db): migrate budget_material_entries + budget_equipment_entries + equipment_budget_config"
```

---

## Task 4: 主材 CRUD API

**Files:**
- Create: `backend/app/api/budget_materials.py`
- Reference: `backend/app/api/budget_entries.py`（同款模式，可整段照搬并改字段名）

**Interfaces:**
- 端点（与 budget_entries 镜像）：
  - `GET    /api/agent/budget-materials/by-session/{session_id}`
  - `POST   /api/agent/budget-materials/by-session/{session_id}`
  - `PATCH  /api/agent/budget-materials/{entry_id}`
  - `DELETE /api/agent/budget-materials/{entry_id}`
  - `POST   /api/agent/budget-materials/by-session/{session_id}/bulk-upsert`

- [ ] **Step 1: 创建文件，写入完整代码**

创建 `backend/app/api/budget_materials.py`：

```python
"""
预算主材（表四甲）CRUD API — DB 单真源

设计要点：
- DB 单真源（BudgetMaterialEntry 表）
- 按 agent_session_id 隔离
- 支持单条 PATCH + 全量覆盖（bulk-upsert，给编辑器整表保存用）
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import User
from app.services.auth import get_current_user
from app.models import BudgetMaterialEntry

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/agent/budget-materials", tags=["Agent 预算主材"])


# ──────────────────────
# Schemas
# ──────────────────────
class BudgetMaterialOut(BaseModel):
    id: int
    agent_session_id: int
    material_name: str
    material_spec: str
    unit: str
    quantity: float
    unit_price: float
    supply_type: str
    material_category: str
    remark: str
    sort_order: int


class BudgetMaterialPatch(BaseModel):
    """单条修改 — 字段全部 optional"""
    material_name: Optional[str] = None
    material_spec: Optional[str] = None
    unit: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    supply_type: Optional[str] = None
    material_category: Optional[str] = None
    remark: Optional[str] = None
    sort_order: Optional[int] = None


class BudgetMaterialCreate(BaseModel):
    """新增条目"""
    material_name: str
    material_spec: str = ""
    unit: str = ""
    quantity: float = 0
    unit_price: float = 0
    supply_type: str = "甲供材料"
    material_category: str = "其他"
    remark: str = ""


class BudgetMaterialBulkItem(BaseModel):
    """批量覆盖的条目"""
    material_name: str
    material_spec: str = ""
    unit: str = ""
    quantity: float = 0
    unit_price: float = 0
    supply_type: str = "甲供材料"
    material_category: str = "其他"
    remark: str = ""
    sort_order: int = 0


class BulkUpsertRequest(BaseModel):
    """整张表覆盖"""
    entries: list[BudgetMaterialBulkItem]


# ──────────────────────
# Helpers
# ──────────────────────
def _to_out(row: BudgetMaterialEntry) -> BudgetMaterialOut:
    return BudgetMaterialOut(
        id=row.id,
        agent_session_id=row.agent_session_id or 0,
        material_name=row.material_name,
        material_spec=row.material_spec or "",
        unit=row.unit or "",
        quantity=row.quantity or 0,
        unit_price=row.unit_price or 0,
        supply_type=row.supply_type or "甲供材料",
        material_category=row.material_category or "其他",
        remark=row.remark or "",
        sort_order=row.sort_order or 0,
    )


async def _verify_session(session_id: int, user_id: int, db: AsyncSession) -> int:
    from app.agent.models import AgentSession
    row = (await db.execute(
        select(AgentSession.id).where(
            AgentSession.id == session_id,
            AgentSession.user_id == user_id,
        )
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "会话不存在")
    return user_id


# ──────────────────────
# 列表
# ──────────────────────
@router.get("/by-session/{session_id}", response_model=list[BudgetMaterialOut])
async def list_materials(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """列出某 agent session 的所有主材（按 sort_order 排序）"""
    await _verify_session(session_id, user.id, db)

    q = select(BudgetMaterialEntry).where(
        BudgetMaterialEntry.agent_session_id == session_id
    ).order_by(BudgetMaterialEntry.sort_order, BudgetMaterialEntry.id)
    rows = (await db.execute(q)).scalars().all()
    return [_to_out(r) for r in rows]


# ──────────────────────
# 单条 PATCH
# ──────────────────────
@router.patch("/{entry_id}", response_model=BudgetMaterialOut)
async def patch_material(
    entry_id: int,
    req: BudgetMaterialPatch,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    row = (await db.execute(
        select(BudgetMaterialEntry).where(BudgetMaterialEntry.id == entry_id)
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "主材条目不存在")
    if row.agent_session_id:
        await _verify_session(row.agent_session_id, user.id, db)

    for field, value in req.model_dump(exclude_none=True).items():
        setattr(row, field, value)
    await db.commit()
    await db.refresh(row)
    return _to_out(row)


# ──────────────────────
# 新增
# ──────────────────────
@router.post("/by-session/{session_id}", response_model=BudgetMaterialOut)
async def create_material(
    session_id: int,
    req: BudgetMaterialCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _verify_session(session_id, user.id, db)
    row = BudgetMaterialEntry(
        agent_session_id=session_id,
        material_name=req.material_name,
        material_spec=req.material_spec,
        unit=req.unit,
        quantity=req.quantity,
        unit_price=req.unit_price,
        supply_type=req.supply_type,
        material_category=req.material_category,
        remark=req.remark,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _to_out(row)


# ──────────────────────
# 删除
# ──────────────────────
@router.delete("/{entry_id}")
async def delete_material(
    entry_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    row = (await db.execute(
        select(BudgetMaterialEntry).where(BudgetMaterialEntry.id == entry_id)
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "主材条目不存在")
    if row.agent_session_id:
        await _verify_session(row.agent_session_id, user.id, db)
    await db.delete(row)
    await db.commit()
    return {"ok": True}


# ──────────────────────
# 全量覆盖
# ──────────────────────
@router.post("/by-session/{session_id}/bulk-upsert", response_model=dict)
async def bulk_upsert_materials(
    session_id: int,
    req: BulkUpsertRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """整张表覆盖：删除该 session 下所有主材，重写为 req.entries"""
    await _verify_session(session_id, user.id, db)

    await db.execute(
        delete(BudgetMaterialEntry).where(
            BudgetMaterialEntry.agent_session_id == session_id,
        )
    )
    for i, ent in enumerate(req.entries):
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
            sort_order=ent.sort_order if ent.sort_order else i,
        )
        db.add(row)
    await db.commit()
    return {"ok": True, "count": len(req.entries)}
```

- [ ] **Step 2: 验证模块导入**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "from app.api.budget_materials import router; print(len(router.routes))"
```
Expected: 输出一个数字（≥5）

- [ ] **Step 3: Commit**

```bash
git add backend/app/api/budget_materials.py
git commit -m "feat(api): budget_materials CRUD (5 endpoints)"
```

---

## Task 5: 设备 CRUD API

**Files:**
- Create: `backend/app/api/budget_equipment.py`

**Interfaces:** 镜像 Task 4 的 5 个端点（`/api/agent/budget-equipment/...`）

- [ ] **Step 1: 创建文件，写入完整代码**

创建 `backend/app/api/budget_equipment.py`：

```python
"""
预算设备（表四乙）CRUD API — DB 单真源

设计要点：与 budget_materials 镜像，仅字段差异
"""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import User
from app.services.auth import get_current_user
from app.models import BudgetEquipmentEntry

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/agent/budget-equipment", tags=["Agent 预算设备"])


class BudgetEquipmentOut(BaseModel):
    id: int
    agent_session_id: int
    equipment_name: str
    equipment_spec: str
    unit: str
    quantity: float
    unit_price: float
    material_code: str
    needs_installation: bool
    category_group: str
    remark: str
    sort_order: int


class BudgetEquipmentPatch(BaseModel):
    equipment_name: Optional[str] = None
    equipment_spec: Optional[str] = None
    unit: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    material_code: Optional[str] = None
    needs_installation: Optional[bool] = None
    category_group: Optional[str] = None
    remark: Optional[str] = None
    sort_order: Optional[int] = None


class BudgetEquipmentCreate(BaseModel):
    equipment_name: str
    equipment_spec: str = ""
    unit: str = ""
    quantity: float = 0
    unit_price: float = 0
    material_code: str = ""
    needs_installation: bool = True
    category_group: str = ""
    remark: str = ""


class BudgetEquipmentBulkItem(BaseModel):
    equipment_name: str
    equipment_spec: str = ""
    unit: str = ""
    quantity: float = 0
    unit_price: float = 0
    material_code: str = ""
    needs_installation: bool = True
    category_group: str = ""
    remark: str = ""
    sort_order: int = 0


class BulkUpsertRequest(BaseModel):
    entries: list[BudgetEquipmentBulkItem]


def _to_out(row: BudgetEquipmentEntry) -> BudgetEquipmentOut:
    return BudgetEquipmentOut(
        id=row.id,
        agent_session_id=row.agent_session_id or 0,
        equipment_name=row.equipment_name,
        equipment_spec=row.equipment_spec or "",
        unit=row.unit or "",
        quantity=row.quantity or 0,
        unit_price=row.unit_price or 0,
        material_code=row.material_code or "",
        needs_installation=bool(row.needs_installation) if row.needs_installation is not None else True,
        category_group=row.category_group or "",
        remark=row.remark or "",
        sort_order=row.sort_order or 0,
    )


async def _verify_session(session_id: int, user_id: int, db: AsyncSession) -> int:
    from app.agent.models import AgentSession
    row = (await db.execute(
        select(AgentSession.id).where(
            AgentSession.id == session_id,
            AgentSession.user_id == user_id,
        )
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "会话不存在")
    return user_id


@router.get("/by-session/{session_id}", response_model=list[BudgetEquipmentOut])
async def list_equipment(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _verify_session(session_id, user.id, db)
    q = select(BudgetEquipmentEntry).where(
        BudgetEquipmentEntry.agent_session_id == session_id
    ).order_by(BudgetEquipmentEntry.sort_order, BudgetEquipmentEntry.id)
    rows = (await db.execute(q)).scalars().all()
    return [_to_out(r) for r in rows]


@router.patch("/{entry_id}", response_model=BudgetEquipmentOut)
async def patch_equipment(
    entry_id: int,
    req: BudgetEquipmentPatch,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    row = (await db.execute(
        select(BudgetEquipmentEntry).where(BudgetEquipmentEntry.id == entry_id)
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "设备条目不存在")
    if row.agent_session_id:
        await _verify_session(row.agent_session_id, user.id, db)
    for field, value in req.model_dump(exclude_none=True).items():
        setattr(row, field, value)
    await db.commit()
    await db.refresh(row)
    return _to_out(row)


@router.post("/by-session/{session_id}", response_model=BudgetEquipmentOut)
async def create_equipment(
    session_id: int,
    req: BudgetEquipmentCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _verify_session(session_id, user.id, db)
    row = BudgetEquipmentEntry(
        agent_session_id=session_id,
        equipment_name=req.equipment_name,
        equipment_spec=req.equipment_spec,
        unit=req.unit,
        quantity=req.quantity,
        unit_price=req.unit_price,
        material_code=req.material_code,
        needs_installation=req.needs_installation,
        category_group=req.category_group,
        remark=req.remark,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _to_out(row)


@router.delete("/{entry_id}")
async def delete_equipment(
    entry_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    row = (await db.execute(
        select(BudgetEquipmentEntry).where(BudgetEquipmentEntry.id == entry_id)
    )).scalar_one_or_none()
    if not row:
        raise HTTPException(404, "设备条目不存在")
    if row.agent_session_id:
        await _verify_session(row.agent_session_id, user.id, db)
    await db.delete(row)
    await db.commit()
    return {"ok": True}


@router.post("/by-session/{session_id}/bulk-upsert", response_model=dict)
async def bulk_upsert_equipment(
    session_id: int,
    req: BulkUpsertRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _verify_session(session_id, user.id, db)
    await db.execute(
        delete(BudgetEquipmentEntry).where(
            BudgetEquipmentEntry.agent_session_id == session_id,
        )
    )
    for i, ent in enumerate(req.entries):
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
            remark=ent.remark or "",
            sort_order=ent.sort_order if ent.sort_order else i,
        )
        db.add(row)
    await db.commit()
    return {"ok": True, "count": len(req.entries)}
```

- [ ] **Step 2: 验证模块导入**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "from app.api.budget_equipment import router; print(len(router.routes))"
```
Expected: 输出一个数字（≥5）

- [ ] **Step 3: Commit**

```bash
git add backend/app/api/budget_equipment.py
git commit -m "feat(api): budget_equipment CRUD (5 endpoints)"
```

---

## Task 6: 附加费百分比 API

**Files:**
- Create: `backend/app/api/equipment_config.py`

**Interfaces:**
- 端点：
  - `GET  /api/agent/sessions/{session_id}/equipment-budget-config`
  - `POST /api/agent/sessions/{session_id}/equipment-budget-config`

- [ ] **Step 1: 创建文件，写入完整代码**

创建 `backend/app/api/equipment_config.py`：

```python
"""
表四设备附加费百分比读写 API

存储在 AgentSession.equipment_budget_config (JSON)
默认: {"logistics_rate": 0.0517, "warehouse_rate": 0.0364, "delivery_rate": 0.0263}
"""
import json
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import User
from app.services.auth import get_current_user
from app.agent.models import AgentSession

router = APIRouter(prefix="/api/agent/sessions", tags=["Agent 附加费配置"])

DEFAULT_CONFIG = {
    "logistics_rate": 0.0517,   # 干线物流费（小计1 × 5.17%）
    "warehouse_rate": 0.0364,   # 省库仓储费（小计1 × 3.64%）
    "delivery_rate": 0.0263,    # 末端配送费（小计1 × 2.63%）
}


class EquipmentBudgetConfig(BaseModel):
    logistics_rate: float = 0.0517
    warehouse_rate: float = 0.0364
    delivery_rate: float = 0.0263


async def _verify_session(session_id: int, user_id: int, db: AsyncSession) -> AgentSession:
    sess = (await db.execute(
        select(AgentSession).where(
            AgentSession.id == session_id,
            AgentSession.user_id == user_id,
        )
    )).scalar_one_or_none()
    if not sess:
        raise HTTPException(404, "会话不存在")
    return sess


@router.get("/{session_id}/equipment-budget-config", response_model=EquipmentBudgetConfig)
async def get_config(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sess = await _verify_session(session_id, user.id, db)
    cfg = sess.equipment_budget_config or {}
    if isinstance(cfg, str):
        try:
            cfg = json.loads(cfg)
        except (ValueError, TypeError):
            cfg = {}
    return EquipmentBudgetConfig(
        logistics_rate=float(cfg.get("logistics_rate", DEFAULT_CONFIG["logistics_rate"])),
        warehouse_rate=float(cfg.get("warehouse_rate", DEFAULT_CONFIG["warehouse_rate"])),
        delivery_rate=float(cfg.get("delivery_rate", DEFAULT_CONFIG["delivery_rate"])),
    )


@router.post("/{session_id}/equipment-budget-config", response_model=EquipmentBudgetConfig)
async def set_config(
    session_id: int,
    req: EquipmentBudgetConfig,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    sess = await _verify_session(session_id, user.id, db)
    sess.equipment_budget_config = req.model_dump()
    from sqlalchemy.orm.attributes import flag_modified
    flag_modified(sess, "equipment_budget_config")
    await db.commit()
    await db.refresh(sess)
    return req
```

- [ ] **Step 2: 验证模块导入**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "from app.api.equipment_config import router; print(len(router.routes))"
```
Expected: `2`

- [ ] **Step 3: Commit**

```bash
git add backend/app/api/equipment_config.py
git commit -m "feat(api): equipment-budget-config (3 个附加费百分比读写)"
```

---

## Task 7: 注册新 router 到 FastAPI 主入口

**Files:**
- Modify: `backend/app/main.py:11,37`

- [ ] **Step 1: 在 import 块加 3 个新模块**

打开 `backend/app/main.py`，第 11 行的 import 改为：

```python
from app.api import auth, projects, quotas, mappings, agent, equipment_mappings, material_mappings, settings, budget_entries, budget_materials, budget_equipment, equipment_config
```

- [ ] **Step 2: 在 `app.include_router(budget_entries.router)` 之后追加 3 行**

第 37 行后插入：

```python
app.include_router(budget_materials.router)
app.include_router(budget_equipment.router)
app.include_router(equipment_config.router)
```

- [ ] **Step 3: 验证后端能正常启动（语法）**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "from app.main import app; print(len(app.routes))"
```
Expected: 输出一个数字（≥ 50）

- [ ] **Step 4: Commit**

```bash
git add backend/app/main.py
git commit -m "feat(main): register 3 new routers (materials/equipment/config)"
```

---

## Task 8: generate_budget.py — 表四主材 sheet writer

**Files:**
- Modify: `backend/app/scripts/generate_budget.py`（在 `generate_table_3c()` 函数定义之后追加）

**Interfaces:**
- Produces:
  - `write_table_4_material(materials: list[dict], project_name: str = "")` → 返回 `Worksheet`
  - `materials` 每项含 `{material_name, material_spec, unit, quantity, unit_price, supply_type, material_category, remark}`

- [ ] **Step 1: 在 `generate_table_3c` 函数定义结束（约 1430 行）之后追加新函数**

打开 `backend/app/scripts/generate_budget.py`，搜索 `def generate_table_3c`，找到函数结束位置（`print("  表三丙已添加到工作簿")` 那段之后）。在该函数末尾的下一个空行后追加：

```python
def write_table_4_material(wb, materials: list[dict], project_name: str = ""):
    """输出表四主材（国内主材表）sheet

    列结构（参照原模板）：
      A=序号 / B=器材名称 / C=规格程式 / D=单位 / E=数量 /
      F=单价除税价 / G=合计除税价(=E*F) / H=增值税(=G*0.13) / I=含税价(=G+H) /
      J=备注 / K=供货类型 / L=主材类型

    公式列写入字符串形式（openpyxl 不解析），Excel/WPS 打开自动识别为公式
    """
    if "表四主材" in wb.sheetnames:
        del wb["表四主材"]
    ws = wb.create_sheet("表四主材")

    _BOLD = Font(bold=True, size=11)
    _CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)

    # 标题行
    ws["A1"] = f"国内器材{project_name or ''}表（表四）甲"
    ws["A2"] = "(国内主材表)"
    ws.merge_cells("A1:L1")
    ws.merge_cells("A2:L2")

    # 表头
    headers_top = ["序号", "器材名称", "规格程式", "单位", "数量", "单价(元)", "合计(元)", "", "", "备注", "供货类型", "主材类型"]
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

    # 列宽
    widths = [6, 24, 28, 8, 8, 12, 14, 12, 12, 16, 14, 14]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    # 数据行（从第 6 行开始）
    for idx, mat in enumerate(materials or [], start=6):
        q = mat.get("quantity", 0) or 0
        p = mat.get("unit_price", 0) or 0
        ws.cell(row=idx, column=1, value=idx - 5)
        ws.cell(row=idx, column=2, value=mat.get("material_name", ""))
        ws.cell(row=idx, column=3, value=mat.get("material_spec", ""))
        ws.cell(row=idx, column=4, value=mat.get("unit", ""))
        ws.cell(row=idx, column=5, value=q)
        ws.cell(row=idx, column=6, value=p)
        # 公式列：写字符串，Excel 自动识别
        ws.cell(row=idx, column=7, value=f"=E{idx}*F{idx}")
        ws.cell(row=idx, column=8, value=f"=G{idx}*0.13")
        ws.cell(row=idx, column=9, value=f"=G{idx}+H{idx}")
        ws.cell(row=idx, column=10, value=mat.get("remark", ""))
        ws.cell(row=idx, column=11, value=mat.get("supply_type", "甲供材料"))
        ws.cell(row=idx, column=12, value=mat.get("material_category", "其他"))

    return ws
```

- [ ] **Step 2: 验证函数可调用**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "
from openpyxl import Workbook
from app.scripts.generate_budget import write_table_4_material
wb = Workbook()
ws = write_table_4_material(wb, [{'material_name':'test','material_spec':'spec','unit':'条','quantity':10,'unit_price':5}])
print('OK, sheet=', ws.title, 'rows=', ws.max_row)
"
```
Expected: `OK, sheet= 表四主材 rows= 6`

- [ ] **Step 3: Commit**

```bash
git add backend/app/scripts/generate_budget.py
git commit -m "feat(generate_budget): write_table_4_material (国内主材表)"
```

---

## Task 9: generate_budget.py — 表四设备 sheet writer（含 3 个附加费）

**Files:**
- Modify: `backend/app/scripts/generate_budget.py`（紧跟 Task 8 新代码之后）

**Interfaces:**
- Produces:
  - `write_table_4_equipment(wb, equipment: list[dict], config: dict, project_name: str = "")` → 返回 `Worksheet`
  - `equipment` 每项含 `{equipment_name, equipment_spec, unit, quantity, unit_price, material_code, needs_installation, remark}`
  - `config` 含 `{logistics_rate, warehouse_rate, delivery_rate}`

- [ ] **Step 1: 在 `write_table_4_material` 函数之后追加**

```python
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
```

- [ ] **Step 2: 验证函数可调用**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "
from openpyxl import Workbook
from app.scripts.generate_budget import write_table_4_equipment
wb = Workbook()
ws = write_table_4_equipment(wb, [{'equipment_name':'机柜','equipment_spec':'规格','unit':'个','quantity':4,'unit_price':50000}], {'logistics_rate':0.0517,'warehouse_rate':0.0364,'delivery_rate':0.0263})
print('OK, sheet=', ws.title, 'max_row=', ws.max_row)
"
```
Expected: `OK, sheet= 表四设备 max_row= 10`（6 数据行 + 1 小计 + 3 附加费 + 1 合计 = 11，但 max_row 含空行）

- [ ] **Step 3: Commit**

```bash
git add backend/app/scripts/generate_budget.py
git commit -m "feat(generate_budget): write_table_4_equipment (国内设备表 + 3 附加费)"
```

---

## Task 10: quota_budget.py — 在 `_generate_budget` 末尾反向解析两个新表

**Files:**
- Modify: `backend/app/agent/hermes/tools/quota/quota_budget.py:88-100`

**Interfaces:**
- Consumes: 已生成的 `output_dir / "预算表.xlsx"`、session.id、session.materials_raw、session.equipment_confirmed
- Produces:
  - DB 里 `BudgetMaterialEntry` 写入初始行（unit_price=0）
  - DB 里 `BudgetEquipmentEntry` 写入初始行（unit_price=0）
  - 从 `materials_raw` 推断 `material_category`

- [ ] **Step 1: 在 `_xlsx_to_budget_entries` 调用之后追加两个新调用**

打开 `backend/app/agent/hermes/tools/quota/quota_budget.py`，找到：

```python
    # ── 把 xlsx 预算数据写入 BudgetEntry 表（DB 单真源）──
    try:
        await _xlsx_to_budget_entries(
            output_dir / "预算表.xlsx",
            session_id=session.id,
            db=db,
        )
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"xlsx → BudgetEntry 导入失败: {e}")
```

在它后面追加：

```python

    # ── 表四：自动从 materials_raw / equipment_confirmed 填入 DB（用户再编辑单价）──
    try:
        await _seed_material_entries(session.materials_raw or [], session.id, db)
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"materials → BudgetMaterialEntry 导入失败: {e}")

    try:
        await _seed_equipment_entries(session.equipment_confirmed or [], session.id, db)
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"equipment → BudgetEquipmentEntry 导入失败: {e}")
```

- [ ] **Step 2: 在文件末尾 `_xlsx_to_budget_entries` 函数定义之后追加 2 个新函数**

找到 `_xlsx_to_budget_entries` 函数结束位置，在它之后追加：

```python
def _infer_material_category(type_str: str) -> str:
    """从 materials_raw.type 推断主材类型枚举"""
    s = (type_str or "").lower()
    if any(k in s for k in ["光", "缆"]) and "光纤" in s:
        return "光缆"
    if "线" in s or "电" in s or "缆" in s:
        return "电路"
    if "塑" in s or "管" in s:
        return "塑料"
    if "木" in s:
        return "木材"
    if "水泥" in s:
        return "水泥"
    return "其他"


async def _seed_material_entries(materials_raw: list, session_id: int, db):
    """从 session.materials_raw 批量插入 BudgetMaterialEntry（unit_price=0 让用户填）

    仅在 BudgetMaterialEntry 为空时插入，避免覆盖用户已编辑的数据
    """
    from sqlalchemy import select as sel
    existing = (await db.execute(
        sel(BudgetMaterialEntry).where(BudgetMaterialEntry.agent_session_id == session_id)
    )).scalars().all()
    if existing:
        return  # 已存在行 → 不覆盖

    for i, m in enumerate(materials_raw):
        mtype = m.get("type", "") if isinstance(m, dict) else ""
        row = BudgetMaterialEntry(
            agent_session_id=session_id,
            material_name=m.get("name", mtype) if isinstance(m, dict) else str(m),
            material_spec=m.get("spec", "") if isinstance(m, dict) else "",
            unit=m.get("unit", "") if isinstance(m, dict) else "",
            quantity=m.get("quantity", 0) if isinstance(m, dict) else 0,
            unit_price=0,
            supply_type="甲供材料",
            material_category=_infer_material_category(mtype),
            sort_order=i,
        )
        db.add(row)
    await db.commit()


async def _seed_equipment_entries(equipment_confirmed: list, session_id: int, db):
    """从 session.equipment_confirmed 批量插入 BudgetEquipmentEntry（unit_price=0）"""
    from sqlalchemy import select as sel
    existing = (await db.execute(
        sel(BudgetEquipmentEntry).where(BudgetEquipmentEntry.agent_session_id == session_id)
    )).scalars().all()
    if existing:
        return

    for i, eq in enumerate(equipment_confirmed):
        if not isinstance(eq, dict):
            continue
        row = BudgetEquipmentEntry(
            agent_session_id=session_id,
            equipment_name=eq.get("name", ""),
            equipment_spec=eq.get("spec", "") or eq.get("raw_spec", ""),
            unit=eq.get("unit", "台"),
            quantity=eq.get("quantity", 1),
            unit_price=0,
            material_code="",
            needs_installation=True,
            category_group=eq.get("room", "")[:8] if eq.get("room") else "",
            sort_order=i,
        )
        db.add(row)
    await db.commit()
```

注意：上面 `materials_raw` 字段实际是 `type`/`spec`/`quantity`/`unit`，没有 `name`，所以 `material_name=m.get("name", mtype)` 用 type 兜底。检查 `quota_parse.py:54-62` 确认：

```python
materials_raw = [
    {"type": m.get("type", ""), "spec": ..., "quantity": ..., "unit": ...}
    for m in materials
]
```

确认无 `name` 字段，因此 `m.get("name", mtype)` 总是取 mtype。

- [ ] **Step 3: 验证模块导入不报错**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "from app.agent.hermes.tools.quota.quota_budget import _seed_material_entries, _seed_equipment_entries; print('OK')"
```
Expected: `OK`

- [ ] **Step 4: Commit**

```bash
git add backend/app/agent/hermes/tools/quota/quota_budget.py
git commit -m "feat(quota_budget): auto-seed BudgetMaterialEntry + BudgetEquipmentEntry"
```

---

## Task 11: agent.py `/download` 端点重写 4 sheet

**Files:**
- Modify: `backend/app/api/agent.py:619-650`（`download_budget` 函数）

**Interfaces:**
- Consumes: session、BudgetEntry 表数据、BudgetMaterialEntry 表数据、BudgetEquipmentEntry 表数据、equipment_budget_config
- Produces: StreamingResponse 返回 xlsx（4 sheet）

- [ ] **Step 1: 在 `download_budget` 函数体内、生成 xlsx 之前，加两个新查询 + 1 个 config 查询**

打开 `backend/app/api/agent.py` 的 `download_budget` 函数，找到这一段：

```python
    # 读 BudgetEntry
    rows = (await db.execute(
        sql_select(BudgetEntry)
        .where(BudgetEntry.agent_session_id == session_id)
        .order_by(BudgetEntry.budget_type, BudgetEntry.id)
    )).scalars().all()
```

在它后面追加：

```python
    # 读 BudgetMaterialEntry + BudgetEquipmentEntry
    from app.models import BudgetMaterialEntry, BudgetEquipmentEntry
    mat_rows = (await db.execute(
        sql_select(BudgetMaterialEntry)
        .where(BudgetMaterialEntry.agent_session_id == session_id)
        .order_by(BudgetMaterialEntry.sort_order, BudgetMaterialEntry.id)
    )).scalars().all()
    eq_rows = (await db.execute(
        sql_select(BudgetEquipmentEntry)
        .where(BudgetEquipmentEntry.agent_session_id == session_id)
        .order_by(BudgetEquipmentEntry.sort_order, BudgetEquipmentEntry.id)
    )).scalars().all()

    # 读 equipment_budget_config
    cfg = session.equipment_budget_config or {}
    if isinstance(cfg, str):
        try:
            import json as _json
            cfg = _json.loads(cfg)
        except (ValueError, TypeError):
            cfg = {}
    if not cfg:
        cfg = {"logistics_rate": 0.0517, "warehouse_rate": 0.0364, "delivery_rate": 0.0263}
```

- [ ] **Step 2: 在生成 xlsx 的位置加 2 个表四 sheet 调用**

找到这一段（约 `wb = Workbook()` 之后）：

```python
    # 生成 xlsx
    wb = Workbook()
    construction_rows = [r for r in rows if r.budget_type == "construction"]
    instrument_rows = [r for r in rows if r.budget_type == "instrument"]
```

在它后面追加（保留现有 construction/instrument sheet 写入逻辑）：

```python

    # ── 表四主材 ──
    from app.scripts.generate_budget import write_table_4_material, write_table_4_equipment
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

    # ── 表四设备 ──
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
                "remark": r.remark or "",
            }
            for r in eq_rows
        ]
        write_table_4_equipment(wb, equipment_data, cfg, project_name=session.project_name or "")
```

- [ ] **Step 3: 验证模块语法**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -c "from app.api.agent import download_budget; print('OK')"
```
Expected: `OK`

- [ ] **Step 4: Commit**

```bash
git add backend/app/api/agent.py
git commit -m "feat(api): /download writes 表四主材 + 表四设备 sheets (4 sheet xlsx)"
```

---

## Task 12: 前端 API helpers（table4.js）

**Files:**
- Create: `frontend/src/lib/api/table4.js`

**Interfaces:**
- Exports:
  - `getMaterials(sessionId)` → `Promise<BudgetMaterialEntry[]>`
  - `saveMaterials(sessionId, entries)` → `Promise<{ok, count}>`
  - `patchMaterial(id, patch)` → `Promise<BudgetMaterialEntry>`
  - `deleteMaterial(id)` → `Promise<{ok}>`
  - `getEquipment(sessionId)` → `Promise<BudgetEquipmentEntry[]>`
  - `saveEquipment(sessionId, entries)` → `Promise<{ok, count}>`
  - `patchEquipment(id, patch)` → `Promise<BudgetEquipmentEntry>`
  - `deleteEquipment(id)` → `Promise<{ok}>`
  - `getEquipmentBudgetConfig(sessionId)` → `Promise<{logistics_rate, warehouse_rate, delivery_rate}>`
  - `setEquipmentBudgetConfig(sessionId, config)` → `Promise<...>`

- [ ] **Step 1: 创建文件，写入完整代码**

创建 `frontend/src/lib/api/table4.js`：

```javascript
/**
 * 表四主材 / 表四设备 / 附加费配置 API 封装
 */
import api from "../../api";

const M = (sessionId) => `/agent/budget-materials/by-session/${sessionId}`;
const E = (sessionId) => `/agent/budget-equipment/by-session/${sessionId}`;
const C = (sessionId) => `/agent/sessions/${sessionId}/equipment-budget-config`;

// ── 主材 ──
export const getMaterials = async (sessionId) => {
  const r = await api.get(M(sessionId));
  return r.data || [];
};

export const saveMaterials = async (sessionId, entries) => {
  const r = await api.post(`${M(sessionId)}/bulk-upsert`, { entries });
  return r.data;
};

export const patchMaterial = async (id, patch) => {
  const r = await api.patch(`/agent/budget-materials/${id}`, patch);
  return r.data;
};

export const deleteMaterial = async (id) => {
  const r = await api.delete(`/agent/budget-materials/${id}`);
  return r.data;
};

// ── 设备 ──
export const getEquipment = async (sessionId) => {
  const r = await api.get(E(sessionId));
  return r.data || [];
};

export const saveEquipment = async (sessionId, entries) => {
  const r = await api.post(`${E(sessionId)}/bulk-upsert`, { entries });
  return r.data;
};

export const patchEquipment = async (id, patch) => {
  const r = await api.patch(`/agent/budget-equipment/${id}`, patch);
  return r.data;
};

export const deleteEquipment = async (id) => {
  const r = await api.delete(`/agent/budget-equipment/${id}`);
  return r.data;
};

// ── 附加费配置 ──
export const getEquipmentBudgetConfig = async (sessionId) => {
  const r = await api.get(C(sessionId));
  return r.data;
};

export const setEquipmentBudgetConfig = async (sessionId, config) => {
  const r = await api.post(C(sessionId), config);
  return r.data;
};
```

- [ ] **Step 2: 验证模块无 JS 语法错误**

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && node -e "
import('./src/lib/api/table4.js').then(m => console.log('exports:', Object.keys(m).length))
" 2>&1 | head -5
```
Expected: 输出 `exports: 10`

- [ ] **Step 3: Commit**

```bash
git add frontend/src/lib/api/table4.js
git commit -m "feat(frontend): table4.js API helpers (materials/equipment/config)"
```

---

## Task 13: EditableMaterialTable 组件

**Files:**
- Create: `frontend/src/components/EditableMaterialTable.jsx`

**Interfaces:**
- Props: `{ sessionId: number }`
- State: `data: BudgetMaterialEntry[]`
- Columns: 序号 | 器材名称 | 规格程式 | 单位 | 数量 | 单价(元) | 合计(除税) | 增值税(13%) | 含税价 | 备注 | 供货类型 | 主材类型
- Buttons: 「+ 新增行」「保存修改」
- 派生：合计 = 数量 × 单价；增值税 = 合计 × 0.13；含税价 = 合计 + 增值税

- [ ] **Step 1: 创建文件，写入完整代码**

创建 `frontend/src/components/EditableMaterialTable.jsx`：

```jsx
import React, { useEffect, useState, useCallback } from 'react';
import { Table, Button, InputNumber, Input, Select, message, Spin, Space } from 'antd';
import { PlusOutlined, SaveOutlined } from '@ant-design/icons';
import {
  getMaterials, saveMaterials,
} from '../lib/api/table4';

const SUPPLY_TYPES = ['甲供材料', '乙供材料', '自购'];
const CATEGORIES = ['光缆', '电路', '塑料', '木材', '水泥', '其他'];

const round2 = (n) => Math.round((n || 0) * 100) / 100;

const EditableMaterialTable = ({ sessionId }) => {
  const [data, setData] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    if (!sessionId) return;
    setLoading(true);
    try {
      const rows = await getMaterials(sessionId);
      setData(rows.map((r, i) => ({ ...r, key: r.id || `tmp-${i}` })));
    } catch (e) {
      if (e.response?.status !== 404) console.error('load materials failed', e);
      setData([]);
    } finally {
      setLoading(false);
    }
  }, [sessionId]);

  useEffect(() => { load(); }, [load]);

  const handleAdd = () => {
    setData(prev => [...prev, {
      key: `new-${Date.now()}`,
      material_name: '', material_spec: '', unit: '', quantity: 0, unit_price: 0,
      supply_type: '甲供材料', material_category: '其他', remark: '', sort_order: prev.length,
    }]);
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const payload = data.map((r, i) => ({
        material_name: r.material_name || '',
        material_spec: r.material_spec || '',
        unit: r.unit || '',
        quantity: r.quantity || 0,
        unit_price: r.unit_price || 0,
        supply_type: r.supply_type || '甲供材料',
        material_category: r.material_category || '其他',
        remark: r.remark || '',
        sort_order: r.sort_order ?? i,
      }));
      await saveMaterials(sessionId, payload);
      message.success('已保存');
      await load();
    } catch (e) {
      message.error('保存失败：' + (e.message || ''));
    } finally {
      setSaving(false);
    }
  };

  const updateField = (idx, field, value) => {
    setData(prev => {
      const next = [...prev];
      next[idx] = { ...next[idx], [field]: value };
      return next;
    });
  };

  const columns = [
    { title: '序号', key: 'seq', width: '5%', render: (_, __, i) => i + 1 },
    { title: '器材名称', dataIndex: 'material_name', width: '14%',
      render: (v, _, i) => <Input size="small" value={v || ''} onChange={e => updateField(i, 'material_name', e.target.value)} /> },
    { title: '规格程式', dataIndex: 'material_spec', width: '14%',
      render: (v, _, i) => <Input size="small" value={v || ''} onChange={e => updateField(i, 'material_spec', e.target.value)} /> },
    { title: '单位', dataIndex: 'unit', width: '5%',
      render: (v, _, i) => <Input size="small" value={v || ''} onChange={e => updateField(i, 'unit', e.target.value)} /> },
    { title: '数量', dataIndex: 'quantity', width: '7%',
      render: (v, _, i) => <InputNumber size="small" value={v} min={0} step={1}
        style={{ width: '100%' }} onChange={val => updateField(i, 'quantity', val || 0)} /> },
    { title: '单价(元)', dataIndex: 'unit_price', width: '8%',
      render: (v, _, i) => <InputNumber size="small" value={v} min={0} step={0.01}
        style={{ width: '100%' }} onChange={val => updateField(i, 'unit_price', val || 0)} /> },
    { title: '合计(除税)', key: 'subtotal', width: '8%',
      render: (_, r) => round2((r.quantity || 0) * (r.unit_price || 0)).toFixed(2) },
    { title: '增值税(13%)', key: 'vat', width: '8%',
      render: (_, r) => round2((r.quantity || 0) * (r.unit_price || 0) * 0.13).toFixed(2) },
    { title: '含税价', key: 'total', width: '8%',
      render: (_, r) => round2((r.quantity || 0) * (r.unit_price || 0) * 1.13).toFixed(2) },
    { title: '备注', dataIndex: 'remark', width: '8%',
      render: (v, _, i) => <Input size="small" value={v || ''} onChange={e => updateField(i, 'remark', e.target.value)} /> },
    { title: '供货类型', dataIndex: 'supply_type', width: '8%',
      render: (v, _, i) => <Select size="small" value={v || '甲供材料'}
        style={{ width: '100%' }}
        options={SUPPLY_TYPES.map(s => ({ value: s, label: s }))}
        onChange={val => updateField(i, 'supply_type', val)} /> },
    { title: '主材类型', dataIndex: 'material_category', width: '7%',
      render: (v, _, i) => <Select size="small" value={v || '其他'}
        style={{ width: '100%' }}
        options={CATEGORIES.map(s => ({ value: s, label: s }))}
        onChange={val => updateField(i, 'material_category', val)} /> },
  ];

  return (
    <div style={{ marginBottom: 16, width: '100%', minWidth: 0 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
        <strong>表四主材（国内主材表）</strong>
        <Space>
          <Button size="small" icon={<PlusOutlined />} onClick={handleAdd}>新增行</Button>
          <Button size="small" type="primary" icon={<SaveOutlined />} onClick={handleSave} loading={saving}>保存修改</Button>
        </Space>
      </div>
      <Spin spinning={loading}>
        <Table
          dataSource={data}
          columns={columns}
          pagination={false}
          size="small"
          bordered
          tableLayout="fixed"
          scroll={{ x: 1200, y: 400 }}
          summary={() => {
            if (!data.length) return null;
            const sumSub = data.reduce((s, r) => s + (r.quantity || 0) * (r.unit_price || 0), 0);
            const sumVat = sumSub * 0.13;
            const sumTotal = sumSub * 1.13;
            const b = { fontWeight: 'bold' };
            return (
              <Table.Summary.Row>
                <Table.Summary.Cell index={0}><span style={b}>合计</span></Table.Summary.Cell>
                <Table.Summary.Cell index={1}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={2}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={3}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={4}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={5}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={6}><span style={b}>{sumSub.toFixed(2)}</span></Table.Summary.Cell>
                <Table.Summary.Cell index={7}><span style={b}>{sumVat.toFixed(2)}</span></Table.Summary.Cell>
                <Table.Summary.Cell index={8}><span style={b}>{sumTotal.toFixed(2)}</span></Table.Summary.Cell>
                <Table.Summary.Cell index={9}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={10}><span style={b}>—</span></Table.Summary.Cell>
                <Table.Summary.Cell index={11}><span style={b}>—</span></Table.Summary.Cell>
              </Table.Summary.Row>
            );
          }}
        />
      </Spin>
    </div>
  );
};

export default EditableMaterialTable;
```

- [ ] **Step 2: 验证 JSX 无语法错误（Vite build 试编译）**

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx vite build --mode development 2>&1 | tail -20
```
Expected: `built in ...ms`，无 JSX 错误

- [ ] **Step 3: Commit**

```bash
git add frontend/src/components/EditableMaterialTable.jsx
git commit -m "feat(frontend): EditableMaterialTable (表四主材编辑)"
```

---

## Task 14: EditableEquipmentTable 组件

**Files:**
- Create: `frontend/src/components/EditableEquipmentTable.jsx`

**Interfaces:**
- Props: `{ sessionId: number }`
- State: `data: BudgetEquipmentEntry[]`、`config: {logistics_rate, warehouse_rate, delivery_rate}`
- 顶部配置区：3 个 `InputNumber`（百分比显示，如 `5.17` 表示 5.17%）
- Columns: 序号 | 器材名称 | 规格程式 | 单位 | 数量 | 单价(元) | 合计 | 增值税(13%) | 含税价 | 物料代码 | 是否需要安装
- 底部 3 行附加费 + 总计（前端实时计算）
- Buttons: 「+ 新增行」「保存修改」「保存附加费配置」

- [ ] **Step 1: 创建文件，写入完整代码**

创建 `frontend/src/components/EditableEquipmentTable.jsx`：

```jsx
import React, { useEffect, useState, useCallback } from 'react';
import { Table, Button, InputNumber, Input, Checkbox, message, Spin, Space, Row, Col } from 'antd';
import { PlusOutlined, SaveOutlined } from '@ant-design/icons';
import {
  getEquipment, saveEquipment,
  getEquipmentBudgetConfig, setEquipmentBudgetConfig,
} from '../lib/api/table4';

const round2 = (n) => Math.round((n || 0) * 100) / 100;

const EditableEquipmentTable = ({ sessionId }) => {
  const [data, setData] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [config, setConfig] = useState({ logistics_rate: 5.17, warehouse_rate: 3.64, delivery_rate: 2.63 });

  const load = useCallback(async () => {
    if (!sessionId) return;
    setLoading(true);
    try {
      const [rows, cfg] = await Promise.all([getEquipment(sessionId), getEquipmentBudgetConfig(sessionId)]);
      setData(rows.map((r, i) => ({ ...r, key: r.id || `tmp-${i}` })));
      // 后端存小数（0.0517），前端显示百分比（5.17）
      setConfig({
        logistics_rate: round2((cfg.logistics_rate || 0.0517) * 100),
        warehouse_rate: round2((cfg.warehouse_rate || 0.0364) * 100),
        delivery_rate: round2((cfg.delivery_rate || 0.0263) * 100),
      });
    } catch (e) {
      if (e.response?.status !== 404) console.error('load equipment failed', e);
      setData([]);
    } finally {
      setLoading(false);
    }
  }, [sessionId]);

  useEffect(() => { load(); }, [load]);

  const handleAdd = () => {
    setData(prev => [...prev, {
      key: `new-${Date.now()}`,
      equipment_name: '', equipment_spec: '', unit: '', quantity: 0, unit_price: 0,
      material_code: '', needs_installation: true, remark: '', sort_order: prev.length,
    }]);
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const payload = data.map((r, i) => ({
        equipment_name: r.equipment_name || '',
        equipment_spec: r.equipment_spec || '',
        unit: r.unit || '',
        quantity: r.quantity || 0,
        unit_price: r.unit_price || 0,
        material_code: r.material_code || '',
        needs_installation: !!r.needs_installation,
        category_group: r.category_group || '',
        remark: r.remark || '',
        sort_order: r.sort_order ?? i,
      }));
      await saveEquipment(sessionId, payload);
      message.success('已保存');
      await load();
    } catch (e) {
      message.error('保存失败：' + (e.message || ''));
    } finally {
      setSaving(false);
    }
  };

  const handleSaveConfig = async () => {
    try {
      await setEquipmentBudgetConfig(sessionId, {
        logistics_rate: (config.logistics_rate || 0) / 100,
        warehouse_rate: (config.warehouse_rate || 0) / 100,
        delivery_rate: (config.delivery_rate || 0) / 100,
      });
      message.success('附加费百分比已保存');
    } catch (e) {
      message.error('保存失败：' + (e.message || ''));
    }
  };

  const updateField = (idx, field, value) => {
    setData(prev => {
      const next = [...prev];
      next[idx] = { ...next[idx], [field]: value };
      return next;
    });
  };

  const columns = [
    { title: '序号', key: 'seq', width: '5%', render: (_, __, i) => i + 1 },
    { title: '器材名称', dataIndex: 'equipment_name', width: '16%',
      render: (v, _, i) => <Input size="small" value={v || ''} onChange={e => updateField(i, 'equipment_name', e.target.value)} /> },
    { title: '规格程式', dataIndex: 'equipment_spec', width: '16%',
      render: (v, _, i) => <Input size="small" value={v || ''} onChange={e => updateField(i, 'equipment_spec', e.target.value)} /> },
    { title: '单位', dataIndex: 'unit', width: '5%',
      render: (v, _, i) => <Input size="small" value={v || ''} onChange={e => updateField(i, 'unit', e.target.value)} /> },
    { title: '数量', dataIndex: 'quantity', width: '7%',
      render: (v, _, i) => <InputNumber size="small" value={v} min={0} step={1}
        style={{ width: '100%' }} onChange={val => updateField(i, 'quantity', val || 0)} /> },
    { title: '单价(元)', dataIndex: 'unit_price', width: '8%',
      render: (v, _, i) => <InputNumber size="small" value={v} min={0} step={0.01}
        style={{ width: '100%' }} onChange={val => updateField(i, 'unit_price', val || 0)} /> },
    { title: '合计(除税)', key: 'subtotal', width: '8%',
      render: (_, r) => round2((r.quantity || 0) * (r.unit_price || 0)).toFixed(2) },
    { title: '增值税(13%)', key: 'vat', width: '8%',
      render: (_, r) => round2((r.quantity || 0) * (r.unit_price || 0) * 0.13).toFixed(2) },
    { title: '含税价', key: 'total', width: '8%',
      render: (_, r) => round2((r.quantity || 0) * (r.unit_price || 0) * 1.13).toFixed(2) },
    { title: '物料代码', dataIndex: 'material_code', width: '10%',
      render: (v, _, i) => <Input size="small" value={v || ''} onChange={e => updateField(i, 'material_code', e.target.value)} /> },
    { title: '需安装', dataIndex: 'needs_installation', width: '6%',
      render: (v, _, i) => <Checkbox checked={!!v} onChange={e => updateField(i, 'needs_installation', e.target.checked)} /> },
  ];

  // 派生：3 个附加费 + 合计
  const subtotal = data.reduce((s, r) => s + (r.quantity || 0) * (r.unit_price || 0), 0);
  const lr = (config.logistics_rate || 0) / 100;
  const wr = (config.warehouse_rate || 0) / 100;
  const dr = (config.delivery_rate || 0) / 100;
  const logistics = round2(subtotal * lr);
  const warehouse = round2(subtotal * wr);
  const delivery = round2(subtotal * dr);
  const grandTotal = round2(subtotal + logistics + warehouse + delivery);
  const b = { fontWeight: 'bold' };

  return (
    <div style={{ marginBottom: 16, width: '100%', minWidth: 0 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
        <strong>表四设备（国内设备表）</strong>
        <Space>
          <Button size="small" icon={<PlusOutlined />} onClick={handleAdd}>新增行</Button>
          <Button size="small" type="primary" icon={<SaveOutlined />} onClick={handleSave} loading={saving}>保存修改</Button>
        </Space>
      </div>

      {/* 附加费配置区 */}
      <Row gutter={16} style={{ marginBottom: 8, padding: '8px 12px', background: '#fafafa', borderRadius: 4 }}>
        <Col>
          <span style={{ marginRight: 8 }}>干线物流费：</span>
          <InputNumber
            size="small" min={0} max={100} step={0.01} value={config.logistics_rate}
            formatter={v => `${v}%`} parser={v => v.replace('%', '')}
            onChange={v => setConfig(c => ({ ...c, logistics_rate: v || 0 }))}
            style={{ width: 90 }}
          />
          <span style={{ margin: '0 16px' }}>省库仓储费：</span>
          <InputNumber
            size="small" min={0} max={100} step={0.01} value={config.warehouse_rate}
            formatter={v => `${v}%`} parser={v => v.replace('%', '')}
            onChange={v => setConfig(c => ({ ...c, warehouse_rate: v || 0 }))}
            style={{ width: 90 }}
          />
          <span style={{ margin: '0 16px' }}>末端配送费：</span>
          <InputNumber
            size="small" min={0} max={100} step={0.01} value={config.delivery_rate}
            formatter={v => `${v}%`} parser={v => v.replace('%', '')}
            onChange={v => setConfig(c => ({ ...c, delivery_rate: v || 0 }))}
            style={{ width: 90 }}
          />
          <Button size="small" style={{ marginLeft: 16 }} onClick={handleSaveConfig}>保存附加费</Button>
        </Col>
      </Row>

      <Spin spinning={loading}>
        <Table
          dataSource={data}
          columns={columns}
          pagination={false}
          size="small"
          bordered
          tableLayout="fixed"
          scroll={{ x: 1200, y: 400 }}
          summary={() => {
            if (!data.length) return null;
            return (
              <>
                <Table.Summary.Row>
                  <Table.Summary.Cell index={0} colSpan={6}><span style={b}>小计1（明细合计）</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={6}><span style={b}>{subtotal.toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={7}><span style={b}>{(subtotal * 0.13).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={8}><span style={b}>{(subtotal * 1.13).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={9}><span style={b}>—</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={10}><span style={b}>—</span></Table.Summary.Cell>
                </Table.Summary.Row>
                <Table.Summary.Row>
                  <Table.Summary.Cell index={0} colSpan={6}><span>干线物流费（小计1×{(lr*100).toFixed(2)}%）</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={6}><span>{logistics.toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={7}><span>{(logistics*0.06).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={8}><span>{(logistics*1.06).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={9}><span style={b}>—</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={10}><span style={b}>—</span></Table.Summary.Cell>
                </Table.Summary.Row>
                <Table.Summary.Row>
                  <Table.Summary.Cell index={0} colSpan={6}><span>省库仓储费（小计1×{(wr*100).toFixed(2)}%）</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={6}><span>{warehouse.toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={7}><span>{(warehouse*0.06).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={8}><span>{(warehouse*1.06).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={9}><span style={b}>—</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={10}><span style={b}>—</span></Table.Summary.Cell>
                </Table.Summary.Row>
                <Table.Summary.Row>
                  <Table.Summary.Cell index={0} colSpan={6}><span>末端配送费（小计1×{(dr*100).toFixed(2)}%）</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={6}><span>{delivery.toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={7}><span>{(delivery*0.06).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={8}><span>{(delivery*1.06).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={9}><span style={b}>—</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={10}><span style={b}>—</span></Table.Summary.Cell>
                </Table.Summary.Row>
                <Table.Summary.Row>
                  <Table.Summary.Cell index={0} colSpan={6}><span style={{ ...b, color: '#C00000' }}>合计一（配套设备合计）</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={6}><span style={{ ...b, color: '#C00000' }}>{grandTotal.toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={7}><span style={{ ...b, color: '#C00000' }}>{((subtotal*0.13) + (logistics+warehouse+delivery)*0.06).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={8}><span style={{ ...b, color: '#C00000' }}>{(subtotal*1.13 + (logistics+warehouse+delivery)*1.06).toFixed(2)}</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={9}><span style={b}>—</span></Table.Summary.Cell>
                  <Table.Summary.Cell index={10}><span style={b}>—</span></Table.Summary.Cell>
                </Table.Summary.Row>
              </>
            );
          }}
        />
      </Spin>
    </div>
  );
};

export default EditableEquipmentTable;
```

- [ ] **Step 2: 验证 JSX 无语法错误**

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx vite build --mode development 2>&1 | tail -20
```
Expected: `built in ...ms`，无 JSX 错误

- [ ] **Step 3: Commit**

```bash
git add frontend/src/components/EditableEquipmentTable.jsx
git commit -m "feat(frontend): EditableEquipmentTable (表四设备 + 3 附加费)"
```

---

## Task 15: BudgetEditorPage 集成 4 段

**Files:**
- Modify: `frontend/src/pages/BudgetEditorPage.jsx`

**Interfaces:**
- Consumes: 现有 `EditableBudgetTable`（2 段）、新 `EditableMaterialTable` + `EditableEquipmentTable`
- Produces: 页面纵向堆叠 4 段表格

- [ ] **Step 1: 修改 BudgetEditorPage.jsx — 导入新组件 + 渲染**

打开 `frontend/src/pages/BudgetEditorPage.jsx`，替换整个文件：

```jsx
import React from 'react';
import { Button, Space, message, Typography } from 'antd';
import { ArrowLeftOutlined, DownloadOutlined } from '@ant-design/icons';
import { useParams, useNavigate } from 'react-router-dom';
import EditableBudgetTable from '../components/EditableBudgetTable';
import EditableMaterialTable from '../components/EditableMaterialTable';
import EditableEquipmentTable from '../components/EditableEquipmentTable';
import api from '../api';

const { Text } = Typography;

const BudgetEditorPage = () => {
  const { sessionId } = useParams();
  const navigate = useNavigate();

  const handleDownload = async () => {
    try {
      const res = await api.get(`/agent/sessions/${sessionId}/download`, {
        responseType: 'blob',
      });
      const url = window.URL.createObjectURL(new Blob([res.data]));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', '预算表.xlsx');
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } catch (e) {
      message.error('下载失败');
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100vh', background: '#fff' }}>
      {/* 顶部栏 */}
      <div style={{
        display: 'flex', justifyContent: 'space-between', alignItems: 'center',
        padding: '12px 24px', borderBottom: '1px solid #e8e8e8',
      }}>
        <Space>
          <Button type="text" icon={<ArrowLeftOutlined />} onClick={() => navigate('/agent')} size="large">
            返回预算助手
          </Button>
          <Text strong style={{ fontSize: 16 }}>预算表编辑器</Text>
        </Space>
        <Button type="primary" icon={<DownloadOutlined />} onClick={handleDownload} size="large">
          下载预算表
        </Button>
      </div>

      {/* 4 段可编辑预算表 */}
      <div style={{ flex: 1, overflow: 'auto', padding: 16 }}>
        <EditableBudgetTable sessionId={Number(sessionId)} budgetType="construction" />
        <div style={{ marginTop: 16 }}>
          <EditableBudgetTable sessionId={Number(sessionId)} budgetType="instrument" />
        </div>
        <div style={{ marginTop: 16 }}>
          <EditableMaterialTable sessionId={Number(sessionId)} />
        </div>
        <div style={{ marginTop: 16 }}>
          <EditableEquipmentTable sessionId={Number(sessionId)} />
        </div>
      </div>
    </div>
  );
};

export default BudgetEditorPage;
```

- [ ] **Step 2: 验证 JSX 无语法错误**

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx vite build --mode development 2>&1 | tail -20
```
Expected: `built in ...ms`

- [ ] **Step 3: Commit**

```bash
git add frontend/src/pages/BudgetEditorPage.jsx
git commit -m "feat(frontend): BudgetEditorPage 集成 4 段表格（表三甲+丙+表四主材+表四设备）"
```

---

## Task 16: 端到端验收（手动 + curl）

**Files:** 不需要修改文件，仅运行验收测试

- [ ] **Step 1: 启动后端**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload &
sleep 3
```
Expected: 启动日志无报错

- [ ] **Step 2: 启动前端**

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npm run dev &
sleep 5
```
Expected: Vite 启动成功，输出 `Local: http://localhost:3000/`

- [ ] **Step 3: 登录获取 token**

```bash
TOKEN=$(curl -s -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"admin"}' | python3 -c "import json,sys; print(json.load(sys.stdin)['token'])")
echo "TOKEN=${TOKEN:0:20}..."
```
Expected: 输出 token 前缀

- [ ] **Step 4: 创建一个测试 session（已有现成 session 可跳过）**

如果数据库没有现成的 agent session，先创建：

```bash
SESSION_ID=$(curl -s -X POST http://localhost:8000/api/agent/sessions \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{}' | python3 -c "import json,sys; print(json.load(sys.stdin)['id'])")
echo "SESSION_ID=$SESSION_ID"
```
Expected: 输出数字

- [ ] **Step 5: 直接验证表四 API（无需 agent tool）**

```bash
# 插入测试主材行
curl -s -X POST "http://localhost:8000/api/agent/budget-materials/by-session/$SESSION_ID" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"material_name":"多模光纤","material_spec":"OM3,2芯","unit":"条","quantity":10,"unit_price":18.5,"supply_type":"甲供材料","material_category":"光缆"}'

# 列出
curl -s -X GET "http://localhost:8000/api/agent/budget-materials/by-session/$SESSION_ID" \
  -H "Authorization: Bearer $TOKEN"
```
Expected: 返回 JSON 数组

- [ ] **Step 6: 验证设备 API + 附加费 API**

```bash
curl -s -X POST "http://localhost:8000/api/agent/budget-equipment/by-session/$SESSION_ID" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"equipment_name":"机柜","equipment_spec":"42U","unit":"个","quantity":4,"unit_price":50000,"material_code":"JC-001","needs_installation":true}'

curl -s -X POST "http://localhost:8000/api/agent/sessions/$SESSION_ID/equipment-budget-config" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"logistics_rate":0.0517,"warehouse_rate":0.0364,"delivery_rate":0.0263}'
```
Expected: 两个调用都返回 JSON `{ok: true}`

- [ ] **Step 7: 验证下载 xlsx 包含 4 sheet**

```bash
curl -s -o /tmp/test_budget.xlsx -X GET "http://localhost:8000/api/agent/sessions/$SESSION_ID/download" \
  -H "Authorization: Bearer $TOKEN"

python3 -c "
from openpyxl import load_workbook
wb = load_workbook('/tmp/test_budget.xlsx', data_only=False)
print('Sheets:', wb.sheetnames)
"
```
Expected: `Sheets: ['表三甲', '表三丙', '表四主材', '表四设备']`（顺序可能略有差异，但应包含全部 4 个）

- [ ] **Step 8: 浏览器手动验证**

1. 浏览器打开 `http://localhost:3000/agent/$SESSION_ID/budget`
2. 应看到 4 段表格纵向堆叠
3. 在表四主材输入单价 → 验证合计/增值税/含税价实时更新
4. 在表四设备修改附加费百分比 → 验证总计联动
5. 点「保存修改」→ 刷新页面验证持久化
6. 点「下载预算表」→ 用 Excel/WPS 打开 → 验证 G/H/I 列仍是公式

- [ ] **Step 9: 最终 commit**

```bash
git status
git add -A
git commit -m "feat: 表四主材/表四设备端到端可用 (DB+API+UI+xlsx)"
```

---

## Summary

| 任务 | 改动 | 文件 |
|------|------|------|
| 1 | 数据模型 | `models/__init__.py` |
| 2 | AgentSession 新列 | `agent/models.py` |
| 3 | DB 迁移 | `database.py` |
| 4 | 主材 API | `api/budget_materials.py` 新建 |
| 5 | 设备 API | `api/budget_equipment.py` 新建 |
| 6 | 配置 API | `api/equipment_config.py` 新建 |
| 7 | 注册 router | `main.py` |
| 8 | sheet writer 主材 | `scripts/generate_budget.py` |
| 9 | sheet writer 设备 | `scripts/generate_budget.py` |
| 10 | 反向解析种子 | `quota_budget.py` |
| 11 | 下载 4 sheet | `api/agent.py` |
| 12 | 前端 API | `lib/api/table4.js` 新建 |
| 13 | 主材组件 | `EditableMaterialTable.jsx` 新建 |
| 14 | 设备组件 | `EditableEquipmentTable.jsx` 新建 |
| 15 | 页面集成 | `BudgetEditorPage.jsx` |
| 16 | 端到端验收 | - |

**共计 16 个任务，12 个新文件 / 5 个修改文件，预计 4-6 小时工作量。**