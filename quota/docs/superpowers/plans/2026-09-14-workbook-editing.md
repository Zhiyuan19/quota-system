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

### 1.6 T1 复核发现（2026-09-14，独立验证）

**红线成立**：复核者用**父提交代码 vs 当前代码**真对比（`git archive <sha>^`，含插行路径）→ `IDENTICAL`；并**自建脚本补比样式**（数字格式/字体/对齐/边框/填充/行高/表状态）→ 0 处差异。实现者未改写入流程。

**但护栏本身有两个盲区（已确认，需长期修）**：

| 盲区 | 位置 | 后果 |
|---|---|---|
① 比的是「新代码 vs 新代码」 | `tests/test_coord_map.py:125-126` | 若改动落在**共享路径**（非 `coord_out` 分支），两侧都有 → 仍报 `IDENTICAL`。**发现不了"共享路径写入"** |
② `dump()` 不含样式维度 | `tests/xlsx_diff.py:29-44` | 变异反证：多写一格/改公式/改数值**都抓得到**；**只改样式 → 仍报 `IDENTICAL`**。**对样式回归失明** |

> 建议长期把护栏改为「与父提交或固定黄金产物比对」，并补齐 `dump()` 的样式维度。

**四类「会把 DB 写脏」的坑（T2 必须处理）**：

| # | 坑 | 实测证据 |
|---|---|---|
| 1 | **表四主材 L 列写入的是归一后的值** | DB `电路` → 表格 `电缆`；DB `""` → 表格 `其他`。`_normalize_material_category()`（`budget_workbook.py:126`）**有损且不可逆**（`电缆→电路` 多对一） |
| 2 | **表四设备 L 列（`needs_installation`）是 `是/否` 文本，DB 是 `bool`** | 6 行全部 `True↔"是"`、`False↔"否"`（`generate_budget.py:2524/2594`） |
| 3 | **`record_id` 只在同一张表内唯一** | 主材 id 1–7 与设备 id 1–6 **直接重叠** → 回写必须**按 sheet 名决定表**，绝不能只凭 id 查表 |
| 4 | **`coord_out` 失败路径不含 `coord_map` 键** | writer 中途 `raise` 时拿到的是空 dict → 消费方必须用 `"coord_map" in coord_out` 判定 |

**另**：T1 实测 `coord_map` 行号（1 基）——表三甲 `[9,10]`、表三丙 `[10,11]`、表四主材 `[10,11,12,14,15]`、表四设备 `[32,44,49,130]`、集成细表 `[11]`（样例数据）。`_record_id` 经复核**未泄漏**到产物与快照。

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

### D1-b（**关键补充，防止把 DB 写脏**）：只把「用户改动过的字段」应用到 DB 记录

**绝不能**用渲染值回写未改动的字段。原因见 §1.6：表四主材 L 列与表四设备 L 列都是**有损**的（归一化 / 文本化），若是"读渲染值 → 整表覆盖"，会把 `电路` 写成 `电缆`、把 `bool` 写成 `"是"`，**污染原始数据**。

具体做法：
1. 服务端**从 DB 读出记录**（而不是从渲染结果逆推）
2. 按改前布局把 `changes` 的坐标映射到 `(表, record_id, 字段)`
3. **只改那些字段**
4. 因 bulk-upsert 是「整表删光重插」，未改字段的值**来自第 1 步读出的 DB 原值** → 天然不受渲染归一影响

**例外**：若用户**主动改了** L 列，则必须按其语义转换后再写：
- 表四设备 `needs_installation`：`"是"` → `True`、`"否"` → `False`（其他值 → 拒绝）
- 表四主材 `material_category`：用户选/填的值**原样写入**（不反向映射；用户写 `电缆` 就存 `电缆`）

### D1-c：表四设备的大类与主材的分段字段

- `equipment_category` **无单元格** → 无法在预览里改（已在 D2 说明）
- `supply_type`（主材 J）有单元格，改了会让该行重建后落到另一段 —— 因保存返回全新快照，**数据不丢**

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
- 保存期间禁用编辑；保存成功后**用服务端返回的新快照整体替换**（不做前端局部合并，避免与重建结果不一致）。整体替换会重建工作簿、活动表回到快照默认值，因此实现里记住活动表 id、重建后切回（见 §6 已知问题 #4）
- 保存后 `message.success`
- **只读区的视觉提示**：Univer OSS **没有 range protection**（属 Pro），所以采用「视觉提示 + 提交校验」——
  - 对矩阵外的区域用**只读底纹**（或列头标记）提示不可改
  - 用户仍可能尝试编辑，**提交时由 D4 严格兜底**（这是设计上接受的取舍，spec §7 已定）
