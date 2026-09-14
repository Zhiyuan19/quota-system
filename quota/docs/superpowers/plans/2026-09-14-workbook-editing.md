# 实施计划：预算表在线编辑（P1 — 数据区单元格级编辑）

**日期：** 2026-09-14
**依赖 spec：** `docs/superpowers/specs/2026-09-12-excel-online-preview-design.md`（§6.1 可编辑列矩阵、§6.3 接口、§7 关键决策、§10 阶段）
**P0 状态：** 已完成（`#NAME?` 归零、预览↔下载一致性已实测、深色模式已修）

> 本 plan **只覆盖 P1**。P2（插行/删行）不在范围内。

---

## 0. 一句话目标

让用户在 `/agent/:id/workbook` 的在线预览里**直接改数据区单元格**，保存后回写 DB，并保证「改完的预览 == 改完的下载」。

---

## 1. 已查清的事实（2026-09-14，决定设计的关键依据）

### 1.1 五组「Sheet ↔ DB」的落行规律

| Sheet | 写入函数（`generate_budget.py` 除注明外） | 数据行 | 落行方式 | 行连续 |
|---|---|---|---|---|
| 表三甲 | `write_table_3a_template` :2720 | `DATA_FIRST=9` | 顺序 `9+i` | ✅ |
| 表三丙 | `write_table_3c_template` :2811 | `DATA_FIRST=10` | 顺序 `10+i` | ✅ |
| 表四主材 | `write_table_4_material` :1434 | `10–107` | 按 `supply_type` 分**甲供/乙供两段**，段间固定空 1 行 | ❌ |
| 表四设备 | `write_table_4_equipment_v2` :2397 | `TABLE4_EQUIPMENT_ROWS` | 按 `equipment_category` 分**五大类**，类内再分子组；夹标题/子组头/小计行；`shift` 跨组累加 | ❌ |
| 集成工作量细表 | `fill_integration_workload_sheet`（`scripts/integration_workload.py:110`） | `DATA_FIRST=11` | 顺序 `11+i`；溢出**一次批量** `insert_rows(64, extra)` | ✅ |

**共同点：全部是「一条 DB 记录 = 一行」**，无「一拆多」或「多合一」。

### 1.2 writer 里**已存在**的行台账（可直接挂，不必新建）

- 表三甲 / 表三丙：循环里的 `data_rows`（:2738 / :2831）
- 表四主材：`jia_data_rows` / `yi_data_rows`（:1514-1515）
- 表四设备：`cat_data_rows` / `sub_data_rows` / `cat2_sub_rows` / `overflow_by_cat`（:2416 / :2429 / :2463 / :2444）
- 集成工作量细表：循环内 `row` 即最终行号（:143-145）

**writer 内部的 `row` 变量已是「插行后的最终行号」** → 在写完该行后记录坐标**不会漂移**。

### 1.3 两个「不是普通单元格」的字段（决定可编辑边界）

| 字段 | 表 | 情况 |
|---|---|---|
`equipment_category` | 表四设备 | **没有对应单元格**，只是分区路由字段 → **单元格级编辑无法表达"改大类"** |
`supply_type` | 表四主材 | **有单元格（J 列）**，但它决定该行落在甲供段还是乙供段 → 改它会让行"搬家" |

### 1.4 现有回写路径

- 4 个 `bulk-upsert`（`budget_entries.py:375`、`budget_materials.py:216`、`budget_equipment.py:195`、`integration_workload.py:246`）**全部是「按 session 整表删光重插」**，**均无乐观锁/版本号**
- 各自已有单条 `PATCH /{id}`，但**当前 `coord_map` 里的坐标是行号、不携带 DB id**
- `prefill_workload_entries()`（`integration_workload.py:140`）在**无 DB 记录**时返回内存预填（`id=0`），**不落库**；预览/下载会用它，但 DB 仍为空

### 1.5 文档冲突（以写入器为准）

`models/__init__.py:287-289` 的注释写「`supply_type` → K、`remark` → J」，与写入器 `generate_budget.py:1497-1499` **相反**（写入器 **J = supply_type、K = remark**）。**`coord_map` 必须按写入器**，并顺手修正该注释。

