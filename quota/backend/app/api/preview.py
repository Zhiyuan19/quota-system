"""预览保存（按行提交）：``POST /api/agent/sessions/{id}/preview/save``。

与旧端点**同一路径、新载荷**（spec 2026-10-12 §5.1）：前端提交"每张表的最终行清单"，
服务端在一次事务里写多张表并返回重建后的快照。

为什么把写库收进一个端点（spec §5.5）：一次保存动多张表是常态，而四个 bulk-upsert
端点各自 ``commit`` ⇒ 中途失败会留下半成品。这里依次调用**不提交**的
``preview_helpers.bulk_replace_sheet``，最后统一 ``commit``。
"""
from __future__ import annotations

import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.models import AgentSession
from app.database import get_db
from app.models import User
from app.services.auth import get_current_user
from app.services.preview_commit import CommitRejected, plan_commit

router = APIRouter(prefix="/api/agent", tags=["预览保存"])


def _to_iso(dt: datetime.datetime) -> str:
    return dt.isoformat()


async def _parsed_body(request: Request) -> Any:
    """把请求体解析成 JSON 值（**任意**形状，含非对象）；解析失败回 ``None``。

    为什么请求体不交给 Pydantic 模型（spec §5.2）：畸形载荷的契约是 **400
    `malformed_payload`**（``{"rejected": [{...}], "detail": ...}``），而模型级校验会先把
    它们变成 422（``{"detail": [...]}``）—— 前端要按 ``rejected[].reason`` 翻中文，两套
    错误信封会让提示失真（``{"sheets": []}`` / ``{"sheets": "abc"}`` / body 非对象 /
    body 非法 JSON 都曾走进 422，见 tests/test_preview_commit_api.py 的畸形载荷用例）。
    故这里**端点自己判形**，把任意形状原样交给 ``plan_commit`` 的 ``malformed_payload``
    分支 —— 那是判形的唯一一处。

    ``json.loads`` 的失败（非法 JSON / 非法编码）都是 ``ValueError`` 子类，一律回 ``None``
    —— ``plan_commit`` 对 ``None`` 同样判 ``malformed_payload``。
    """
    try:
        return await request.json()
    except ValueError:
        return None


@router.post("/sessions/{session_id}/preview/save")
async def save_preview_budget(session_id: int, request: Request,
                              user: User = Depends(get_current_user),
                              db: AsyncSession = Depends(get_db)):
    """保存预览页的本地改动（格编辑 + 行操作），**单事务**，返回重建后的快照。

    载荷：``{sheets: {表名: {baseline: [...], rows: [{record_id, cells, ...}]}}}`` ——
    ``cells`` 的键是**列字母**（如 ``"E"``），前端不需要知道 DB 字段名。请求体**不交给
    Pydantic 模型**判形（理由见 ``_parsed_body``）。

    流程：①``_parsed_body`` ②鉴权 ③``rows_by_sheet`` ④``plan_commit``（校验+排序，
    含 baseline 陈旧保护）⑤``resolve_new_row``（定额/集成项）⑥逐表造行 +
    ``bulk_replace_sheet``（不提交）⑦一次 ``commit`` ⑧重建快照返回。

    响应：200 ``{snapshot, editable, coord_map, applied, generated_at}``
        400 ``{rejected: [...], detail}``（含畸形载荷的 `malformed_payload`；**DB 未被修改**）
        404 会话不存在 / 无权访问（他人会话）/ 该会话尚无预算数据
    """
    from app.api.preview_helpers import (
        bulk_replace_sheet,
        build_sheet_rows,
        detach_rows,
        resolve_new_row,
        rows_by_sheet,
    )
    from app.services.budget_workbook import build_budget_workbook, has_budget_entries
    from app.services.xlsx_to_univer import workbook_to_univer_snapshot

    payload = await _parsed_body(request)

    session = (await db.execute(
        select(AgentSession).where(AgentSession.id == session_id,
                                   AgentSession.user_id == user.id)
    )).scalar_one_or_none()
    if not session:
        raise HTTPException(404, "会话不存在")
    if not await has_budget_entries(db, session_id):
        raise HTTPException(404, "该会话尚未生成预算数据")

    grouped = await rows_by_sheet(db, session_id)

    try:
        plans = plan_commit(payload, db_rows_by_sheet=grouped)
    except CommitRejected as exc:
        return JSONResponse(status_code=400, content={
            "rejected": exc.errors,
            "detail": f"{len(exc.errors)} 处被拒绝，数据库未做任何修改",
        })

    # ④ 解析新行。``resolved`` 以 row_plan **对象身份**为键：``plans`` 已按段/块重排，
    # 行在列表里的位置不再是提交序位置，用下标作键会与解析结果错配（见 build_sheet_rows）。
    # ``idx`` 只用于把错误定位回提交序下标 —— 会重排的只有表四主材/设备（``order_plans``
    # 只对它俩排序），而 ``resolve_new_row`` 对这两张表恒不报错（``preview_helpers`` 对它俩
    # 直接 ``return None``；注意它们**新行**的 resolve 是 ``{}`` 不是 ``None``，只有既有行
    # 才是 ``None``），故"重排后下标 ≠ 提交序下标"永远不会体现在 ``row_index`` 上；
    # 其余三张表 plan 顺序 == 提交序。
    errors: list[dict] = []
    resolved: dict[int, dict] = {}
    for sheet, sheet_rows in plans.items():
        for idx, row_plan in enumerate(sheet_rows):
            if row_plan["resolve"] is None:
                continue
            fields = await resolve_new_row(db, sheet, row_plan["resolve"], errors, idx)
            if fields is not None:
                resolved[id(row_plan)] = fields
    if errors:
        return JSONResponse(status_code=400, content={
            "rejected": errors,
            "detail": f"{len(errors)} 处被拒绝，数据库未做任何修改",
        })

    # ⑤ 逐表造行 + 整表重写（都不提交）
    applied = 0
    for sheet, sheet_rows in plans.items():
        payload_rows = build_sheet_rows(session_id, sheet, sheet_rows,
                                        grouped[sheet], resolved)
        applied += len(payload_rows)
        detach_rows(db, payload_rows)
        await bulk_replace_sheet(db, session_id, sheet, payload_rows)

    # ⑥ 单事务提交 —— 全文件唯一的 commit（spec §5.5 原子性）
    await db.commit()

    # ⑦ 重建并返回与 GET /preview 同形的响应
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
        # 整批要么全成功要么全拒（D4），故 applied 就是本批**提交的行数之和**
        "applied": applied,
        "generated_at": _to_iso(datetime.datetime.now(datetime.timezone.utc)),
    }