- 脏数据存在时**离开页面给确认提示**

### D6：值域转换表（回写时必须显式处理）

| Sheet | 列 | 表格显示值 | DB 存储 | 回写规则 |
|---|---|---|---|---|
| 表四设备 | L | `"是"` / `"否"` | `bool` | `"是"→True`、`"否"→False`，其他 → 拒绝 |
| 表四主材 | L | 归一后的 `material_category` | 原字符串 | **只有用户主动改这一格时才写**，写用户给的原值 |
| 表四设备 | J | `remark` 文本 | 文本 | 直通 |
| 表四主材 | J | `supply_type` 文本 | 文本 | 直通 |
| 数值列 | — | `48.00` 等（数字格式） | 数值 | 直通（Univer 的 `getValue()` 给的是数值，不是显示串） |

> **不要**把显示串当成存储值。解析时用单元格的**值**（`v`）而不是**显示值**。

---

## 3. 任务分解

> 每个任务独立可验收、独立提交。每步都跑 `cd backend && ./.venv/bin/python -m pytest tests/ -q`（动工时的基线是 82 passed；各步推进量与当前基线见 §6）。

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

---

## 6. 完成记录

| 任务 | 提交 | 结果 |
|---|---|---|
| P1 plan | `3403d74` | 5 组落行规律查清 |
| T1 coord_map | `3bddb94` | 91 passed；**产物逐格 `IDENTICAL`**（父提交 vs 当前真对比 + 补比样式） |
| T2-1 逻辑层 | `db23009` | 150 passed（+59） |
| T2-2 端点 | `dda0d12` | 171 passed（+21）；临时 session 上 HTTP 验证并清理 |
| T3 前端 | `84e282b` | 浏览器验收 6 项 PASS |
| T4-1 收口 | `8d70747` | 保存/放弃后保持所在工作表；修正过时的「只读」文案；后端 171 passed、eslint 无新增 |
| T4-2 验收 | —（本文档所在提交） | 10 项中 7 项 PASS、3 项未验证（脚本缺陷 + Playwright 3 次上限用尽） |

### T4 端到端验收结果（2026-09-14）

**数据安全**：全程在**临时 session 14**（从 13 逐行克隆）上操作，验收后删除；**session 13 与验收前基线逐字段比对 `IDENTICAL`**（5 张表含主键全部一致，见下）。

产物（**未提交**，仅供复核）：`/tmp/t4-artifacts/` 下的 `session13_before.json`（验收前 DB 基线）、`prev14.json` / `prev14_after.json`（验收前后服务端快照）、`run_result.json`（逐步骤结果）、`01_render.png` ~ `13_beforeunload_dirty.png`。

