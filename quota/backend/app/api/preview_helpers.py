"""预览保存（按行提交）的 DB 侧助手 —— 从 ``app/api/agent.py`` **搬迁并改名**。

为什么单独成模块：供新保存端点（``app/api/preview.py``）复用"读五张表 / 整表重写 /
解析新行"这几段逻辑。搬迁而非复制：写入路径只应有一处（spec §12 D5）。

事务边界：``bulk_replace_sheet`` **不提交**（它调用的四个 ``replace_*`` 也都不提交），
由调用方在一次事务里对多张表依次调用、最后统一 ``commit``（spec §5.5 原子性）。
"""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BudgetEntry,
    BudgetEquipmentEntry,
    BudgetMaterialEntry,
    IntegrationWorkloadEntry,
)


async def rows_by_sheet(db: AsyncSession, session_id: int) -> dict[str, dict]:
    """读出五张表在该 session 下的 DB 记录，**按 sheet 名分组**。

    分组不是洁癖：``record_id`` 只在同一张表内唯一（坑 #3，主材 id 1-7 与设备 id
    1-6 直接重叠），只凭 id 查表必然串表。表三甲/表三丙 同属 BudgetEntry，按
    ``budget_type`` 拆开。

    返回 ``{sheet: {record_id: ORM 记录}}``，插入顺序＝查询顺序，且与
    ``build_budget_workbook`` 的读取顺序一致 —— bulk-upsert 是「整表删光重插」，
    重插顺序决定重建后的落行，顺序必须对齐，否则坐标漂移。
    """
    entries = (await db.execute(
        select(BudgetEntry)
        .where(BudgetEntry.agent_session_id == session_id)
        .order_by(BudgetEntry.agent_session_id,
                  BudgetEntry.budget_type,
                  BudgetEntry.sort_order,
                  BudgetEntry.id)
    )).scalars().all()
    mats = (await db.execute(
        select(BudgetMaterialEntry)
        .where(BudgetMaterialEntry.agent_session_id == session_id)
        .order_by(BudgetMaterialEntry.sort_order, BudgetMaterialEntry.id)
    )).scalars().all()
    eqs = (await db.execute(
        select(BudgetEquipmentEntry)
        .where(BudgetEquipmentEntry.agent_session_id == session_id)
        .order_by(BudgetEquipmentEntry.sort_order, BudgetEquipmentEntry.id)
    )).scalars().all()
    wls = (await db.execute(
        select(IntegrationWorkloadEntry)
        .where(IntegrationWorkloadEntry.agent_session_id == session_id)
        .order_by(IntegrationWorkloadEntry.sort_order, IntegrationWorkloadEntry.id)
    )).scalars().all()
    return {
        "表三甲": {r.id: r for r in entries if r.budget_type == "construction"},
        "表三丙": {r.id: r for r in entries if r.budget_type == "instrument"},
        "表四主材": {r.id: r for r in mats},
        "表四设备": {r.id: r for r in eqs},
        "集成工作量细表": {r.id: r for r in wls},
    }


def detach_rows(db: AsyncSession, rows: list) -> None:
    """把即将被 bulk-upsert 删掉的 ORM 对象移出 identity map。

    bulk-upsert 是「删光重插」，新行会拿到新的主键；若表被删空，SQLite 还会复用最小
    rowid → 缓存里那批持有旧主键的对象会被后续 SELECT 当成新行返回（脏读，且读过时值）。
    载荷已构建完毕，这些对象不再需要，先 expunge 掉。顺带省掉一次对将删行的 UPDATE
    （dirty 对象会在 DELETE 前被 autoflush）。

    先判 `r in db`：新保存会往载荷里放**尚未落库**的新行（它压根不在 identity map 里），
    而 ``expunge`` 对不在本 session 的实例抛 InvalidRequestError —— 那会让"插入一行"
    必然 500。已 detach 的对象同理，这个判断使本函数幂等。
    """
    for r in rows:
        if r in db:
            db.expunge(r)