---

## 2. 关键决策

### D1（核心）：保存采用「服务端读-改-写」，不做客户端行↔id 耦合

```
POST /preview/save  ← { changes: [{sheet, row, col, value}] }
  1. 按**改前**布局把每个坐标映射到 (记录, 字段)   ← 复用 writer 的台账，布局只算一次
  2. 白名单校验（sheet/列 必须在 §6.1 矩阵内；公式列一律拒）
  3. 在内存中改记录
  4. 对受影响的表 bulk-upsert（按现有语义「整表删光重插」）
  5. 重新 build_budget_workbook() → 返回全新 {snapshot, editable, coord_map, ...}
```

**为什么这样**：
- 客户端**不需要知道 DB id**，只发坐标 + 值 → 前端极简
- **布局只算一次（改前）**，所以「多格同改、其中一格改的是路由字段（如 `supply_type`）」不会造成坐标漂移 —— 所有改动都在**同一份改前映射**上定位，路由字段只影响第 5 步的重建
- 保持 DB 单真源；复用已有的 bulk-upsert / writer，**不新建第二条写入路径**

**代价（如实记录）**：整表覆盖 + 无版本号 → 多标签页同时编辑会互相覆盖。P1 不做锁（记为已知风险）。

### D2：可编辑边界 = spec §6.1 矩阵，但两处要明确

- **`equipment_category`（表四设备大类）在预览里不可编辑** —— 它没有单元格。要改大类，请走 `BudgetEditorPage` 的结构化表格（那里有下拉）。**在 UI 上要显式说明**，否则用户会找不到地方改
- **`supply_type`（表四主材 J 列）允许编辑** —— 它有单元格，属 §6.1 的可编辑列。改完后行会"搬家"到另一分段，但因为保存会返回全新快照，**数据不丢**，只是位置变

### D3：预填行的处理

集成工作量细表在 DB 无记录时显示的是**内存预填**。若用户编辑这类行：
- 服务端检测到该 session 在 `IntegrationWorkloadEntry` 无记录 → **先把当前预填集整体落库**，再应用改动
- 理由：用户已经用动作表达了"这些行是有效的"，不落库会导致"改了却不生效"
- **在响应里回带一个标记**，前端提示"已为你把预填的 N 行一并保存"

### D4：校验与拒绝

- 只允许 §6.1 矩阵内的 `(sheet, 列字母)` 组合
- 公式列（表三甲 H/I、表三丙 I/J、表四主材 G/H/I、表四设备 G/H/I、集成细表 B/I）**一律拒绝**
- 数值列（`quantity` / 工日 / 单价 / 定额值）做类型与范围校验（非负、有限数）
- 文本列做长度上限（防止写入超长内容）
- 任一坐标越权 → **整批拒绝**并返回 `400 {rejected: [{sheet,row,col,reason}]}`（不做部分成功，避免"一半写了一半没写"的不可预期状态）

### D5：前端交互

- 顶部加「保存修改 / 放弃修改」；**有脏数据时按钮才可用**，并显示改动条数
- 保存期间禁用编辑；保存成功后**用服务端返回的新快照整体替换**（不做前端局部合并，避免与重建结果不一致）
- 保存后 `message.success`
- **只读区的视觉提示**：Univer OSS **没有 range protection**（属 Pro），所以采用「视觉提示 + 提交校验」——
  - 对矩阵外的区域用**只读底纹**（或列头标记）提示不可改
  - 用户仍可能尝试编辑，**提交时由 D4 严格兜底**（这是设计上接受的取舍，spec §7 已定）
- 脏数据存在时**离开页面给确认提示**

---

## 3. 任务分解

> 每个任务独立可验收、独立提交。每步都跑 `cd backend && ./.venv/bin/python -m pytest tests/ -q`（当前基线 **82 passed**）。

### T1：writer 侧产出 `coord_map`（写一行、记一行）

**Files**
- Modify: `backend/app/scripts/generate_budget.py`（5 个 writer）
- Modify: `backend/app/services/budget_workbook.py`（汇总各表台账）
- Create: `backend/tests/test_coord_map.py`