| # | 项 | 结果 | 证据 |
|---|---|---|---|
| 1 | 渲染 | PASS | 11 个可见标签页（`下拉表单`/`信息填写表`/`表三乙`/`_ext1` 是隐藏表，不渲染标签）；`canvas` × 3。`01_render.png`、`04_dirty.png` |
| 2 | 改白名单格 | PASS | `表三甲!E9` 48 → 49 → 按钮变「保存修改（1）」，无拒绝提示。`04_dirty.png` |
| 3 | 保存 | PASS | 提示「已保存 1 处修改」；页面该格显示 49.00；**服务端复读** `GET /preview`：`表三甲!E9` 48 → **49**。`07_saved.png`、`prev14_after.json` |
| 4 | reload 后仍是新值 | PASS（服务端证据） | 验收后重新 `GET /preview` 得 49.0（真落库）。**脚本缺陷**：reload 后活动表回到快照默认的 `参数表`，脚本没再点标签，故 `10_reload.png` 拍到的是参数表而非 E9 |
| 5 | 矩阵外 / 公式列被拒 | PASS | 改 `H9`（公式列）→「表三甲」第 9 行 H 列是只读区域，不可编辑（`05_reject_H9.png`）；改 `A9`（序号列）→ 同类提示、格值仍为 2（`06_reject_A9.png`）；两次尝试后脏数据仍为 1；**全表逐格比对 vs 验收前快照：只有 `表三甲!E9` 一处差异** |
| 6 | 放弃修改 | **FAIL → 复验 PASS（见「T4-3 补验结果」）** | 脏数据清零 ✓、服务端未变 ✓；**但网格未还原** —— 放弃后 `表三甲!E9` 仍显示 49.00（原值 48.00）。已定位根因（快照被 Univer 就地改写）并修复（`d9565e0`），复验：放弃后回到原值且脏数据清零 |
| 7 | 保存后活动表保持在原表 | PASS（保存路径） | `07_saved.png`：整体重建后标签栏仍高亮 `表三甲`、表内容是「建筑安装工程量预算表（表三甲）」；脚本另以「点标签 + 活动标签 class 判定」交叉确认 `before=表三甲 / after=表三甲`（`run_result.json`，同一判定在 reload 后正确报出 `参数表`，说明不是恒真） |
| 8 | 有脏数据时离开页面的确认 | **部分验证 → 补验 PASS（见「T4-3 补验结果」）** | 有脏数据时 `page.reload()` 被 `beforeunload` 拦截（注册 dialog 监听并 `dismiss()` 后 reload 30s 超时＝导航被取消）；未捕获 dialog.message，`pushState` 自定义弹窗路径未测。补验：两条路径均拦截并捕获到 dialog |
| 9 | 保存期间防重复提交 | **未验证 → 补验 PASS（见「T4-3 补验结果」）** | 脚本在 ⑧ 的 `reload` 处 `TimeoutError` 中断，未执行到 ⑨。补验：挂起 `/preview/save` 后按钮 `disabled`、请求数恒为 1（含二次点击） |
| 10 | console 无**新增** error | PASS | 仅有既有的 antd `Spin tip` 弃用警告、Univer 图标的 `Invalid DOM property`、React 卸载竞态 |

**A 项用到的 API**（读 `.d.ts` 核对，非猜测）：
- `FWorkbook.getActiveSheet()`（`f-workbook.d.ts:129`）、`getSheetBySheetId(sheetId)`（:194，**没有 `getSheetById`**）
- `FWorksheet.getSheetId()`（`f-worksheet.d.ts:100`）、`activate()`（:1300）
- 事件 `Event.ActiveSheetChanged`（`f-event.d.ts:90`）的 `params.activeSheet`（:441）

**A 项实现**（`BudgetWorkbook.jsx`）：用 `ActiveSheetChanged` 把「当前活动表 id」持续记进 `activeSheetIdRef`；每次**重建实例前**该 ref 已是最新值，重建后立刻 `getSheetBySheetId(该 id).activate()` 切回；id 在新快照里不存在时（理论上不会）保持默认并重新记录，不报错。保存与放弃两条路径都会重建实例（分别由「新快照」与 `renderKey` 触发），因此共用同一次恢复。

> 未修复前的现象正是「重建后活动表回到快照默认的 `参数表`」，也是 T3 脚本栽跟头的根因。

**本轮未覆盖**：§3 里 T4 原先列的 5 条验收（`表三甲` H 列公式自动重算、`表四主材` 改 `supply_type` 后行搬家、集成细表预填行随编辑落库、直接打接口的越权 400、下载 xlsx 与预览一致性）**本轮没有重跑** —— 本轮按控制方的 10 项 UI 验收表执行（上表）。这 5 条里前 3 条属 `POST /preview/save` 的服务端行为，已有 `backend/tests/test_preview_save.py` 覆盖。

### T1 复核的两个护栏盲区（待长期修）

1. `tests/test_coord_map.py:125-126` 比的是**新代码 vs 新代码** → 发现不了"共享路径写入"。建议改为与父提交/黄金产物比对
2. `tests/xlsx_diff.py:29-44` 的 `dump()` **不含样式维度** → 变异实测：只改数字格式/字体/行高 → 仍报 `IDENTICAL`。建议补齐样式维度

### 已知问题（记录在案，均有证据）