async def bulk_replace_sheet(db: AsyncSession, session_id: int, sheet: str,
                            rows: list) -> None:
    """按**既有** bulk-upsert 端点的语义整表重写某张表（删光重插），**不提交**。

    **后置条件：五张表的 ``sort_order`` 一律按 ``rows`` 的*位置*重写为 1 起始。**
    调用方必须先把 ``rows`` 按读序排好；``r.sort_order`` 会被**忽略**（不携带旧值）。

    为什么直接调用那四个不提交的 ``replace_*``、而不另写一条写入路径：它们是编辑器
    整表保存的既有唯一写入路径，自带历史语义（BudgetEntry 的 ``round4`` 等）。另起一条
    必然与它漂移，那才是真正的"第二条写入路径"。

    传进来的是该表**全量**记录（不是只改过的那几条）：未改字段的值来自读出的 DB
    原值 —— 这正是 plan D1-b 的保险（表四主材 L 列归一化、表四设备 L 列 bool→文本
    都是有损的，绝不能拿渲染值整表覆盖）。
    """
    from app.api import budget_entries as be_api
    from app.api import budget_equipment as bq_api
    from app.api import budget_materials as bm_api
    from app.api import integration_workload as iw_api
    from app.services.preview_edit import BUDGET_TYPE_BY_SHEET

    if sheet == "表四主材":
        items = [
            bm_api.BudgetMaterialBulkItem(
                material_name=r.material_name,
                material_spec=r.material_spec or "",
                unit=r.unit or "",
                quantity=r.quantity or 0,
                unit_price=r.unit_price or 0,
                supply_type=r.supply_type or "甲供材料",
                material_category=r.material_category or "其他",
                remark=r.remark or "",
                # 载荷顺序 = 落行顺序，显式写死。
                # 不用 r.sort_order：legacy 行是 0，与正常序号混在一列会被读序
                #（(sort_order, id)）顶到段首。
                sort_order=i + 1,
            ) for i, r in enumerate(rows)
        ]
        await bm_api.replace_materials(db, session_id, items)
        return

    if sheet == "表四设备":
        items = [
            bq_api.BudgetEquipmentBulkItem(
                equipment_name=r.equipment_name,
                equipment_spec=r.equipment_spec or "",
                unit=r.unit or "",
                quantity=r.quantity or 0,
                unit_price=r.unit_price or 0,
                material_code=r.material_code or "",
                # DB 是 bool，表格 L 列是 是/否 文本（坑 #2）——这里取 DB 值，不取渲染值
                needs_installation=(bool(r.needs_installation)
                                    if r.needs_installation is not None else True),
                category_group=r.category_group or "",
                equipment_category=r.equipment_category or "",
                remark=r.remark or "",
                # 同表四主材：按载荷顺序归一，不携带旧值
                sort_order=i + 1,
            ) for i, r in enumerate(rows)
        ]
        await bq_api.replace_equipment(db, session_id, items)
        return

    if sheet == "集成工作量细表":
        items = [
            iw_api.IntegrationWorkloadBulkItem(
                # 同表四主材：按载荷顺序归一，不携带旧值
                sort_order=i + 1,
                device_name=r.device_name or "",
                work_item=r.work_item or "",
                attr=r.attr or "",
                unit=r.unit or "",
                quantity=r.quantity or 0,
                unit_days=r.unit_days or 0,
                total_days=r.total_days or 0,
            ) for i, r in enumerate(rows)
        ]
        await iw_api.replace_workload(db, session_id, items)
        return

    # 表三甲 / 表三丙 → 同一张 BudgetEntry 表，按 budget_type 分段（端点按该字段过滤删除）
    budget_type = BUDGET_TYPE_BY_SHEET[sheet]
    items = [
        be_api.BudgetEntryBulkItem(
            quota_no=r.quota_no,
            quota_name=r.quota_name,
            unit=r.unit or "",
            quantity=r.quantity or 0,
            skilled_days=r.skilled_days or 0,
            unskilled_days=r.unskilled_days or 0,
            labor_cost=r.labor_cost or 0,
            material_cost=r.material_cost or 0,
            machine_cost=r.machine_cost or 0,
            instrument_cost=r.instrument_cost or 0,
            total_cost=r.total_cost or 0,
            budget_type=budget_type,
            machine_name=r.machine_name or "",
            machine_qty_per_unit=r.machine_qty_per_unit or 0,
            machine_unit_price=r.machine_unit_price or 0,
            # 显式写死而非依赖各端点的默认值。四处默认本不自洽：
            # 表四主材/设备/细表三个 *BulkItem 的 sort_order 是 `int = 0`
            # （**省略即落 0**，端点里 `... if ent.sort_order is not None else i`
            #  的 else 分支因此是死代码），本分支的 BudgetEntryBulkItem 才是
            # `Optional[int] = None` + 端点兜底 `i + 1`。这里统一成 1 起始。
            sort_order=i + 1,
        ) for i, r in enumerate(rows)
    ]
    # 显式带上分段：本分支的载荷**可能为空**（删掉该段最后一行），此时
    # ``replace_entries`` 无法从 entries 推断分段，漏给就会把同 session 的另一段
    #（表三甲/表三丙）一起删光。
    await be_api.replace_entries(db, session_id, items, budget_type=budget_type)