**产出契约**（0 基或 1 基要与 Univer 对齐，**以最终实现为准并在文档里写明**）：
```python
coord_map = {
  "表三甲": { "8": {"record_id": 12, "cols": {"B": "quota_no", "C": "quota_name", ...}}, ... },
  ...
}
```
- 每个 writer 在写完一行后登记 `{行号: {"record_id": <DB id 或 None>, "cols": {...}}}`
- **`record_id` 对预填行是 `None`**（见 D3）
- 表四设备的台账要**逐类/逐子组**收集，不能推算
- **不得**改变任何现有写入行为（产物必须逐格不变）

**验收**
- 新增测试：对每张表，`coord_map` 的行数 == 该表 DB 记录数（+ 预填数）；行号落在 §6.1 的数据行范围内；公式列**不在** `cols` 里
- **回归护栏**：沿用 Task 1 的 `tests/xlsx_diff.py`，断言改动前后产物逐格 `IDENTICAL`

### T2：`/preview` 回带 `editable` + `coord_map`；新增 `/preview/save`

**Files**
- Modify: `backend/app/api/agent.py`
- Create: `backend/tests/test_preview_save.py`

**验收**
- `GET /preview` 的 `editable` / `coord_map` 不再是空对象
- `POST /preview/save`：
  - 合法改动 → 204/200 + 返回新快照；**重新 `GET /preview` 能看到新值**；**下载的 xlsx 里同一格也是新值**（架构底线）
  - 越权坐标（改公式列 / 改矩阵外列 / 改不存在的行）→ **400 + `rejected`**，且**DB 未被修改**（要断言这一点）
  - 空 `changes` → 400（不做无意义的重建）
  - 非法值（负数数量、超长文本、非数字）→ 400
- 单测要覆盖 **D1 的多格同改**（含一格改 `supply_type`）不产生坐标漂移

### T3：前端可编辑

**Files**
- Modify: `frontend/src/components/BudgetWorkbook.jsx`
- Modify: `frontend/src/lib/api/preview.js`（新增 `savePreview`）
- 可能新增：脏数据跟踪的小 hook

**验收**（浏览器）
- 白名单列可输入、矩阵外/公式列有只读视觉提示
- 改一格 → 出现「保存修改（1）」→ 保存 → 提示成功 → **页面显示新值**（来自服务端新快照）
- 「放弃修改」能还原
- 有脏数据时离开页面弹确认
- 保存期间不可重复提交

### T4：端到端验收

- 改 `表三甲` 一格数量 → 保存 → **H 列（公式）自动重算**
- 改 `表四主材` 的 `supply_type`(J) → 保存 → 行"搬家"到另一分段，**数据不丢**
- 改 `集成工作量细表` 的预填行 → 保存 → 提示"预填行已一并落库"，且 `GET /by-session` 能查到
- 越权坐标（构造请求直接打接口）→ 400 + DB 不变
- **下载的 xlsx 与预览一致**（复用 Task 6 的一致性脚本）

---

## 4. 风险

| 风险 | 缓解 |
|---|---|
多标签页并发覆盖（无版本号） | P1 接受；记为已知缺陷，P2 或后续加重试/版本号 |
没有 range protection | 视觉提示 + 服务端严格校验（D4/D5）；spec §7 已定此取舍 |
`coord_map` 与 writer 脱节 | **同源生成**（写一行记一行）；T1 用 `xlsx_diff` 锁住"产物不变" |
预填行语义模糊 | D3 明确"编辑即落库"，并在响应里回带标记 |
修改路由字段导致行搬家 | D1 的"布局只算一次（改前）"+ 保存后返回全新快照 |

---

## 5. 明确不做（P1 范围外）

- **插行 / 删行**（P2；`coord_map` 按行号索引，插删行会失效）
- **改 `equipment_category`（表四设备大类）**（无单元格；走结构化编辑器）
- **编辑公式列 / 表头 / 模板区 / 参数表 / 表一/二/五**（spec 非目标）
- **多人协同**（spec 非目标）