| # | 问题 | 影响 | 结论 |
|---|---|---|---|
| 1 | 复用主材 bulk-upsert 会把未改动行的 `material_category` **空串归一成 `"其他"`**（端点既有语义 `or "其他"`） | 渲染不变，但严格说动了没改的字段 | 接受（改动它=改 4 个端点的建行语义，超出 T2 授权） |
| 2 | 复用 `BudgetEntryBulkItem` 会丢 `item_match_id` / `project_id` → NULL | **实测 58/58 行两列均为 NULL**（v2 路径本就不写）→ **当前零影响** | 记录；若 v1 路径复活会中招 |
| 3 | 每次保存都会给受影响的表**换主键**（整表删光重插） | D1 已接受的代价 | 接受 |
| 4 | 保存/放弃后**活动工作表被重置回 `参数表`**（按快照整体重建的副作用） | UX 小瑕疵 | **已修**（`8d70747`）：`ActiveSheetChanged` 跟踪活动表 id，重建后切回；保存路径已在浏览器验证（T4 #7），放弃路径共用同一次恢复但未在浏览器验证 |
| 5 | `BudgetWorkbookPage.jsx:28` 的「只读」文案已过时 | 文案误导 | **已修**（`8d70747`）：改为「数据区可编辑 · 灰底只读」，与本页图例「灰色底纹为只读区域」一致，且不列举不全的只读清单（`04_dirty.png` 可见） |

### T4-3 补验结果（T3 遗留三项，2026-09-14）

> 补验只在**临时 session 14**（从 13 逐行克隆）上操作，验收后删除；**session 13 全字段（含主键）比对 `IDENTICAL`**。克隆 / 清理脚本 `/tmp/t4c/{clone,cleanup}.py`、验收脚本 `/tmp/t5c/verify5.py`（均未提交）；截图 `/tmp/t5c/{6a_dirty,6b_after_discard,8b_inner_route,8a_reload,9a_saving,9b_saved}.png`。

**规避「重建后活动表被重置」**（上一轮栽跟头点）：每次编辑前用 facade 显式切表并**断言**切成功 —— `window.__univerAPI.getActiveWorkbook().getSheetByName(name).activate()`，随后读回 `getActiveSheet().getSheetName()` 必须等于目标。实跑核对到的 facade 名（临时 DEV 钩子写在 `BudgetWorkbook.jsx` 的重建 effect 里、暴露 `window.__univerAPI`，**复验后已删除，`git diff` 无该行**）：`FWorkbook` 有 `getSheets`/`getSheetByName`/`getSheetBySheetId`/`getActiveSheet`；`FWorksheet` 有 **`getSheetName`（没有 `getName`）**、`activate`、`getRange`；`FRange` 有 `getValue`/`setValue`/`setValues`。

| # | 结果 | 证据（本轮实跑输出） |
|---|---|---|
| ⑥ 放弃修改 | **PASS（修复 `d9565e0` 后复验）** | 改 `表三甲!E9` 55→49（`original=55.00`）：脏数据 1（`保存修改（1）`）、`live=49.00`；点「放弃修改」→ `dirty_count=0`、`live=55.00`、新实例 `getSnapshot()` 该格 `=55`、`server_cell=55.0`、`api_object_reused=false`（实例确已重建）⇒ 五条判据全过，`verdict=PASS`。 |
| ⑧ 离开拦截 | **PASS（两条路径都拦截）** | 内层路由：点「返回预算表编辑器」→ 收到 `{"type": "confirm", "message": "有未保存的修改，确定离开吗？"}`，`accept` 后 URL 由 `/agent/14/workbook` 变为 `/agent/14/budget`。原生：脏数据下 `page.reload()` → 收到 `{"type": "beforeunload", "message": ""}`（Chrome 不允许自定义 beforeunload 文案，故 message 为空），`accept` 后 reload 正常完成（`reload_error=null`）。 |
| ⑨ 保存期防重复提交 | **PASS** | 用 `page.route` 挂起 `/preview/save`（不 continue）造观测窗口：按钮 `disabled=true`、class 含 `ant-btn-loading`；**路由命中数 1、`page.on('request')` 计数 1**；再 `click(force=True)` 与「解除 disabled 后真点一次」两种二次点击后仍 1/1。放行后 `dirty_count=0`、`live=55.00`、`server_cell=55.0` ⇒ `verdict=PASS`。 |

**⑥ 根因（读已安装的 `node_modules` 源码确认，非推断）**：`handleDiscard()` 只做「清空脏数据 Map + `renderKey++`」，重建 effect（`BudgetWorkbook.jsx:254-359`）确实重跑，但它把 React state 里的 `snapshot` **同一个对象**交给了 `createUniverInstance`（原 `:261`）→ `univerAPI.createWorkbook(snapshotUniverData)`（`setup.js:81`）。而 Univer 全程不拷贝，整条链都是引用传递、且就地改写（行号均为 `@univerjs/core/lib/es/index.js`）：

