# 表四主材：基于模板复用填充数据区 — 设计

## 背景与动机

当前 `write_table_4_material`（`quota/backend/app/scripts/generate_budget.py` 第 1434 行）是
"删除模板中表四主材 sheet 后全量重建"：它丢弃用户精心设计的模板，另建一个只有单行表头、无罗马
数字行、无占位行、无甲供/乙供汇总区、无运杂费/保险费/采保费/采购信息处理费/总计公式链的简陋
sheet。结果是：

- 表四主材丧失"运杂费按类计 + 运输保险费 + 采购保管费 + 采购信息处理费 → 甲供/乙供小计 → 丙类
  总计"的完整汇总能力。
- 跨表引用 `=表四主材.甲供总计.公式1`、`=表四主材.总计.公式1`（表二!D14 入工程费合计、表二!H23/
  表二下浮后!H23 参与税额计算）的链路被切断——因为旧 sheet 被删后这些定义名称指向了已不存在的
  范围，跨表汇总退化为不可用。

用户已清理出一份"干净的表四主材模板 sheet"（`quota/backend/app/templates/预算模板.xlsx` 中的
`表四主材`），结构完整：标题公式、双行表头、罗马数字序号行、明细/统计项占位行、分类标记、
甲供数据区 + 甲供汇总区、乙供数据区 + 乙供汇总区、总计、签字行、哨兵行。本设计的目标是
**复用这份模板，只往数据区填入本期项目的主材明细**，让模板原有的汇总公式链与跨表命名引用全部
正常工作。

## 目标 / 非目标

### 目标
1. 改写 `write_table_4_material`：从"删除模板表后全量重建"改为"复用模板表四主材 sheet，
   只在数据区（第 10 行 ~ 第 107 行）填入本期主材明细"，保留模板其余一切结构与公式。
2. L 列 `material_category`（主材类型）允许取值集合 = `{光缆, 电缆, 塑料, 木材, 水泥, 其他}`，
   与模板汇总区的 6 类运杂费行一一对应；其中数据库现有"电路"在装配阶段归一为"电缆"。
3. 段间语义保留：甲供段从第 10 行连续填，甲供结束后留 1 个空行作为分隔，乙供段紧接其后；无乙供
   时乙供段留空，乙供小计 `SUMIFS` 自然返回 0，不特殊处理。
4. 数据超界保护：当本期主材总条数 > 数据区可用行数（初版为 98 行）时显式报错，禁止静默截断或
   覆盖汇总区。
5. 清空旧残留：写数前清空数据区前次写入的 A/B/C/D/E/F/J/K/L 旧值，但保留模板预置行的 G/H/I
   公式列（`=E*F` / `=G*0.13` / `=G+H`）不动，确保公式链不破裂。

### 非目标
- 不改动 `BudgetMaterialEntry` 的 schema、字段、存储。`material_category` 的归一仅在"装配
  materials_data dict"这一步做（DB 里仍可能存"电路"，但出表前归一为"电缆"）。
- 不改动前端（`AgentChatPage.jsx`）、其他 sheet、DB 来源链路。`materials_data` 由
  `api/agent.py` 现有读出逻辑（`BudgetMaterialEntry` 按 `sort_order` 排序）保持不变。
- 不清理模板里 40 个值为 `#REF!` 的"死定义名称"（审计证明全工作簿无任何单元格引用其中任一
  个；跨表实际只用到 `表四主材.总计.公式1` / `甲供总计.公式1` / `乙供总计.公式1` /
  `乙供小计.公式1`，这些名称本身完好指向 G133/G119/G131/G121）。留作后续可选清理项。
- 不动 generate_budget.py 脚本模式（`main()` 里本就不调用 `write_table_4_material`），仅改
  被 `api/agent.py` 使用的 `write_table_4_material` 函数本身。

## 模板"表四主材 sheet"结构（清理后现状）