def new_row_instance(session_id: int, sheet: str, fields: dict, *,
                     category: str = ""):
    """按 sheet 构造一个**未保存**的 ORM 实例，供 ``bulk_replace_sheet`` 读取属性。

    字段来源优先级：``resolved``（服务端自动带出）< ``cells``（用户填写）—— 调用方
    ``build_sheet_rows`` 已按此合并进 ``fields``；本函数只负责"填默认值 + 构造实例"。

    只填"自动带出 / 继承"的字段；其余走模型默认值（数量为 0，用户随后在格子里填）。

    为什么必须是 ORM 实例而不是 SimpleNamespace：``bulk_replace_sheet`` 之前会调
    ``detach_rows`` → ``db.expunge(r)``，而 expunge 只接受**映射实例** —— 传非映射对象
    会抛 UnmappedInstanceError。未落库的新实例不在 identity map 里，expunge 对它本会抛
    InvalidRequestError（SQLAlchemy 2.0 的 expunge 对"不在本 session 的实例"即报此错，
    并非 no-op），是 ``detach_rows`` 里的 `if r in db` 守卫把它挡掉（见其 docstring）。

    ``category``：表四设备的**推断大类**，由 ``plan_commit`` 给出（表四设备没有大类列，
    见 spec §5.2）。
    """
    from app.services.preview_edit import BUDGET_TYPE_BY_SHEET

    if sheet in ("表三甲", "表三丙"):
        return BudgetEntry(
            agent_session_id=session_id,
            budget_type=BUDGET_TYPE_BY_SHEET[sheet],
            quota_no=fields.get("quota_no", ""),
            quota_name=fields.get("quota_name", ""),
            unit=fields.get("unit", ""),
            quantity=fields.get("quantity", 0),
            skilled_days=fields.get("skilled_days", 0),
            unskilled_days=fields.get("unskilled_days", 0),
            machine_name=fields.get("machine_name", ""),
            machine_qty_per_unit=fields.get("machine_qty_per_unit", 0),
            machine_unit_price=fields.get("machine_unit_price", 0),
        )
    if sheet == "表四主材":
        return BudgetMaterialEntry(
            agent_session_id=session_id,
            material_name=fields.get("material_name", ""),
            material_spec=fields.get("material_spec", ""),
            unit=fields.get("unit", ""),
            quantity=fields.get("quantity", 0),
            unit_price=fields.get("unit_price", 0),
            supply_type=fields.get("supply_type", "甲供材料"),
            material_category=fields.get("material_category", "其他"),
            remark=fields.get("remark", ""),
        )
    if sheet == "表四设备":
        return BudgetEquipmentEntry(
            agent_session_id=session_id,
            equipment_name=fields.get("equipment_name", ""),
            equipment_spec=fields.get("equipment_spec", ""),
            unit=fields.get("unit", ""),
            quantity=fields.get("quantity", 0),
            unit_price=fields.get("unit_price", 0),
            material_code=fields.get("material_code", ""),
            needs_installation=fields.get("needs_installation", True),
            category_group=fields.get("category_group", ""),
            equipment_category=fields.get("equipment_category") or category or "",
            remark=fields.get("remark", ""),
        )
    if sheet == "集成工作量细表":
        return IntegrationWorkloadEntry(
            agent_session_id=session_id,
            device_name=fields.get("device_name", ""),
            work_item=fields.get("work_item", ""),
            attr=fields.get("attr", ""),
            unit=fields.get("unit", ""),
            quantity=fields.get("quantity", 0),
            unit_days=fields.get("unit_days", 0),
            total_days=fields.get("total_days", 0),
        )
    # 防御性分支：五张表全部有分支后**不可达**（``plan_commit`` 的 `unknown_sheet`
    # 守卫已挡掉其它值）。保留以备将来漏配分支。
    raise HTTPException(400, detail={"rejected": [
        {"code": "insert_not_supported_yet", "sheet": sheet}]})