1. `:17193` `this._snapshot = Tools.commonExtend(DEFAULT_WORKBOOK, workbookData)`，而 `commonExtend`（`:1715-1723`）是**浅**合并 ⇒ `_snapshot.sheets === snapshot.sheets`；
2. `_parseWorksheetSnapshots()`（`:17443`）取 `const worksheetSnapshot = sheets[sheetId]`（`:17451`）这个原对象直接 `new Worksheet(...)`（`:17455`），并且**当场就地写** `worksheetSnapshot.name = ...`（`:17453`）；
3. `Worksheet` 构造器 `this._snapshot = mergeWorksheetSnapshotWithDefault(snapshot)`（`:16180`），该函数（`:15905`）结尾是 `return snapshot`（`:15943`）—— 同样就地改写传入对象；
4. `this._cellData = new ObjectMatrix(cellData)`（`:16183`），而 `ObjectMatrix._setOriginValue` 是 `this._matrix = matrix`（`:6083-6085`）。

⇒ 用户一编辑，值就顺这条链写回 React state 里那个 `sheets[id].cellData`：React 侧从未 `setSnapshot` 过 49，但 state 已被污染，故按 `renderKey` 重建出来仍是编辑值。

**⑥ 修复（`d9565e0`）**：`BudgetWorkbook.jsx` 只改一行（+1/-1），另加 9 行说明注释 —— 交给 Univer 的改用 `structuredClone(snapshot)`，React 那份恒为服务端原值、Univer 只在自己那份上就地改写。不用 `JSON.parse(JSON.stringify())` 的理由：快照就是 `GET /preview` 的 JSON 响应体，`structuredClone` 是浏览器原生（不引入依赖）且比序列化快，验收所用 Chromium 支持。保存路径（`setSnapshot(data.snapshot)`）与换 session 路径走的是同一个重建 effect，故一并解耦 —— 本轮第 2 次运行的原值 `55.00` 正是上一轮保存响应写进 state 的值，放弃后仍能还原，即保存路径也未被污染。

**⑧ 结论（两条路径都拦截，产品意图达成）**：内层路由拦的是 React Router 的编程式导航 —— `BudgetWorkbook.jsx:243-247` 覆写 `window.history.pushState` 并 `window.confirm('有未保存的修改，确定离开吗？')`；`navigate()` 最终调用的就是这个被覆写的方法，故点「返回预算表编辑器」弹出的是**原生 confirm**（不是自定义弹窗），Playwright 侧同样以 `dialog` 事件捕获。

