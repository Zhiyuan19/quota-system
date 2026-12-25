"""预算工作簿合成 — DB 单真源 → openpyxl Workbook

从 api/agent.py 的 download_budget() 抽取，供 /download 与 /preview 共用。
单一建表真源是架构底线：一旦两处各写一份，"预览所见 != 下载所得" 是必然事故。

注：本模块内抛 HTTPException 与 services/auth.py 的既有做法一致，路由层无需再包一层转换。
"""

from fastapi import HTTPException
from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BudgetEntry,
    BudgetEquipmentEntry,
    BudgetMaterialEntry,
)


async def has_budget_entries(db: AsyncSession, session_id: int) -> bool:
    """该 session 是否存在 BudgetEntry 行。

    无行时调用方应走 /download 的历史文件 fallback，不应调用 build_budget_workbook()。
    """
    row = (await db.execute(
        select(BudgetEntry.id).where(BudgetEntry.agent_session_id == session_id).limit(1)
    )).scalar_one_or_none()
    return row is not None


async def build_budget_workbook(db: AsyncSession, session, *, coord_out: dict | None = None) -> Workbook:
    """从 DB 单真源合成完整预算工作簿。

    Args:
        db: 异步 DB session
        session: AgentSession 实例（需有 id / project_name / file_path / materials_raw /
                 equipment_confirmed / equipment_budget_config）
        coord_out: 可选传出字典（关键字参数，不影响既有调用）。传入时写入两个键：
                   "coord_map"： {sheet: {行号: {"record_id", "cols"}}}
                   "editable"：  {sheet: {行号: [列字母]}}
                   两者都由各 writer「写一行、记一行」的台账汇总而来（行号是插行后的
                   最终行号，1 基，与 openpyxl/Excel 一致；"record_id" 对预填行是 None）。
                   只有有数据行的 sheet 会出现在里面。

    Returns:
        已填充完毕、sheet 顺序与模板一致的 openpyxl Workbook。

    Note:
        调用方负责校验 session 归属；且应先经 has_budget_entries() 判断，
        无数据时走文件 fallback 而非本函数。
    """
    session_id = session.id

    # 读 BudgetEntry
    rows = (await db.execute(
        select(BudgetEntry)
        .where(BudgetEntry.agent_session_id == session_id)
        .order_by(BudgetEntry.agent_session_id,
                  BudgetEntry.budget_type,
                  BudgetEntry.sort_order,
                  BudgetEntry.id)
    )).scalars().all()

    # 读 BudgetMaterialEntry + BudgetEquipmentEntry
    mat_rows = (await db.execute(
        select(BudgetMaterialEntry)
        .where(BudgetMaterialEntry.agent_session_id == session_id)
        .order_by(BudgetMaterialEntry.sort_order, BudgetMaterialEntry.id)
    )).scalars().all()
    eq_rows = (await db.execute(
        select(BudgetEquipmentEntry)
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

    # ── 坐标台账：writer 边写边记，这里按 sheet 收集 ──
    # 键为 sheet 名，值为 {行号: {"record_id": ..., "cols": {...}}}；只有有数据行的
    # sheet 才进 coord_map（无数据表不进，避免调用方拿到空台账误判）。
    coord_map: dict[str, dict] = {}

    def _coords_for(sheet_name: str) -> dict:
        return coord_map.setdefault(sheet_name, {})

    # 生成 xlsx
    # 用预算模板作为基底
    from app.scripts.generate_budget import (
        get_template_path, write_table_4_equipment_v2, _clear_template_project_values,
        write_table_4_material, _normalize_material_category,
    )
    from openpyxl import load_workbook
    template_path = get_template_path()
    if template_path.exists():
        wb = load_workbook(str(template_path), data_only=False)
        # 清空参数表/表五项目值
        for _sn in ["参数表", "表五"]:
            if _sn in wb.sheetnames:
                _clear_template_project_values(wb[_sn], _sn)
        # 参数表回填本项目名称（D3=项目名称；D5 项目性质等结构值保留模板默认，
        # 保证整本预算的费率链/表二/表二下浮后正常联动计算）
        if "参数表" in wb.sheetnames and session.project_name:
            wb["参数表"]["D3"] = session.project_name
    else:
        wb = Workbook()
    construction_rows = [r for r in rows if r.budget_type == "construction"]
    instrument_rows = [r for r in rows if r.budget_type == "instrument"]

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
                "material_category": _normalize_material_category(r.material_category),
                "remark": r.remark or "",
                "_record_id": r.id,   # 只供 coord_map 登记，writer 不写单元格
            }
            for r in mat_rows
        ]
        try:
            write_table_4_material(wb, materials_data, project_name=session.project_name or "",
                                   coord_out=_coords_for("表四主材"))
        except ValueError as e:
            raise HTTPException(500, str(e))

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
                "_record_id": r.id,   # 只供 coord_map 登记，writer 不写单元格
            }
            for r in eq_rows
        ]
        write_table_4_equipment_v2(wb, equipment_data, cfg, coord_out=_coords_for("表四设备"))
    elif "表四设备" in wb.sheetnames:
        # 无设备数据：保留模板空结构
        pass

    # 表三甲 —— 填模板干净 sheet（保留模板表头/占位行/H/I 公式/小计-总计公式链）
    if construction_rows:
        from app.scripts.generate_budget import write_table_3a_template
        # 表三甲分段：暂时只按「正式部署 / 临时部署」两类（2026-11-13 用户要求），
        # 具体机房在 K 列 calc_note 里。没有临时部署时不插段标题，保持平表观感。
        rows_3a: list[dict] = []
        has_temp = any((getattr(e, "deploy_phase", "") or "") == "temporary"
                       for e in construction_rows)
        prev_phase = None
        for e in construction_rows:
            phase = (getattr(e, "deploy_phase", "") or "formal") if has_temp else ""
            if phase and phase != prev_phase:
                rows_3a.append({"_section": "临时部署" if phase == "temporary" else "正式部署"})
                prev_phase = phase
            rows_3a.append({
                "quota_no": e.quota_no, "quota_name": e.quota_name,
                "unit": e.unit, "quantity": e.quantity,
                "skilled_days": e.skilled_days, "unskilled_days": e.unskilled_days,
                "calc_note": getattr(e, "calc_note", "") or "",
                "_record_id": e.id,   # 只供 coord_map 登记，writer 不写单元格
            })
        write_table_3a_template(wb["表三甲"], rows_3a, coord_out=_coords_for("表三甲"))
    elif "表三甲" in wb.sheetnames:
        # 无施工数据：仍调用填充函数清空数据区并清理模板残留，
        # 保留模板表头/占位行/H/I 公式（与表三丙 F29 逃逸教训对称防御）。
        from app.scripts.generate_budget import write_table_3a_template
        write_table_3a_template(wb["表三甲"], [])

    # 表三丙 —— 填模板干净 sheet（保留模板表头/占位行/I/J 公式/总计公式链）
    if instrument_rows:
        from app.scripts.generate_budget import write_table_3c_template
        write_table_3c_template(
            wb["表三丙"],
            [
                {
                    "quota_no": e.quota_no, "quota_name": e.quota_name,
                    "unit": e.unit, "quantity": e.quantity,
                    "machine_name": e.machine_name, "machine_qty_per_unit": e.machine_qty_per_unit,
                    "machine_unit_price": e.machine_unit_price,
                    "_record_id": e.id,   # 只供 coord_map 登记，writer 不写单元格
                }
                for e in instrument_rows
            ],
            coord_out=_coords_for("表三丙"),
        )
    elif "表三丙" in wb.sheetnames:
        # 无仪表数据：仍调用填充函数清空数据区并清理模板残留(如 F29 =0.18*2)，
        # 保留模板表头/占位行/I/J 公式，避免残留逃逸到下载文件。
        from app.scripts.generate_budget import write_table_3c_template
        write_table_3c_template(wb["表三丙"], [])

    # ── 集成工作量细表 sheet 填充（从 integration_workload_entries 读 DB 行重建）──
    # 无论数据是否为空都调用 fill：空列表会清空数据区，避免残留；填充失败直接
    # re-raise 让下载返回 500（而非静默返回一个缺数据/破损的预算表）。
    # 表内无录入时，与预览一致地从 equipment_confirmed 预填（不落库），
    # 避免"用户未点保存直接下载导致细表空白"的问题。
    if "集成工作量细表" in wb.sheetnames:
        from app.models import IntegrationWorkloadEntry
        from app.scripts.integration_workload import fill_integration_workload_sheet
        from app.api.integration_workload import prefill_workload_entries
        _wl_rows = (await db.execute(
            select(IntegrationWorkloadEntry)
            .where(IntegrationWorkloadEntry.agent_session_id == session_id)
            .order_by(IntegrationWorkloadEntry.sort_order, IntegrationWorkloadEntry.id)
        )).scalars().all()
        if _wl_rows:
            _wl_payload = [{
                "device_name": r.device_name or "",
                "work_item": r.work_item or "",
                "attr": r.attr or "",
                "unit": r.unit or "",
                "quantity": r.quantity or 0,
                "unit_days": r.unit_days or 0,
                "total_days": r.total_days or 0,
                "_record_id": r.id,   # 只供 coord_map 登记，writer 不写单元格
            } for r in _wl_rows]
        else:
            # 无录入 → 与预览一致从设备清单预填
            _wl_payload = await prefill_workload_entries(db, session_id)
        try:
            fill_integration_workload_sheet(wb["集成工作量细表"], _wl_payload,
                                            coord_out=_coords_for("集成工作量细表"))
        except Exception:
            import logging
            logging.getLogger(__name__).exception("集成工作量细表填充失败，下载中止")
            raise

    # ── 表五 工程用电：从设计图纸功耗表动态计算本期总功耗，重写 D21 ──
    # 模板 D21 里硬编码的 4 个功耗数字是固定机房的值；这里按用户规则从上传
    # 图纸的功耗表 sheet 计算：sheet 有"原有设备"→只计新增/搬迁设备功耗，
    # 全新 sheet →计全部机架总功耗。图纸缺失/无功耗表时保留模板公式。
    if "表五" in wb.sheetnames:
        from app.scripts.generate_budget import (
            compute_power_sheet_totals, format_power_term,
        )
        try:
            _power_totals = compute_power_sheet_totals(session.file_path or "")
            if _power_totals:
                # 功耗表列单位为 W，模板原公式 4 个数字为 kW（1805.713356 等），
                # 故 ÷1000 统一为 kW 再入式，避免电费放大 1000 倍。
                _terms = "+".join(format_power_term(t / 1000) for _, t in _power_totals)
                wb["表五"]["D21"] = f"=0.62*({_terms})*0.7*24*30*1.2"
        except Exception:
            import logging
            logging.getLogger(__name__).exception("表五工程用电功耗计算失败，保留模板公式")

    # ── 重排 sheet 顺序与预算模板一致 ──
    # 表三甲/表三丙 等直接填模板自带 sheet，顺序天然与模板一致；此重排作为防御
    # 保留（防止模板 sheet 顺序在别处被打乱）。保存前按模板 sheetnames 重排 wb._sheets。
    try:
        from openpyxl import load_workbook as _reload
        _tpl = _reload(str(get_template_path()), read_only=True)
        _order = _tpl.sheetnames
        _by_title = {ws.title: ws for ws in wb._sheets}
        wb._sheets = [_by_title[t] for t in _order if t in _by_title]
    except Exception:
        pass  # 重排失败则维持当前顺序，不影响文件生成

    # ── 汇总坐标台账 ──
    # coord_map[sheet][行号] = {"record_id": DB 主键（预填行为 None）,
    #                           "cols": {列字母: DB 字段名}}
    # 行号为插行后的最终行号（1 基，与 openpyxl/Excel 一致）；cols 里只有可编辑列，
    # 公式列一律不在其中。cols 字典与 writer 里的列映射常量是同一份对象，调用方只读。
    coord_map = {sn: rows_map for sn, rows_map in coord_map.items() if rows_map}
    editable = {
        sheet: {str(row): sorted(entry["cols"]) for row, entry in sorted(rows_map.items())}
        for sheet, rows_map in coord_map.items()
    }
    if coord_out is not None:
        coord_out["coord_map"] = coord_map
        coord_out["editable"] = editable
    return wb