async def _quota_fields_or_400(db: AsyncSession, quota_no: str) -> dict:
    """按定额编号取"自动带出"的字段；找不到 → 400 quota_not_found。"""
    from app.models import QuotaEntry

    row = (await db.execute(
        select(QuotaEntry).where(QuotaEntry.quota_no == quota_no).limit(1)
    )).scalars().first()
    if row is None:
        raise HTTPException(400, detail={"rejected": [
            {"code": "quota_not_found", "quota_no": quota_no}]})
    return {
        "quota_no": row.quota_no,
        "quota_name": row.name,
        "unit": row.unit or "",
        "skilled_days": row.skilled_labor_days or 0,
        "unskilled_days": row.unskilled_labor_days or 0,
    }


async def _resolve_workload_or_400(db: AsyncSession, work_item: str,
                                   attr: str) -> tuple[str, float]:
    """按 work_item + attr 解析出（单位, 单位定额值）。解析不出 → 400 `workload_unresolved`。

    **复用集成细表自己的解析实现**（`integration_workload.resolve_workload_entry`）——
    该表的"属性系数"（新增/利旧搬迁/扩容/现网调测）语义只应有**一处**定义，另写一套必然漂移。
    该实现**不猜**：命中多行且无法消歧时同样视为解析失败（宁可 400 也不静默取第一行）。
    """
    from app.api.integration_workload import resolve_workload_entry

    hit = await resolve_workload_entry(db, work_item, attr)
    if not hit.ok:
        # **透传解析层的 message**：它区分了"无匹配"与"**多命中需消歧**"两种成因。
        # 后者时用固定文案（"解析不出单位工日"）会把用户引向错误方向 —— 看起来像参照库缺数据，
        # 实际是"同名 work_item 跨多个 item_name"。而 `PreviewRowRequest` 没有 `item_name`
        # 可消歧，所以这条 message 是用户唯一能拿到的成因线索。
        raise HTTPException(400, detail={"rejected": [
            {"code": "workload_unresolved", "work_item": work_item,
             "detail": hit.message or f"{work_item}/{attr} 解析不出单位工日"}]})
    return hit.unit or "", hit.unit_days or 0