> ✅ **浏览器后退键已拦截（修复 `5c766b5`）**：原实现只覆盖 `beforeunload` + `pushState`，后退键走 `popstate`，两者都拦不到 —— `popstate` 不经过 `pushState`，SPA 内导航也不触发 `beforeunload`。先实测复现（不是推断）：有脏数据时 `page.go_back()`（SPA 同文档历史遍历）**无 dialog**、URL 由 `/agent/14/workbook` 变回 `/agent/14/budget`、组件随之卸载（`保存修改（1）` 按钮消失）⇒ 静默丢改动成立。
>
> **修复方式 = 哨兵条目**（`BudgetWorkbook.jsx` 的离开确认 effect）：`popstate` 触发时历史已经移动、`BrowserRouter` 自己也在监听 `popstate` 并已按上一个路由渲染，「取消」不掉既成事实，故 `dirty` 变非空时立刻在当前位置之上压一条**同 URL** 条目（React Router 渲染同一路由 ⇒ 组件不卸载、脏数据还在），后退先落回它，拦截才有得谈；`popstate` 里 confirm：**取消**重压哨兵留在本页（下次后退仍会拦），**确认** `history.go(-1)` 跨过哨兵真正离开。自压哨兵必须用保存下来的 `originalPush` —— 用被覆写的那个会把「压哨兵」变成又一次拦截，形成「取消→弹窗→取消」死循环；`history.go` 走历史遍历、不经过 `pushState`，故确认离开时不会二次弹窗。
>
> 复验（`/tmp/t6/verify6.py`，只在临时 session 14 上操作）：**确认路径**收到 `confirm` 且 message 恰为 `有未保存的修改，确定离开吗？`、URL 变为 `/agent/14/budget`；**取消路径** URL 仍为 `/agent/14/workbook`、脏数据计数仍 1、dialog 次数 1（再等 2.5s 读仍 1 ⇒ 无死循环，截图 `/tmp/t6/4a_cancel.png`）；取消后再按一次后退仍被拦（哨兵重压有效）。回归：无脏数据后退不弹窗、直接离开；`pushState`（「返回预算表编辑器」）与 `beforeunload`（`page.reload()`）两条路径不回归；「放弃修改」仍清零且网格还原（`d9565e0` 的修复）。
>
> ⚠️ **副作用（保留，未清理）**：History API 没有删除条目的能力，`dirty` 归零后这条同 URL 哨兵仍留在会话历史里 —— 用户下次按后退会先落回本页（URL 不变、看不出反应），**要多按一次后退才真正离开**。清理时不用 `go(-1)` 撤掉它：清理要判断「当前条目是否就是哨兵」，若前一条历史恰好也是本页，就会把用户刚确认的离开又拉回来，风险大于收益。
>
> 🔴 **哨兵条目堆叠：已实测复现并修复（本轮）**。`pushSentinel()` 原本在**每次** `hasDirty` false→true 时无条件执行；而「保存 / 放弃修改」只把 `dirty` 清零，历史里那条同 URL 哨兵**删不掉**（History API 无删除能力），于是「脏 → 放弃/保存 → 再编辑」会**又压一条**，历史里出现两条连续的同 URL 条目。实测（临时 session 14、SPA 内导航进入，`/tmp/t5/repro.py`）：放弃路径 `history.length` 4→5（第一个 dirty 周期 +1）→5→6（第二个周期**又 +1**），保存路径同样 5→6→7（+1）；此后 `history.back()` + `accept()` 只弹 **1 次** dialog、URL **仍是 `/agent/14/workbook`**、「放弃修改」按钮仍在（组件未卸载）⇒ **用户确认了离开却没离开、且没有任何提示**，要再按一次后退、再确认一次才真正离开。原先的测试只覆盖单次 dirty 周期（1 条哨兵，`go(-1)` 恰好落到 `/budget`），故未发现。
>
> **修复（`BudgetWorkbook.jsx` 离开确认 effect）**：① **防堆叠** —— 用跨 effect 重跑存活的 `sentinelArmedRef`（存「哨兵所在 URL」，换路由 / 换 session 后 URL 一变即自动失效）记录「哨兵就位的 URL」，已就位就不再压（拦截所需的「后退先落回本页」已满足）；⚠️ **如实说明（2026-09-14 改正）**：这里原本写成「记录『当前条目已经是哨兵』」，**与实现不符** —— 实现判的是「哨兵 URL === 当前 URL」，即「某处有哨兵」，而不是「当前条目就是哨兵」。这个错误判据就是下面 T4-4 的缺陷 C1，已修（`sentinelArmedRef` 已删除）；只有 cancel 分支仍重新压哨兵 —— 那条路径是后退截断前向条目后再压，本身不堆叠。② **确认必须真正离开** —— `popstate` 里把 `window.location.href` 与「本次 effect 守卫的 URL」比较：`go(-1)` 后若仍落在守卫 URL 上（跨过的是残留哨兵），继续后退直到 URL 变化，避免停在另一条同 URL 条目上。**终止性**：每次继续后退都让 `leaving` 自增并消费一条历史条目，历史条目有限，另有 `MAX_STEPS = 5` 上限兜底，不存在无界循环。
>
> 复验（`/tmp/t5/verify.py`，同样只在临时 session 14 上）：堆叠场景两个 dirty 周期合计只 **+1** 条历史条目，`back()` + `accept()` 后 dialog 数 **1**、URL 变为 `/agent/14/budget`、「放弃修改」按钮消失（组件已卸载）⇒ 一次确认即真离开；放弃路径与保存路径结果相同。回归全部不破：单次 cancel 留在本页 / 脏数据保留（计数仍 1）/ dialog 数 1（无死循环）；cancel 后再按一次后退仍被拦；无脏数据后退不弹窗、直接离开；`pushState`（「返回预算表编辑器」）弹 confirm、accept 后到 `/budget`；`beforeunload`（脏数据下 `page.reload()`，必须 `accept()`）照常弹窗（浏览器原生对话框，`message` 按规范为空串，不显示自定义文案）；「放弃修改」`dirty=0` 且网格还原为服务端原值（`d9565e0` 不回归）。

**未验证 / 待修**：⑧ 的「弹窗拦截」（含 `5c766b5` 补上的后退键）只在桌面 Chromium 上实测，未测触屏 / 移动端返回手势；哨兵残留条目导致的「多按一次后退」（见上）为已知副作用：修复堆叠后哨兵至多一条、确认离开不再被它拖住，但 `dirty` 归零后这条条目仍留在历史里、未被消除。**本轮（T4-4）新增未验证项**：① H1 的 JSON 回退分支**未在浏览器里实跑**（验收用的 Chromium 支持 `structuredClone`，该分支不成立）；② H2 的 `replaceState` 路径**未测**（今天无丢数据路径，只记不改）；③ C1 的修复只在桌面 Chromium 上验过，触屏 / 移动端返回手势仍未测。