| 行区 | 内容 | 处理 |
|---|---|---|
| 1-2 | 标题 `="国内器材"&概算预算&"表（表四）甲"` + `(国内主材表)`（合并 A1:J1 / A2:J2） | 保留 |
| 3 | A3=`=表一!A3`、G3=表格编号公式 | 保留 |
| 4-5 | 双行表头 | 保留 |
| 6 | 罗马数字序号 I-XI | 保留 |
| 7 | 明细占位行 `{表四主材.器材名称}` 等（A7 带 `=SUBTOTAL(103,...)` 计数） | 保留 |
| 8 | 统计项占位行 | 保留 |
| 9 | 分类标记 `一` | 保留 |
| 10-90 | 甲供数据区（模板预置 G/H/I 公式 + J=甲供材料 + L=光缆/电缆）` | **填数** |
| 91 | 空行 | 保留（分段分隔） |
| 92-95 | 乙供数据区（J=乙供材料 + L=其他/塑料） | **填数** |
| 96-107 | 余下数据区（模板有部分预置 G/H/I） | **清旧 + 填数** |
| 109-119 | 甲供汇总：小计→6 类运杂费→运输保险费→采购保管费→采购信息处理费→甲供总计 | 保留 |
| 121-131 | 乙供汇总：同结构 | 保留 |
| 132 | 空行 | 保留 |
| 133 | 总计 `=ROUND(表四主材.甲供总计+表四主材.乙供总计,2)` | 保留 |
| 134 | 签字行（设计负责人/审核/编制/编制日期） | 保留 |
| 135 | 哨兵 `>>禁止删除本行，所有内容在本行前添加` | 保留（不得越过） |

**数据区上界**由汇总 SUMIFS 的引用范围 `$G$9:$G$107 / $J$9:$J$107 / $L$9:$L$107` 确定
= 第 **107 行**；首行 = 第 **10 行**（A9 是分类标记，非数据行）。可用数据行 = 107 - 10 + 1 = **98 行**。
哨兵在 135，且与上界 107 之间留有缓冲行。

## 组件与接口

仅一个函数变更 + 其调用上下文的微调：

```
write_table_4_material(wb, materials: list[dict], project_name: str = "")
```

- **职责**：在 `wb` 中已有的 `表四主材` sheet 上，按供货类型分两段填入 `materials`，保留模板
  结构与公式链。不再 `del wb["表四主材"]` / `wb.create_sheet`。
- **入参不变**：`materials` 为 dict 列表，每个元素含
  `material_name / material_spec / unit / quantity / unit_price / supply_type / material_category /
  remark`（与 `api/agent.py` 现有装配一致）。`project_name` 当前未被标题公式用（标题 A1 用
  `="国内器材"&概算预算&"表（表四）甲"` 自取 `概算预算` 命名单元格），保留参数以维持向后兼容。
- **调用方 `api/agent.py` 适配**：去掉调用 `write_table_4_material` *之前* 的 `api/agent.py:724` 处的 `if "表四主材" in wb.sheetnames: del wb["表四主材"]`，改为**保留**模板 sheet 直接传入 `write_table_4_material` 复用。其余装配段（读 `BudgetMaterialEntry` → `materials_data`）保持不变。

### materials 条目装配（api/agent.py 现有段的归一补充）
现有段：```python
materials_data = [{"material_name": r.material_name, "material_spec": r.material_spec or "", "unit": r.unit or "",
  "quantity": r.quantity or 0, "unit_price": r.unit_price or 0,
  "supply_type": r.supply_type or "甲供材料",
  "material_category": r.material_category or "其他", "remark": r.remark or ""} for r in mat_rows]
```
在 `material_category` 上**就地归一**：`r.material_category == "电路" → "电缆"`。其他取值
（光缆/电缆/塑料/木材/水泥/其他）原样穿过；非法或空值 → "其他"。

## 数据流

```
BudgetMaterialEntry(rows, sort_order)
  └─ api/agent.py: 装配 materials_data(电路→电缆归一), 过滤 supply_type
       └─ write_table_4_material(wb, materials_data)
            ├─ 取/建 表四主材 sheet(优先用 wb 已有的模板表)
            ├─ 划段: 甲供段 / 乙供段(各按 sort_order 顺序)
            ├─ 校验: 总数 ≤ 98, 否则 HTTPException(500, 明确提示)
            ├─ 清旧: 数据区 A/B/C/D/E/F/J/K/L 旧值清空(保留 G/H/I 公式)
            ├─ 写行: 甲供段行10起步;段末空1行;乙供段紧接
            │        ws.cell(A=序号自增,B=名称,C=规格,D=单位,E=数量,F=单价,J=供货类型,K,L=主材类型)
            │        不写 G/H/I(模板已带公式)
            └─ 返回 ws
```

## 错误处理
- 总数超 98：`write_table_4_material` 内 `raise ValueError(f"表四主材数据区不足：本期主材 {n} 项超过 {cap} 行上限")`。函数位于 `generate_budget.py` 不依赖 FastAPI，故不直接抛 `HTTPException`；由 `api/agent.py` 调用处捕获 `ValueError` 后转 `HTTPException(500, ...)`。需确认调用处 `try/except` 不静默吞掉（若只记日志则改为 re-raise）。
- 模板缺失/被误删：`表四主材 not in wb.sheetnames` 时 fallback 保留现有"创建新 sheet"的最小结构以保证不崩，并记日志 warn（属于降级，非正常路径）。
- supply_type 未知值（非甲供/乙供）：归入甲供段并 warn（不丢数据）。

## 测试要点
- 单元：给 `materials` 含 甲供(光缆/电缆/塑料/木材/水泥/其他各 1)+乙供(其他/塑料 各 1) ，断言：
  - 第 10-15 行为甲供 6 行，G/H/I 列为模板原公式（未被文本覆写成计算值）。
  - 甲供段后第 16 行为空行，第 17-18 行为乙供 2 行。
  - 数据区外的标题/表头/罗马数字行/汇总区行号与公式未变。
  - SUMIFS 范围 `$G$9:$G$107` 未被改动。
- 边界：99 条材料 → 抛 `ValueError`。
- 数据库归一：`material_category="电路"` 出表后 L 列值为 `"电缆"`。
- 端到端（可选）：用现有 `quota/data/quota.db` 里那个 34 条材料的 session 跑 download，检查产出
  xlsx 的表四主材第 10 行起为 34 条、乙供为 0、汇总区 G109/G119/G121/G131/G133 非公式异常。

## 风险与回滚
- 风险 A：错把 G/H/I 写成文本覆盖 → 公式链断 → 表二汇总错。**缓解**：写入白名单仅 A/B/C/D/E/F/
  J/K/L；写后用 openpyxl 重开校验 G10 是 `=E10*F10` 字符串。
- 风险 B：清旧范围越界误伤汇总区。**缓解**：清旧上限锁定 107 行（哨兵 135 之上，汇总 109 之上），
  且不动 108 及以后。
- 风险 C：DB 旧 session 的 `material_category` 含电路以外的非法值导致 SUMIFS 漏类。**缓解**：
  归一时非白名单值落 `其他`。
- 回滚：函数改动是纯局部替换，git 单提交可回退；模板 `预算模板.xlsx` 已在备份提交 `6e607b7`
  中固化。