async def resolve_new_row(db: AsyncSession, sheet: str, resolve: dict,
                          errors: list[dict], row_index: int) -> dict | None:
    """解析新行的"自动带出 / 继承"字段；失败**不抛**，追加进 ``errors`` 并返回 ``None``。

    与已退场的 ``agent._resolve_new_fields`` 的分工差：那个服务于单表 ``/preview/rows``，
    失败即 400；本函数服务于**多表单事务**保存 —— 一张表解析失败不能立刻中止，否则
    同批其它表的错误报不全（与 ``plan_commit`` 的"整批拒绝"一致）。底层解析复用同一
    实现（本模块的 ``_quota_fields_or_400`` / ``_resolve_workload_or_400``），
    不另写一套"属性系数"或"定额带出"的定义。

    ⚠️ 细表的 ``resolve`` 里 ``attr`` 键**可能缺席**（``plan_commit`` 只在载荷带了
    ``attr`` 时写入）—— 必须 ``resolve.get("attr", "")``，不能 ``resolve["attr"]``。
    """
    if sheet in ("表三甲", "表三丙"):
        try:
            return await _quota_fields_or_400(db, resolve.get("quota_no") or "")
        except HTTPException as exc:
            errors.append(_rejected_entry(exc, sheet, row_index))
            return None

    if sheet == "集成工作量细表":
        try:
            unit, unit_days = await _resolve_workload_or_400(
                db, resolve.get("work_item") or "", resolve.get("attr", ""))
        except HTTPException as exc:
            errors.append(_rejected_entry(exc, sheet, row_index))
            return None
        return {
            "work_item": resolve.get("work_item") or "",
            "attr": resolve.get("attr", ""),
            "unit": unit,
            "unit_days": unit_days,
        }

    # 表四主材 / 表四设备：新行无需解析（插空行手填）
    return None


def _rejected_entry(exc: HTTPException, sheet: str, row_index: int) -> dict:
    """把 ``_*_or_400`` 抛出的 HTTPException 转成 ``rejected`` 里的一条错误。

    ``code`` → ``reason``（与 ``plan_commit`` 的错误体同键），并补上 ``sheet`` /
    ``row_index``；其余字段（``quota_no`` / ``work_item`` / ``detail``）原样带上。

    只转换 400：这俩生产者的契约就是 400，其它状态码（如 500 内部错误）**原样重抛** ——
    免得把服务端崩溃伪装成"载荷被拒"。detail 形状**不受信任**（可能非 dict / 空 /
    元素不是 dict）：畸形时退化为兜底 ``reason``，绝不因 ``dict(...)`` / 下标而抛 ValueError。
    """
    if exc.status_code != 400:
        raise exc
    rejected = None
    if isinstance(exc.detail, dict):
        rejected = exc.detail.get("rejected")
    if isinstance(rejected, list) and rejected and isinstance(rejected[0], dict):
        base = dict(rejected[0])
    else:
        base = {}
    reason = base.pop("code", None) or "invalid_change"
    entry = {"sheet": sheet, "row_index": row_index, "reason": reason}
    entry.update(base)
    return entry


def build_sheet_rows(session_id: int, sheet: str, rows: list[dict],
                     db_rows: dict, resolved: dict[int, dict]) -> list:
    """把某表的 ``row_plan`` 列表变成"即将交给 ``bulk_replace_sheet`` 的 ORM 对象列表"。

    - 既有行：直接在读出的 ORM 对象上 ``setattr`` 用户改过的字段（旧 save 的 ⑥ 步，
      D1-b：只改用户动过的字段，绝不拿渲染值整表覆盖）。
    - 新行：新建一个**未保存**的 ORM 实例（旧 ``_make_new_row``）。字段优先级
      **解析结果先写、``cells`` 后覆盖**（spec §5.1"所见即所存"）；表四设备的推断大类
      从 ``row_plan["category"]`` 取（它不在 ``cells`` 里 —— 表四设备没有大类列）。

    ⚠️ ``resolved`` 以 ``id(row_plan)``（**对象身份**）为键，**不是**下标：
    ``plan_commit`` 返回的计划已按段/块**重排**，行在列表里的位置不再是提交序位置，
    用下标作键会与解析结果错配。``plan_commit`` 的 ``order_plans`` 只重排 list、共享
    同一个 ``row_plan`` dict 对象，故对象身份在重排后保持不变。
    """
    out: list = []
    for plan in rows:
        record_id = plan["record_id"]
        if record_id is not None:
            orm = db_rows[record_id]
            for field, value in plan["cells"].items():
                setattr(orm, field, value)
            out.append(orm)
            continue
        fields = dict(resolved.get(id(plan)) or {})
        fields.update(plan["cells"])
        out.append(new_row_instance(session_id, sheet, fields,
                                    category=plan.get("category") or ""))
    return out