### T4-4 缺陷 C1（哨兵去重错位 → 脏数据静默丢失）修复记录（2026-09-14）

审查者实测复现，本轮修复（`a135c97` `fix(preview): 哨兵去重改为判断当前条目, 修脏数据静默丢失 (C1)`）。全程只在**临时 session 14**（从 13 逐行克隆）上操作，结束删除；**session 13 全字段（含主键）比对 `IDENTICAL`**，全库残留扫描只查真正的会话外键列（`agent_messages.session_id` + 四张子表的 `agent_session_id`）**为 0**。脚本 `/tmp/t4c/{clone,cleanup}.py`、验收 `/tmp/t7/{run,residual_scan}.py`，结果 JSON `/tmp/t7/result_{before,after}.json`（均未提交）。**2 次 Playwright 运行**：1 次复现（修复前）+ 1 次复验（修复后，含 8 项回归矩阵）。

**缺陷**：去重条件把「**某处**有哨兵」当成了「**当前条目就是**哨兵」—— 原实现判的是 URL（`sentinelArmedRef.current !== guardedHref`），不是当前位置。

**实测失败序列**（`before` / `after` 两次运行的同一脚本，「放弃修改」与「保存修改」两个变体结果一致；`len` = `history.length`）：

| 步骤 | before（缺陷） | after（修复后） |
|---|---|---|
| ① SPA 导航进入 workbook | `len=4`、当前条目无标记、`dirty=0` | 同左 |
| ② 编辑 → dirty | `len=5`（压哨兵 ✓）、`sentinelArmedRef=<workbook URL>` | `len=5`、`history.state.__wbSentinel=true` |
| ③ 「放弃修改」/「保存修改」 | `len=5`（哨兵残留）、ref **仍指向本页 URL**（从不清理）、`dirty=0` | `len=5`、当前条目仍是哨兵、`dirty=0` |
| ④ 干净时按一次后退 | 无 dialog、URL 不变、`len=5` ⇒ **当前位置退到哨兵下面那条同 URL 的真实条目** | 同左（标记留在前向条目上，位置退到未标记条目） |
| ⑤ 再次编辑 | `dirty=1`，但**不压新哨兵**（`len` 仍 5：判据的 URL 仍相等） | **当前条目被重新打上哨兵标记**（`onSentinel` false→true） |
| ⑥ 后退 + 取消 | **`dialogs=[]`（连窗都不弹）**、`url=/agent/14/budget`、脏数据按钮消失（组件已卸载）⇒ **脏数据静默丢失** | `dialogs=[{type:confirm, message:有未保存的修改，确定离开吗？}]`、`url` 仍含 `/workbook`、`dirty=1`、按钮仍在 |

失败形态比 T4-3 修的堆叠更坏：不是「确认后没离开」，而是**连确认窗都不弹** —— 后退落到不同路由时 React Router 在同一次 `popstate` 派发内就完成卸载，我们的监听器在派发中被 `removeEventListener`，按 DOM 规范不再被调用。⇒「哨兵必须始终紧邻当前条目」是**正确性不变量**，不是优化项。

**修复**：哨兵在 `history.state` 里打 `__wbSentinel` 标记，去重改为判断**当前条目**是否哨兵（`onSentinel()` 读 `window.history.state?.[SENTINEL] === true`）；判据用**值比较**（flag）而非对象 identity（`pushState` 的 state 走结构化克隆，identity 不可靠）；打标记时用展开保留 `usr` / `key` / `idx` / `masked`。`sentinelArmedRef` 因此**已删除**（判据不再依赖它），`leaving` 循环里那句 `sentinelArmedRef.current = null` 一并删除（它只为该 ref 服务；现在「下一轮是否压哨兵」由 `onSentinel()` 读当前条目决定）。`cancel` 分支仍无条件 `pushSentinel()`（后退截断前向条目后再压，本身不堆叠 —— 未改）。

**依据（本轮自读 RR 源码确认，不是采信行号）**：`node_modules/react-router/dist/development/chunk-5KNZJZUH.mjs:128-143`，`createBrowserHistory` → `createBrowserLocation` 只读 `globalHistory.state?.masked`、`globalHistory.state.usr`、`globalHistory.state.key`，pathname / search / hash 直接取 `window.location`（`:131`）⇒ 多一个顶层键对 RR 不可见。

**③ 哨兵对 RR 不可见的实测**（压哨兵前 → 后，两个变体一致）：`state.usr` 不变、`state.key` 不变、`state.idx` 不变（`state` 的键只是多了一个 `__wbSentinel`）；容器 DOM 未换、`FUniver` API 对象未换、Univer 实例未重建（容器上的重建计数未变）⇒ 无重渲染、无卸载。

**⑤ 的 `len +1` 判据与实测不符（如实记录）**：控制方给的判据是「⑤ 压了新哨兵 ⇒ `len` +1」。实测修复后 ⑤ 的 `len` **没有** +1（仍 5），但当前条目**确实**被重新打上哨兵标记（`onSentinel` false→true）。原因：④ 的后退把位置停在未标记条目上，残留哨兵退到了**前向**位置，而 `pushState` 会先截断前向条目再入栈 ⇒ 压一条、删一条，`history.length` 不变。⇒ 本序列里 `len` 不是有效判据（`before` 的 `len` 同样不变，却是真的没压）；有效判据是「当前条目是否哨兵」+ ⑥ 端到端结果。首次编辑（②，无前向条目）的 `len` 4→5 则如预期 +1。

**回归矩阵（8 项全 PASS，`after` 运行，逐项见 `/tmp/t7/result_after.json`）**：M1 单次 dirty→后退→cancel：留在本页、`dirty=1`、dialog 数 1（再等 2.5s 仍 1，无死循环）；M2 cancel 后再按后退仍被拦；M3 两个 dirty 周期（放弃 / 保存两个变体）累计历史条目只 **+1**、`back()+accept()` 一次确认即真离开（URL 变 `/agent/14/budget`、脏数据按钮消失）；M4 无脏数据后退不弹窗、直接离开；M5 `pushState` 路径（点「返回预算表编辑器」）弹 confirm 且 message 恰为 `有未保存的修改，确定离开吗？`、accept 后到 `/budget`；M6 `beforeunload` 路径（dirty 下 `reload()` + `accept()`）弹原生窗（`message` 按规范为空串）；M7 「放弃修改」`dirty=0` 且网格还原原值（`64.00 → 68.00 → 放弃 → 64.00`）。

**H1 `structuredClone` 回退（P2）**：改为 `typeof structuredClone === 'function' ? structuredClone : (o) => JSON.parse(JSON.stringify(o))`。Vite 的 `target` 只降级语法、不注入运行时 API polyfill，仓库既无 `browserslist` 也无 `@vitejs/plugin-legacy` ⇒ 不能假设 `structuredClone` 存在（Chrome < 98 内核的 iframe/webview 里整页功能不可用）；前提是快照就是 `GET /preview` 的纯 JSON（无 Date / Map / 循环引用），JSON 往返逐字段等价。

**H2 `replaceState` 未覆盖（P2，只记不改）**：`window.history.replaceState` 与 RR 的 `navigate(x, { replace: true })` **不弹确认** —— 本 effect 只覆写 `pushState`、只监听 `popstate`。当前唯一实例是 `App.jsx:22` 的 `<Navigate to="/login" replace />`（token 失效，本来也要卸载），今天没有丢数据路径；已在代码注释里标为**已知未覆盖**，本轮不去实现 `replaceState` 拦截。

**上一轮的三次运行**（均未改动产品代码）：①探路因 `getName` 不存在而崩（`FWorksheet` 只有 `getSheetName`）；②正式因脚本在 ⑥ 的断言而崩；③采到 ⑥ 证据后在 `reload` 超时中断 —— 当时用了 `dismiss()`，会取消导航把 reload 卡死，应改用 `accept()`。**本轮 2 次运行**完成 ⑥ 复验 + ⑧ 两条路径 + ⑨，三项均 PASS（第 1 次运行的判据里「实例是否重建」一度用 `wb.getId()` 判定，但该值是快照 id、重建后不变，属判据写错；改用「在 FUniver API 对象上打戳」判定后重跑）。

- `84e282b` 与浏览器验证版本的两处差异（删临时调试日志、底色判定改为经 `snapshot.styles` 解析 style id）：本轮已顺带验证 —— 矩阵外底纹在浏览器里正常渲染（`03`/`04`/`06` 截图）。
