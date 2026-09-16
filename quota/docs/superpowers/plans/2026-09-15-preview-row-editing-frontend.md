# 在线预览行级编辑（前端）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 `/agent/:id/workbook` 预览页的网格外加上行级操作（插入 / 删除 / 上移 / 下移），插入时由服务端自动带出参照库字段，并把前端 E2E 场景入库。

**Architecture:** 交互全部在网格外（操作条 + 选择对话框）；写库、顺序重排、整体重建**全部由服务端完成**（`POST /sessions/{id}/preview/rows`，已在计划 1 交付）。前端只做三件事：读当前选区定位"选中行"、构造请求、拿响应里的新快照**整体替换**（复用现有 `renderKey` 重建机制）。坐标漂移因此对前端完全透明。

**Tech Stack:** React 19 + antd 6 + Univer 0.25.1（facade）+ axios；E2E 用系统 `python3` 的 pytest 9 + Playwright 1.59（**不引入任何新的 Node 依赖**）。

**设计文档：** `quota/docs/superpowers/specs/2026-09-15-preview-row-editing-design.md`（已确认）
**计划 1（后端）：** `quota/docs/superpowers/plans/2026-09-15-preview-row-editing-backend.md`（✅ 10 个 Task 全交付，243 passed）

---

## 0. 开工前必读（本计划的硬约束）

### 0.1 环境与命令

| 用途 | 命令 | 说明 |
|---|---|---|
| 后端测试 | `cd quota/backend && ./.venv/bin/python -m pytest tests/ -q` | 必须用 venv，系统 `python3` 缺依赖 |
| 前端静态检查 | `cd quota/frontend && npx eslint <文件…>` | **禁止跑 `vite build` 做验收**（带 Univer，慢且易超时） |
| E2E | `cd quota/e2e && python3 -m pytest -q` | 系统 `python3`（3.10.12）才有 playwright 1.59 |
| git | `cd /home/clawhelper/telechat-latest`（**git 根在 quota/ 上一级**） | 提交路径一律带 `quota/` 前缀 |

🔴 **绝不 `git add -A` / `git add .`**：`quota/data/quota.db` 被 git 跟踪，后端一启动就写它。**每次提交都显式列文件**。
🔴 **绝不 `git checkout -- quota/data/quota.db`**：HEAD 的 blob 是很旧的快照，checkout 会丢掉 session 12/13 的真实数据。

### 0.2 T0 已完成的实测结论（不要再猜、也不要重测）

探针脚本：`/tmp/t0_probe.py`；结论（真浏览器实测）：

1. **能读选区**：`FWorksheet.getSelection() → FSelection | null`（真实实现，非 mock）；`FSelection.getActiveRange()` / `getCurrentCell()` 可用
2. **行号全是 0 基**：`getRange('A20').getRow() === 19`
3. 🔴 **`onSelectionChange` 挂在 `FWorkbook` 上**（不在 `FWorksheet`），回调参数是**裸 `IRange[]`**（元素是 `constructor.name === 'Object'` 的普通对象，**没有 `getRow()`**），且**不能用来定表**：
   - ⚠️ **订正**：原写"不带 sheet 维度"**不准确**。Task 3 实测：**鼠标点击**路径下元素**带** `unitId` / `sheetId`（形如 `{startRow, startColumn, endRow, endColumn, rangeType, unitId, sheetId}`），**方向键**路径下则不带。但即便带着，它是 **`sheetId`（如 `sheet7`）不是表名**，而 `coord_map` 是按**表名**索引的 ⇒ **仍然必须用 `getActiveSheet().getSheetName()` 现读**。（这正是"回调只当'选区可能变了'的信号"的理由。）
4. 🔴 `getRange` 多参签名是 **`(row, column, numRows, numColumns)`**，不是 end 语义
5. **触发条件（Task 3 已用对照实验修正 T0 的误判）**：只有**真实用户交互**（鼠标点击、方向键）与**订阅注册时的初始补发**会触发；**程序化 `activate()` 不触发**。
   - T0 当时把 `P4a_afterActivate: 1` 读成"程序化 activate 会触发"，实际那次是**订阅自身在注册后补发的一次**。Task 3 的对照实验：订阅后**静置无交互** → `after=1`（补发）；随后 `getRange('B33').activate()` → `count=0`（**不触发**）。
   - ⚠️ **但这不影响 E2E（Task 3 已解决）**：程序化 `FRange.activate()` 虽然不派发 `selectionMoveEnd$`，**却会派发命令事件 `sheet.operation.set-selections`**（Task 3 实测；并用"**注释掉监听 → `probe.row` 停在旧值 5、而 facade 已是 20** → 恢复后变 20"的因果对照证实）。组件已订阅该命令 ⇒ **Task 7/8 的 `helpers.activate_row()` 直接用 facade 程序化设选区即可，不需要任何键盘微动**。
   - 附带实测：该命令在**鼠标点击 / 方向键 / 拖拽 / 切表 / 程序化 activate** 下**都会派发**（拖拽时甚至每步 move 一次）⇒ 订阅它之后，选区状态在"所有设置选区的路径"下都准确，不再只对用户手势准确。
6. 🔴 **切表/首次挂载时，同步读选区会拿到 `null`**（Task 3 实测）：`ActiveSheetChanged` 派发期间 `getSelection().getCurrentCell()` 与 `getActiveRange()` **都是 null**（用 `params.activeSheet` 直读也一样），下一拍才有值（新表默认是 A1）。⇒ 这两处的读选区必须**延后一拍**（`setTimeout(…, 0)` + 复用 effect 里已有的 `cancelled` 守卫）。
6. **初始 active sheet 是「参数表」，不是表三甲**（工作簿共 15 张表）

⇒ 两条由此确定的实现约束：**行号必须在回调里用 facade 现读**（不能信回调参数）、**操作条必须按当前激活表名开关**。

### 0.3 后端契约（已核实，逐字取自源码）

**端点**：`POST /api/agent/sessions/{id}/preview/rows`

请求体（`backend/app/api/agent.py:1050-1060` 的 `PreviewRowRequest`）：

```jsonc
{ "op": "insert", "sheet": "表三甲", "after_record_id": 96, "quota_no": "TSY3-031" }
{ "op": "insert", "sheet": "表四主材", "after_record_id": 214, "supply_type": "甲供材料" }
{ "op": "insert", "sheet": "集成工作量细表", "after_record_id": 31, "work_item": "…", "attr": "新增" }
{ "op": "insert", "sheet": "表四设备", "after_record_id": 52 }
{ "op": "delete", "sheet": "表三甲", "record_id": 96 }
{ "op": "move",   "sheet": "表三甲", "record_id": 96, "direction": "up" }
```

响应：`{snapshot, editable, coord_map, applied: true, generated_at}` —— 与 `GET /preview` 同形（`agent.py:1264-1270`）。

**五张表的 sheet 名（严格一致，`agent.py:731-737`）**：`表三甲` / `表三丙` / `表四主材` / `表四设备` / `集成工作量细表`。

🔴 **错误体两种形态不一致（真实陷阱）**：

| 端点 | 400 形态 |
|---|---|
| `/preview/rows` | `{"detail": {"rejected": [{"code": …}]}}`（`HTTPException(400, detail={…})`） |
| `/preview/save` | `{"rejected": [...], "detail": "…"}`（顶层，`JSONResponse`，`agent.py:1340-1346`） |

⇒ 前端**必须同时兼容两种**，否则行操作报错时 `detail` 是个对象、提示会变成 `[object Object]`。

**`rejected[].code` 全集**（前端要映射成中文）：

| code | 出处 | 含义 |
|---|---|---|
`unknown_sheet` | `agent.py:1207` | 该 sheet 不在五张表内 |
`missing_record_id` | `agent.py:1228` | delete/move 没带 record_id |
`unknown_record` | `preview_rows.py:53` | record_id 不在本表（含陈旧快照） |
`missing_segment` | `preview_rows.py:104` | insert 分段表缺分段字段 |
`bad_direction` | `preview_rows.py:127` | move 方向不是 up/down |
`bad_op` | `preview_rows.py:142` | 未知 op |
`missing_quota_no` | `agent.py:1117` | 表三甲/三丙 insert 没带 quota_no |
`quota_not_found` | `agent.py:1071` | 定额编号在参照库不存在 |
`missing_supply_type` | `agent.py:1123` | 表四主材 insert 没带 supply_type |
`unknown_category` | `agent.py:1143` | 表四设备锚点行没有大类（**不猜**） |
`missing_work_item` | `agent.py:1155` | 集成细表 insert 没带 work_item |
`workload_unresolved` | `agent.py:1098` | 集成细表解析不出单位工日（**透传 message**，可能是"多命中需消歧"） |
`insert_not_supported_yet` | `agent.py:1046/1168` | 防御性分支，当前不可达 |

**`coord_map` / `editable` 结构**（`budget_workbook.py:275-284`）：

```jsonc
// coord_map["表三甲"]["20"] = { "record_id": 96,        ← 预填行的 record_id 为 null
//                              "cols": { "B": "quota_no", "C": "quota_name", … } }
// editable["表三甲"]["20"] = ["B", "C", "D", …]           ← 只有可编辑列的字母，公式列不在其中
```

行号是**插行后的最终行号、1 基**，与 Univer 的 0 基行号差 1（=> `coordMap[sheet][String(row0based + 1)]`）。

**表四主材的供货类型取值**（`frontend/src/components/EditableMaterialTable.jsx:8`）：`['甲供材料', '乙供材料', '自购']`。
⚠️ 后端按 `supply_type` 的**值分两段**（甲供 / 乙供），`自购` 会被后端当作非甲供那一段 —— 前端只负责原样回传，不做段推断。

**集成细表的选项来源**：`GET /api/agent/integration-workload/options` → `{categories: [{category, work_items: []}], attrs: []}`（`frontend/src/lib/api/integrationWorkload.js:21-24` 已封装为 `getWorkloadOptions()`）。

### 0.4 关键词检索接口（表三甲/三丙）

`GET /api/agent/budget-entries/quota-search?q=<kw>&budget_type=<construction|instrument>&limit=30`
（`backend/app/api/budget_entries.py:187-210`，**已支持按 `quota_no` 模糊匹配**——计划 1 的 D1 修复）

响应元素：`{quota_no, quota_name, unit, skilled_days, unskilled_days, machines: []}`。
⚠️ 前端现有调用点（`EditableBudgetTable.jsx:45-64`）用的就是这套字段名，**照抄它**。

### 0.5 两条本计划确定的实现期决策（spec 未覆盖 / 内部不一致，依据见括号）

**决策 A —— `after_record_id: null` 必须真的可达（否则"空表插第一行"做不到）。**

spec §8.1 要求"不是数据行则按钮禁用"，而 §6.2 用 `after_record_id: null` 表示"插到最前"。若把 §8.1 读成"没有选中数据行就一律禁用"，`null` 就**永不可达** —— 这不是理论问题：**集成工作量细表在 session 13 里是 0 行**（`coord_map` 只登记有数据行的表，所以该表根本没有键），用户将**无法插入第一行**。

处置（按"该表当前有没有数据行"分两种）：

| 情形 | 插入 | 删除 / 上移 / 下移 |
|---|---|---|
选中了一行数据 | `after_record_id = 该行 record_id` | 可用 |
该表**一行都没有**（`coord_map[sheet]` 缺失或为空） | 表三甲 / 表三丙 / 集成细表 / 表四主材 ⇒ `after_record_id = null`（插到最前；表四主材是"追加到该段末尾"，段为空即段起点） | **禁用**（没有行可删/可移） |
表里有行但没选中数据行 | **禁用** + 提示选中一行 | **禁用** + 提示选中一行 |

⚠️ **表四设备任何情况下都不接受 `null`**：后端要继承锚点行的大类，无锚点直接 400 `unknown_category`（spec §7.2 的"不猜"）。所以该表在"一行都没有"时**也不可插入**，提示"表四设备需要先有一行已有设备"。

⇒ 由此定下一条判断规则：**"能不能插入"看 `hasAnchor || 该表没有 DB 记录`（表四设备除外）；"能不能删/移"看 `hasAnchor`。**

🔴 **订正（Task 4 实测发现）："整表为空"的判据必须是"有没有 `record_id` 非 null 的行"，不是"`coord_map` 有没有键"。**
`coord_map` 里会有 **`record_id: null` 的预填显示行** —— session 13 的**集成工作量细表在 DB 里是 0 行**，但 `coord_map['集成工作量细表']` **有 10 行、`record_id` 全是 `null`**（生成器派生的展示行）。若用"`coord_map` 有键"当判据，`hasAnyRow` 为真、`hasAnchor` 为假 ⇒ **插入被永久禁用**，上面那条"无锚点插入"的分支**永远走不到**（Task 6 的细表插入会直接卡死）。
⇒ 判据改为 **`hasAnyRecord(coordMap, sheet)` = 「存在 `record_id` 为整数的条目」**，插入条件 = `hasAnchor || !hasAnyRecord(...)`。
⇢ **对 Task 6 的连带影响**：(a) 细表插入的锚点只能是 `null`（预填行没有 `record_id`，不能当锚点）；(b) ✅ **已实测（Task 4 修复轮）：预填行与 DB 行是 either/or，不叠加** —— 见文末「落地记录 · Task 4」的探查结果。

🔴 **产品级现象（Task 6 必须先处置）**：细表在 DB 空时有 **10 条预填显示行**；插入**第一条**真实记录后，这 10 行**整体消失**，表里只剩那 1 条真实行（根因 `budget_workbook.py:222-235`：`_wl_payload = 真 DB 行 if _wl_rows else prefill_workload_entries(...)`）。用户视角是"我插了一行，另外 9 行没了"。

#### 预填行到底是什么（2026-09-16 查证）

**代码里叫「预填（prefill）」，不叫"建议行"。** `prefill_workload_entries()`（`backend/app/api/integration_workload.py:141-198`）：

- **来源**：`agent_sessions.equipment_confirmed` —— 本次分析**已确认的设备清单**。session 13 实测：清单里 **10 台设备、全部 `include_in_budget`** ⇒ 正好 10 条预填行。
- **每台设备 → 一行**：`device_name` / `quantity` / `unit` 直接来自设备；`work_item` 由 `equipment_type` 映射到参照库 `IntegrationWorkQuota` 的 `(item_name, grade)` 查出；`attr` 由 `purchase_status` 推（`new`→新增、否则→利旧搬迁；`switch_card`→扩容）；`unit_days = base_days × 属性系数`。
  ⚠️ 该函数注释说 `optical_module` 等"跳过"，**实际只是跳过查参照库**，行**照样 append**（`work_item` 留空）—— 所以"设备数 = 行数"。
- **不落库**：纯粹派生，`coord_map` 里登记为 `record_id: null`。
- **存在理由**（`budget_workbook.py:211-212` 注释）：避免"用户没点保存就下载，细表空白"。
- **either/or**：只有"细表 DB 无任何录入"时才显示预填；一旦 DB 有行，预填整体让位。

#### 🔴 这**不是**产品口味问题，而是**两个端点行为不一致**（按 D3 应统一）

既有的 **D3 原则**（`agent.py:875-905` `_materialize_workload_prefill`）写得很清楚：

> 「用户编辑预填行 ＝ 用动作声明"这些行有效"，不落库会导致"改了却不生效"」⇒ `/preview/save` 在"错误**全部**来自细表预填行"时，会**先把整批预填落库**（复用该表 bulk-upsert），再重算坐标、重新校验同一批改动。

⇒ 同一个"用户认可这批草稿"的动作：
- `/preview/save`（**改**预填行）→ 落 **10** 行 ✅
- `/preview/rows`（**插入**一行）→ 落 **1** 行 ⇒ 另外 9 条预填无声消失 ❌（**不一致**）

**建议（推荐做法）**：让 `/preview/rows` 在细表上也走 D3 —— **DB 无录入时，先 materialize 预填集，再执行行操作**。这样"插入"会把 10 条草稿一起转正、再插入新行，用户不会丢东西。
- 连带要定：**锚点解析**（用户选中的是预填行，没有 `record_id`）。可行做法：按预填列表下标解析 —— materialize 前先在预填列表里定位该行下标，materialize 后取同下标的新 `record_id` 作为锚点。
- 同样的问题也适用于**删除/移动预填行**：目前前端把"选中预填行"直接禁用并提示「该行是预填显示行（尚未落库），不能删除或调序」——若采纳 D3 统一，这两类操作也应可用（先 materialize 再执行）。
- **另一条更省事的路**：不统一，但在细表插入/编辑前**明确提示**"预填的 N 条建议行将转为正式行"（把它变成用户知情的动作）。

**这是一笔后端改动（`preview_row_op`）**，不在本前端计划的 Task 5–8 范围内 —— 需用户裁定：**现在补 D3 一致性**（推荐，能同时消掉"9 行消失"），还是**先按第 6 条提示收着**。

✅ **用户裁定（2026-09-16）：不做 D3 统一，也不为预填行做任何挽留设计。** 原话要点："这个本来就只是之前测试用的案例，根本不用留什么预填行"。
- ⇒ Task 6 的细表插入**照原设计**走 `after_record_id: null`（插到最前），**不加**"预填将转正"的提示；预填行消失就消失。
- ⚠️ 一个如实记录的事实（**不改结论**）：预填并非只在 session 13 出现 —— 实测 session **1 / 10 / 11**（其他用户的会话）同样是"有已确认设备 + 细表 DB 0 行"，也会出现预填行。也就是说预填是**通用逻辑**而非本条测试数据独有；但按裁定，不为它做挽留/提示。
- 连带影响：前端对"选中预填行"的现行为（删/移禁用 + 文案「该行是预填显示行（尚未落库），不能删除或调序」）**保持不变**——这与裁定一致（预填行本来就不该被当成正式行操作）。

**决策 B —— 错误提示的展示形态。**
按钮**真的 `disabled`**，同时把禁用原因用**常显的次要文字**写在操作条右侧（不用 Tooltip：E2E 要断言这段文案，常显文本最稳、也更容易被用户看到）。

### 0.6 文件结构（本计划新增 / 修改的全部文件）

| 文件 | 动作 | 职责 |
|---|---|---|
`quota/frontend/src/lib/univer/setup.js` | 修改 | DEV-only 常驻 `window.__univerAPI`（spec §8.3 / D11） |
`quota/frontend/vite.config.js` | 修改 | `/api` 代理 target 支持 `VITE_API_TARGET` 覆盖（E2E 隔离用） |
`quota/frontend/src/lib/api/preview.js` | 修改 | 新增 `rowOp()` |
`quota/frontend/src/lib/preview/rowOps.js` | **新建** | 纯函数：表名常量 / 文案映射 / 错误解析 / 选中行定位 / 请求体构造 |
`quota/frontend/src/components/PreviewRowToolbar.jsx` | **新建** | 操作条（插入 / 删除 / 上移 / 下移 + 禁用原因 + 供货类型选择） |
`quota/frontend/src/components/QuotaPickerModal.jsx` | **新建** | 表三甲/三丙的定额关键词检索对话框 |
`quota/frontend/src/components/WorkItemPickerModal.jsx` | **新建** | 集成细表的"集成内容 + 属性"选择对话框 |
`quota/frontend/src/components/BudgetWorkbook.jsx` | 修改 | 选区跟踪 + 行操作执行 + 脏数据拦截 + 对话框挂载 |
`quota/e2e/pytest.ini` | **新建** | E2E 的 pytest 配置（与后端 `pytest.ini` 隔离） |
`quota/e2e/conftest.py` | **新建** | 隔离后端 / 隔离前端 / 浏览器 / 登录态 / HTTP 客户端 fixture |
`quota/e2e/helpers.py` | **新建** | token 签发、等网格、设选区、读格值、读 coord_map |
`quota/e2e/run_e2e.sh` | **新建** | 一键跑（给不熟 pytest 的人用） |
`quota/e2e/README.md` | **新建** | 怎么跑、为什么这么隔离 |
`quota/e2e/test_row_ops.py` | **新建** | 行操作场景 |
`quota/e2e/test_edit_guards.py` | **新建** | 脏数据拦截 / 放弃修改 / 离开拦截 + C1 |

---

## Task 1: DEV-only `__univerAPI` + 可覆盖的 API 代理

**为什么先做这个**：`spec §8.3 / D11` 要求消除"忘记还原临时钩子"的风险（本项目已多次因为临时挂 `window.__univerAPI` 而险些提交临时代码）；`VITE_API_TARGET` 是 Task 7 起隔离前端的前提。两者都是无 UI 的基建，一起提交。

**Files:**
- Modify: `quota/frontend/src/lib/univer/setup.js:80-83`
- Modify: `quota/frontend/vite.config.js:9-15`

- [ ] **Step 1: 在 `setup.js` 挂 DEV-only 钩子**

打开 `quota/frontend/src/lib/univer/setup.js`，把结尾的

```js
  const univerAPI = FUniver.newAPI(univer);
  univerAPI.createWorkbook(snapshotUniverData);

  return { univer, univerAPI };
```

改成

```js
  const univerAPI = FUniver.newAPI(univer);
  univerAPI.createWorkbook(snapshotUniverData);

  // 仅供自动化测试（quota/e2e）读取 facade：读当前选区、读某格的值。DEV-only ——
  // 生产构建把 import.meta.env.DEV 静态替换为 false，整块被消除（spec §8.3 / D11）。
  // 为什么常驻而不是每次临时挂：本项目已多次因"忘记 checkout 还原临时钩子"而险些提交调试代码。
  if (import.meta.env.DEV) {
    devExposedUniver = univer;
    window.__univerAPI = univerAPI;
  }

  return { univer, univerAPI };
```

同时在**模块作用域**（`createUniverInstance` 的 JSDoc 之前）加：

```js
/** DEV 观测面：最后一次挂到 window 的那个 Univer 实例（用于判断该不该清指针） */
let devExposedUniver = null;
```

并把 `disposeUniver` 改成：

```js
/** 销毁实例，释放 canvas 与事件监听 */
export function disposeUniver(univer) {
  if (univer && typeof univer.dispose === 'function') {
    univer.dispose();
  }
  // DEV 观测面：按**实例**判身份，不是比全局指针 —— 指针变量与实例变量永远同进同出，
  // 那样的判据等价于 Boolean(window.__univerAPI)，晚到的 dispose 会误删新实例的指针。
  if (import.meta.env.DEV && devExposedUniver === univer) {
    delete window.__univerAPI;
    devExposedUniver = null;
  }
}
```

> 🔴 **上面"按实例判身份"不是可有可无的讲究**：本计划初稿写的是 `devExposedAPI === window.__univerAPI`，
> 而这两个变量永远成对赋值、成对清空 ⇒ 那个判据**恒等于 `Boolean(window.__univerAPI)`**，
> **不含"是哪一个实例"的信息**，晚到的 dispose 会删掉新实例的指针。
> 详见文末「落地记录 · Task 1」的审查发现。
> 另外 JSDoc 里的 DEV 说明要放在**第一个 `@param` 之前**（夹在 `@param` 与 `@returns` 之间会被
> 多数 JSDoc 解析器当作上一个 `@param` 的行内续行）。

- [ ] **Step 2: 让 vite 的 `/api` 代理 target 可被环境变量覆盖**

把 `quota/frontend/vite.config.js` 的 `proxy` 段

```js
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
```

改成

```js
    proxy: {
      '/api': {
        // 默认仍是本机 8000，日常开发行为完全不变。
        // quota/e2e 用 VITE_API_TARGET 把它指向隔离后端（独立 DATA_DIR 的副本库），
        // 这样浏览器里的前端与真后端同源同代理语义，而写的是副本、不碰真实数据。
        target: process.env.VITE_API_TARGET || 'http://localhost:8000',
        changeOrigin: true,
      },
    },
```

同时在 `vite.config.js` **文件顶部**加一行（`vite.config.js` 由 Node 加载，`process` 在此合法）：

```js
/* global process */    // eslint.config.js 只声明了 globals.browser，这里显式放行 process
```

- [ ] **Step 3: 静态检查**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx eslint src/lib/univer/setup.js vite.config.js
```
Expected: 无输出（eslint 成功即静默）。

⚠️ **若报 `'process' is not defined (no-undef)`**：`frontend/eslint.config.js:10-19` 对 `**/*.{js,jsx}` 只声明了 `globals.browser`，而 `vite.config.js` 是 Node 加载的。按上面那行 `/* global process */` 做**文件级**豁免即可；**不要去改 `eslint.config.js`**（那会给所有前端文件放开 node globals，代价大于收益）。（本计划初稿漏了这一步，Task 1 实测才发现 —— 见文末「落地记录 · Task 1」。）

- [ ] **Step 4: 运行时确认钩子生效（真浏览器）**

先确认前端 dev server 在跑（不在就先起）：

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:5173/
```
Expected: `200`（若为 `000`，按 `MEMORY.md` 的启动命令拉起前端后再继续）

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/backend && export T0_TOKEN=$(./.venv/bin/python -c "
import jwt, datetime
print(jwt.encode({'username':'GPDI','exp':datetime.datetime.utcnow()+datetime.timedelta(hours=2)}, 'dev-jwt-secret-key', algorithm='HS256'))
" 2>/dev/null) && cd /tmp && python3 t0_probe.py > /tmp/t1_out.txt 2>&1; head -3 /tmp/t1_out.txt
```
Expected: 首行为 `[P1_basic] {"hasAPI": true, "hasWB": true, ...}` —— `hasAPI: true` 即说明钩子已常驻生效。**注意 v0 的 t0_probe 脚本里含"临时挂钩子"的注释，但钩子现在由源码提供，脚本本身不写源码**，无需还原任何东西。

- [ ] **Step 5: 提交**

```bash
cd /home/clawhelper/telechat-latest && git add quota/frontend/src/lib/univer/setup.js quota/frontend/vite.config.js && git commit -m "chore(web): __univerAPI 常驻 DEV-only (D11) + vite 代理支持 VITE_API_TARGET 覆盖"
```

---

## Task 2: API 封装 + 行操作纯函数层

**Files:**
- Modify: `quota/frontend/src/lib/api/preview.js`
- Create: `quota/frontend/src/lib/preview/rowOps.js`

- [ ] **Step 1: 先写纯函数层的自检（此时必然失败）**

`rowOps.js` 刻意**不 import React / antd / axios**，所以系统 `node` 能直接加载它做断言 —— 本项目前端没有测试框架（也**不引入新的 Node 依赖**），这是唯一能在 UI 之前把"错误解析 / 选中行定位 / 请求体构造"三条逻辑钉死的办法。

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/frontend && node --input-type=module -e "
import assert from 'node:assert/strict';
const m = await import('./src/lib/preview/rowOps.js');
assert.equal(m.parseRowOpError.length, 1);
console.log('rowOps 模块已存在');
"
```
Expected: FAIL —— `Cannot find module .../src/lib/preview/rowOps.js`

- [ ] **Step 2: 建 `rowOps.js`**

> 🔴 **本节下面的代码是初稿，不是最终实现。** 经两阶段审查后有 6 处实质修改（含两处 Important：
> `parseRowOpError` 的优先级会吞掉后端刻意透传的成因、以及 `/preview/save` 形态给出「未知错误」）。
> **最终以 `quota/frontend/src/lib/preview/rowOps.js` 为准**，差异清单见文末「落地记录 · Task 2」。

Create `quota/frontend/src/lib/preview/rowOps.js`：

```js
/**
 * 预览页行级操作的纯逻辑层（不发请求、不碰 React）。
 *
 * 单独成文件的两个理由：
 *   1. 这些映射/判据都踩过坑（错误体两种形态、0 基 vs 1 基、null 锚点），集中一处才好核对；
 *   2. 它不 import React/antd/axios ⇒ 可以被 `node --input-type=module` 直接加载做断言，
 *      在没有任何前端测试框架的前提下给这几条逻辑留下可执行证据。
 */

/** 支持行操作的五张表 —— 必须与后端 `_preview_rows_by_sheet` 的键逐字一致（agent.py:731-737） */
export const ROW_OP_SHEETS = ['表三甲', '表三丙', '表四主材', '表四设备', '集成工作量细表'];

/** 有"关键词检索 + 自动带出"的表（其余表插空行后手填） */
export const QUOTA_SHEETS = ['表三甲', '表三丙'];

/** 插入按钮文案（随活动表变化） */
export const ADD_LABELS = {
  表三甲: '添加定额',
  表三丙: '添加定额',
  表四主材: '添加主材',
  表四设备: '添加设备',
  集成工作量细表: '添加集成内容',
};

/** 表四主材的供货类型（取值与编辑器 EditableMaterialTable.jsx:8 一致） */
export const SUPPLY_TYPES = ['甲供材料', '乙供材料', '自购'];

/** 表四设备的插入是"继承锚点行大类"，锚点行必须有大类 ⇒ 没有数据行时不可插入 */
export const SHEETS_REQUIRING_ANCHOR = ['表四设备'];

/** 后端 `rejected[].code` → 中文提示。未收录的 code 退回后端 detail。 */
export const ERR_TEXT = {
  unknown_sheet: '这张表暂不支持行操作',
  missing_record_id: '请先在表格里选中一行',
  unknown_record: '该行已不存在（表格数据可能已被改动），请刷新后重试',
  missing_segment: '缺少供货类型，无法定位插入位置',
  bad_direction: '方向只能是上移或下移',
  bad_op: '未知的行操作',
  missing_quota_no: '请先选择一条定额',
  quota_not_found: '该定额在参照库里不存在',
  missing_supply_type: '请先选择供货类型',
  unknown_category: '锚点行没有设备大类，无法继承（表四设备只能挂在已有大类的行下面）',
  missing_work_item: '请先选择集成内容',
  workload_unresolved: '解析不出该集成内容的单位工日',
  insert_not_supported_yet: '该表的插入尚未支持',
};

/**
 * 选中行 → 该表的坐标台账条目 `{record_id, cols}`；不是数据行则 null。
 *
 * `row0based` 是 Univer 的 0 基行号（T0 实测 `A20` → 19），
 * 而 coord_map 的键是 openpyxl 的 1 基行号字符串 ⇒ 这里 +1 是**唯一**一处换算。
 */
export const rowEntryOf = (coordMap, sheetName, row0based) => {
  if (!sheetName || !Number.isInteger(row0based)) return null;
  return coordMap?.[sheetName]?.[String(row0based + 1)] || null;
};

/**
 * 该表在当前快照里有没有数据行。
 *
 * 用途很关键：`coord_map` 只登记**有数据行**的表（budget_workbook.py:280 会把空表
 * 整键删掉），所以「拿不到 coord_map[sheet]」= 这张表一行都没有。
 * 此时必须允许"无锚点插入"，否则集成工作量细表（session 13 里正是 0 行）
 * 永远插不进第一行 —— 详见本计划 §0.5 决策 A。
 */
export const hasAnyRow = (coordMap, sheetName) => (
  Object.keys(coordMap?.[sheetName] || {}).length > 0
);

/**
 * 构造 insert 请求体。
 *
 * `anchorId` 为 null 表示"没有锚点"：非分段表 = 插到最前；分段表（表四主材）
 * 后端的语义是"追加到该段末尾"（preview_rows.py:36-46）。表四设备不接受 null，
 * 调用方必须先禁用按钮（否则后端返回 unknown_category）。
 */
export const buildInsertPayload = (sheet, anchorId, extra = {}) => {
  const base = { op: 'insert', sheet, after_record_id: anchorId ?? null };
  if (QUOTA_SHEETS.includes(sheet)) return { ...base, quota_no: extra.quota_no };
  if (sheet === '表四主材') return { ...base, supply_type: extra.supply_type };
  if (sheet === '集成工作量细表') {
    return { ...base, work_item: extra.work_item, attr: extra.attr || '' };
  }
  return base; // 表四设备：无额外字段，新行继承锚点行大类
};

/**
 * 解析行操作失败的响应。
 *
 * ⚠️ 必须同时兼容两种形态（这是真实的契约不一致，不是防御性编程）：
 *   - `/preview/rows` → HTTPException(400, detail={"rejected": [...]}) ⇒ data.detail.rejected
 *   - `/preview/save` → JSONResponse(400, {"rejected": [...]})         ⇒ data.rejected
 * 只认其中一种时，另一种会退化成把整个对象塞进提示（界面上出现 `[object Object]`）。
 *
 * 返回 `{ codes, text }`：`codes` 去重后的 code 列表（供调用方分支），
 * `text` 是可直接展示的中文串（多条用「；」连接）。
 */
export const parseRowOpError = (error) => {
  const data = error?.response?.data;
  const rejected = Array.isArray(data?.rejected)
    ? data.rejected
    : Array.isArray(data?.detail?.rejected)
      ? data.detail.rejected
      : [];

  if (!rejected.length) {
    const detail = typeof data?.detail === 'string' ? data.detail : '';
    return { codes: [], text: detail || error?.message || '行操作失败' };
  }

  const codes = [...new Set(rejected.map((r) => r?.code).filter(Boolean))];
  const text = rejected
    .map((r) => ERR_TEXT[r?.code] || r?.detail || r?.code || '未知错误')
    .join('；');
  return { codes, text };
};
```

- [ ] **Step 3: 跑自检，确认纯函数行为正确**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/frontend && node --input-type=module -e "
import assert from 'node:assert/strict';
const m = await import('./src/lib/preview/rowOps.js');

// ① 选中行定位：Univer 0 基 → coord_map 1 基
const coordMap = { '表三甲': { '20': { record_id: 96, cols: { B: 'quota_no' } } } };
assert.deepEqual(m.rowEntryOf(coordMap, '表三甲', 19), { record_id: 96, cols: { B: 'quota_no' } });
assert.equal(m.rowEntryOf(coordMap, '表三甲', 18), null, '非数据行必须为 null');
assert.equal(m.rowEntryOf(coordMap, '表三丙', 19), null, '不能串表');
assert.equal(m.rowEntryOf(coordMap, '表三甲', null), null, '无选区必须为 null');

// ② 错误解析：/preview/rows 形态（detail 里包 rejected）
const rowsErr = { response: { data: { detail: { rejected: [{ code: 'unknown_record', detail: '记录 96 不在本表' }] } } } };
assert.deepEqual(m.parseRowOpError(rowsErr).codes, ['unknown_record']);
assert.match(m.parseRowOpError(rowsErr).text, /刷新/);

// ③ 错误解析：/preview/save 形态（顶层 rejected）—— 同一个函数必须也认
const saveErr = { response: { data: { rejected: [{ code: 'quota_not_found' }], detail: '1 处改动被拒绝' } } };
assert.deepEqual(m.parseRowOpError(saveErr).codes, ['quota_not_found']);
assert.equal(m.parseRowOpError(saveErr).text, '该定额在参照库里不存在');

// ④ 无 rejected 时退回字符串 detail，不能吐 [object Object]
assert.equal(m.parseRowOpError({ response: { data: { detail: '会话不存在' } } }).text, '会话不存在');
assert.equal(m.parseRowOpError(new Error('Network Error')).text, 'Network Error');

// ⑤ 多个 code 去重、多条文案连接
const multi = { response: { data: { detail: { rejected: [
  { code: 'missing_supply_type' }, { code: 'missing_supply_type' }] } } } };
assert.deepEqual(m.parseRowOpError(multi).codes, ['missing_supply_type']);

// ⑥ 请求体构造：五张表各取所需，且不带多余字段
assert.deepEqual(m.buildInsertPayload('表三甲', 96, { quota_no: 'TSY3-031' }),
  { op: 'insert', sheet: '表三甲', after_record_id: 96, quota_no: 'TSY3-031' });
assert.deepEqual(m.buildInsertPayload('表四主材', null, { supply_type: '乙供材料' }),
  { op: 'insert', sheet: '表四主材', after_record_id: null, supply_type: '乙供材料' });
assert.deepEqual(m.buildInsertPayload('表四设备', 52),
  { op: 'insert', sheet: '表四设备', after_record_id: 52 });
assert.deepEqual(m.buildInsertPayload('集成工作量细表', 31, { work_item: '交换机安装', attr: '新增' }),
  { op: 'insert', sheet: '集成工作量细表', after_record_id: 31, work_item: '交换机安装', attr: '新增' });

// ⑦ 空表判定 —— 决定"无锚点插入"是否可用（§0.5 决策 A）
assert.equal(m.hasAnyRow({ '表三甲': { '20': { record_id: 1 } } }, '表三甲'), true);
assert.equal(m.hasAnyRow({ '表三甲': { '20': { record_id: 1 } } }, '集成工作量细表'), false);
assert.equal(m.hasAnyRow({}, '集成工作量细表'), false);
assert.equal(m.hasAnyRow(undefined, '表三甲'), false);

// ⑧ 契约常量
assert.equal(m.ROW_OP_SHEETS.length, 5);
assert.deepEqual(m.QUOTA_SHEETS, ['表三甲', '表三丙']);
assert.ok(m.ROW_OP_SHEETS.every((s) => m.ADD_LABELS[s]), '每张表都要有插入按钮文案');
console.log('rowOps 自检全部通过');
"
```
Expected: `rowOps 自检全部通过`

- [ ] **Step 4: 给 `preview.js` 加 `rowOp()`**

把 `quota/frontend/src/lib/api/preview.js` 改成：

```js
/**
 * 预算表在线预览 API 封装。
 */
import api from '../../api';

/** 拉取某 session 的预算表 Univer snapshot（只读） */
export const getPreview = async (sessionId) => {
  const r = await api.get(`/agent/sessions/${sessionId}/preview`, { timeout: 120000 });
  return r.data;
};

/** 保存预览页的单元格改动 */
export const savePreview = async (sessionId, changes) => {
  const r = await api.post(`/agent/sessions/${sessionId}/preview/save`, { changes });
  return r.data;
};

/**
 * 行级操作（插入 / 删除 / 调序）。
 *
 * 响应与 `getPreview` 同形，外加 `applied` —— 服务端每次都会**整体重建**工作簿，
 * 调用方拿到后用 `snapshot/editable/coord_map` 整体替换即可，不要做局部合并
 * （行插入会让后续行号整体漂移，局部合并必然错位，spec §12 D2）。
 *
 * 超时放宽到 120s：与 `getPreview` 同一量级 —— 服务端要重新走一遍
 * build_budget_workbook（含插行与公式区间重写）。
 */
export const rowOp = async (sessionId, payload) => {
  const r = await api.post(`/agent/sessions/${sessionId}/preview/rows`, payload, { timeout: 120000 });
  return r.data;
};
```

- [ ] **Step 5: 静态检查**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx eslint src/lib/preview/rowOps.js src/lib/api/preview.js
```
Expected: 无输出。

- [ ] **Step 6: 提交**

```bash
cd /home/clawhelper/telechat-latest && git add quota/frontend/src/lib/preview/rowOps.js quota/frontend/src/lib/api/preview.js && git commit -m "feat(web): 行操作纯函数层（选中行定位/错误解析/请求体构造）+ rowOp API 封装"
```

---

## Task 3: 选区跟踪（哪张表、哪一行）

**Files:**
- Modify: `quota/frontend/src/components/BudgetWorkbook.jsx`（`useState` 区、Univer effect 内、effect 的 disposables）

- [ ] **Step 1: 加选区 state**

在 `BudgetWorkbook.jsx` 里，紧跟 `const [renderKey, setRenderKey] = useState(0);`（约 `:208`）之后插入：

```js
  /**
   * 当前活动表名 + 选中行（**1 基**，与 coord_map 的键一致；null = 没读到选区）。
   *
   * ⚠️ 行号必须在这里用 facade **现读**，不能取 `onSelectionChange` 的回调参数：
   * 那个回调给的是裸 `IRange`（`constructor.name === 'Object'`，**没有 `getRow()`**），
   * 且**不带 sheet 维度**（T0 实测，见本计划 §0.2）。回调只当"选区可能变了"的信号。
   */
  const [selection, setSelection] = useState({ sheetName: null, row: null });
```

- [ ] **Step 2: 在 Univer effect 里读选区并订阅变化**

在同一个 effect 内，找到这段（约 `:402-404`）：

```js
      const sheetIdToName = new Map(
        Object.entries(snapshot.sheets || {}).map(([id, s]) => [id, s?.name])
      );
```

在它**之后**插入：

```js
      /** 现读当前选区（活动表名 + 主格行号，1 基）。读不到就给 null，绝不猜行号。 */
      const readSelection = () => {
        const wb = univerAPI.getActiveWorkbook?.();
        const ws = wb?.getActiveSheet?.();
        const sheetName = ws?.getSheetName?.() || null;
        const cell = ws?.getSelection?.()?.getCurrentCell?.() || null;
        const row = Number.isInteger(cell?.actualRow) ? cell.actualRow + 1 : null;
        // 选区移动非常频繁：值没变就返回原对象，React 会跳过这次重渲染
        setSelection((prev) => (
          prev.sheetName === sheetName && prev.row === row ? prev : { sheetName, row }
        ));
      };
```

再把该 effect 结尾的 `disposables` 赋值（约 `:458-465`）从

```js
      disposables = [
        univerAPI.addEvent(univerAPI.Event.BeforeCommandExecute, handler(false)),
        univerAPI.addEvent(univerAPI.Event.CommandExecuted, handler(true)),
        univerAPI.addEvent(univerAPI.Event.ActiveSheetChanged, (params) => {
          const id = params?.activeSheet?.getSheetId?.();
          if (typeof id === 'string') activeSheetIdRef.current = id;
        }),
      ];
```

改成

```js
      disposables = [
        univerAPI.addEvent(univerAPI.Event.BeforeCommandExecute, handler(false)),
        univerAPI.addEvent(univerAPI.Event.CommandExecuted, handler(true)),
        univerAPI.addEvent(univerAPI.Event.ActiveSheetChanged, (params) => {
          const id = params?.activeSheet?.getSheetId?.();
          if (typeof id === 'string') activeSheetIdRef.current = id;
          // 切表**不**触发 onSelectionChange（T0 实测），这里补一次，
          // 否则操作条会一直停留在上一张表的选中行上。
          readSelection();
        }),
        // 选区变化订阅挂在 FWorkbook 上（不是 FWorksheet），实际是 selectionMoveEnd$。
        // 用可选链保护：拿不到就不订阅，操作条退化为"选中行未知"（按钮禁用），不报错。
        univerAPI.getActiveWorkbook?.()?.onSelectionChange?.(() => readSelection()),
      ].filter(Boolean);
```

再在 `disposables` 之后、`} catch (e) {` 之前插入首次读取：

```js
      // 初始状态也要有值（T0：工作簿挂载后就已存在选区），
      // 否则用户不改选区就点按钮时，操作条会以为自己没有选中行。
      // eslint 的 set-state-in-effect 规则会提示这里同步置状态；这**是**刻意的初始化行为，
      // 且 setSelection 内部已做了相同值短路。若 lint 报错就保留本注释 + 下一行的 disable。
      // eslint-disable-next-line react-hooks/set-state-in-effect
      readSelection();
```

- [ ] **Step 3: 静态检查**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx eslint src/components/BudgetWorkbook.jsx
```
Expected: 无输出。**若报 `react-hooks/set-state-in-effect`**：确认报错位置就是 `readSelection();` 那一行，说明上面那行 `eslint-disable-next-line` 没生效（比如被格式化挪开了）——把它紧贴到 `readSelection();` 的上一行即可，不要改逻辑。

- [ ] **Step 4: 运行时确认选区真的被跟踪**

在浏览器里临时观察一次（不改源码）：打开 `http://localhost:5173/agent/13/workbook`，点表格任意数据格，再在 DevTools Console 里执行：

```js
const wb = window.__univerAPI.getActiveWorkbook();
const ws = wb.getActiveSheet();
const c = ws.getSelection().getCurrentCell();
({ sheet: ws.getSheetName(), actualRow: c.actualRow, row1based: c.actualRow + 1 });
```
Expected: 形如 `{sheet: '表三甲', actualRow: 19, row1based: 20}` —— `row1based` 就是 Task 4 要拿去查 `coord_map` 的值。

- [ ] **Step 5: 提交**

```bash
cd /home/clawhelper/telechat-latest && git add quota/frontend/src/components/BudgetWorkbook.jsx && git commit -m "feat(web): 预览页跟踪当前选区（活动表名 + 选中行 1 基）"
```

---

## Task 4: 操作条（删除 / 上移 / 下移 + 脏数据拦截）

> ### ⚠️ 落地补充（Task 3 的代码质量审查带出，**必须做**）
>
> **1）`selection` 与 `coordMap` 存在"一 tick 不一致"窗口 ⇒ 可能删错记录。**
> 行操作成功后同一批渲染里 `coordMap` 变新、而 `selection.row` 仍是旧的（新实例的延后读要等一个宏任务），此时 `rowEntryOf(新 coordMap, sheet, 旧行-1)` 会取到**另一个 record_id**。审查者判"实际不可达"（窗口 ≈ 一个宏任务 + 一帧），但这是**数据丢失级**的一类错，且解法只要**一行**：
> 在 `handleRowOp` 的成功路径里（`setSnapshot` 那一批）**同时清空选区**：
> ```js
>       // 行操作后工作簿整体重建 ⇒ 旧的"选中行 ↔ record_id"对应关系已失效。
>       // 立刻把选区置空，让操作条在本帧就禁用；新实例就绪后的延后读会给出真实选区。
>       // 不置空的话，会出现"coordMap 已是新的、selection 还是旧的"的窗口 ——
>       // 那期间点删除会按新坐标表取到**相邻行的 record_id**（数据丢失级）。
>       setSelection({ sheetName: null, row: null });
> ```
> **2）`Task 3` 留在 state 上的那行 lint 指令要在本 Task 删掉**：`// eslint-disable-next-line no-unused-vars` 是 Task 3 的过渡（当时 `selection` 还没人消费）。本 Task 开始消费 `selection` 后，**该指令必须删除**，否则 eslint 会报 `Unused eslint-disable directive`。
> **3）操作条必须按"当前激活表名"开关**（Task 3 的既知事实）：初始激活的是「参数表」，不在五张表内 ⇒ 四个按钮都要禁用并给出原因。

**Files:**
- Create: `quota/frontend/src/components/PreviewRowToolbar.jsx`
- Modify: `quota/frontend/src/components/BudgetWorkbook.jsx`

- [ ] **Step 1: 建操作条组件**

Create `quota/frontend/src/components/PreviewRowToolbar.jsx`：

```jsx
/**
 * 预览页的行级操作条（网格外，spec §8.1）。
 *
 * 只表达"用户想做什么"与"现在能不能做"；写库、顺序重排、整体重建全部由服务端完成
 * （spec §12 D2），所以这里没有任何坐标计算。
 *
 * 禁用原因用**常显的次要文字**写在右侧，而不是 Tooltip：
 * 一是用户不用悬停就能看到（antd 的 disabled 按钮本来就吞掉 hover 事件），
 * 二是 E2E 要断言这段文案，常显文本最稳。
 */
import { Button, Space, Select, Typography } from 'antd';
import {
  PlusOutlined, DeleteOutlined, ArrowUpOutlined, ArrowDownOutlined,
} from '@ant-design/icons';
import {
  ROW_OP_SHEETS, ADD_LABELS, SUPPLY_TYPES, SHEETS_REQUIRING_ANCHOR,
  rowEntryOf, hasAnyRow,
} from '../lib/preview/rowOps';

const { Text } = Typography;

const PreviewRowToolbar = ({
  sheetName, selectedRow, coordMap, dirtyCount, saving,
  supplyType, onSupplyTypeChange, onOp, onAdd,
}) => {
  const supported = ROW_OP_SHEETS.includes(sheetName);
  const entry = rowEntryOf(coordMap, sheetName, Number.isInteger(selectedRow) ? selectedRow - 1 : null);
  const anchorId = entry?.record_id ?? null;
  const hasAnchor = Number.isInteger(anchorId);

  const dirty = dirtyCount > 0;
  const busy = saving;

  // 能不能插入 / 能不能删改，判据不同（§0.5 决策 A）：
  //   删、移：必须有锚点行
  //   插入：有锚点最好；该表一行都没有时也允许（无锚点 = 插到最前 / 该段段首），
  //         但表四设备例外 —— 它的新行必须继承锚点大类，无锚点必被后端 400 拒。
  const anyRow = hasAnyRow(coordMap, sheetName);
  const needsAnchor = SHEETS_REQUIRING_ANCHOR.includes(sheetName);
  const canInsert = supported && !busy && !dirty && (hasAnchor || (!anyRow && !needsAnchor));

  // 禁用原因：优先级 忙 > 脏数据 > 不支持 > 锚点/空表规则。常显在右侧，不用 Tooltip
  //（antd 的 disabled 按钮吞掉 hover，Tooltip 会不弹；E2E 也要断言这段文案）。
  const baseReason = busy ? '正在处理，请稍候'
    : dirty ? '有未保存的修改，请先保存或放弃'
      : !supported ? '当前工作表不支持行操作（仅表三甲 / 表三丙 / 表四主材 / 表四设备 / 集成工作量细表）'
        : null;

  const anchorReason = baseReason || (hasAnchor
    ? null
    : '请先选中一行数据（表头 / 合计行 / 空白行不能作为操作行）');

  const addReason = baseReason || (canInsert
    ? null
    : needsAnchor && !hasAnchor
      ? '表四设备需要先有一行已有设备（新行继承它的大类）'
      : '请先选中一行数据（表头 / 合计行 / 空白行不能作为操作行）');

  return (
    <Space size={8} wrap>
      <Button
        size="small"
        type="primary"
        icon={<PlusOutlined />}
        disabled={!canInsert}
        onClick={onAdd}
      >
        {ADD_LABELS[sheetName] || '插入行'}
      </Button>
      <Button
        size="small"
        icon={<DeleteOutlined />}
        danger
        disabled={Boolean(anchorReason)}
        onClick={() => onOp({ op: 'delete', record_id: anchorId })}
      >
        删除行
      </Button>
      <Button
        size="small"
        icon={<ArrowUpOutlined />}
        disabled={Boolean(anchorReason)}
        onClick={() => onOp({ op: 'move', record_id: anchorId, direction: 'up' })}
      >
        上移
      </Button>
      <Button
        size="small"
        icon={<ArrowDownOutlined />}
        disabled={Boolean(anchorReason)}
        onClick={() => onOp({ op: 'move', record_id: anchorId, direction: 'down' })}
      >
        下移
      </Button>
      {sheetName === '表四主材' && (
        <Space size={4}>
          <Text type="secondary" style={{ fontSize: 12 }}>供货类型</Text>
          <Select
            size="small"
            style={{ width: 110 }}
            value={supplyType}
            disabled={busy}
            options={SUPPLY_TYPES.map((s) => ({ value: s, label: s }))}
            onChange={onSupplyTypeChange}
          />
        </Space>
      )}
      <Text data-testid="row-op-reason" type="warning" style={{ fontSize: 12 }}>
        {addReason || ''}
      </Text>
    </Space>
  );
};

export default PreviewRowToolbar;
```

⚠️ 上面用到了 `SHEETS_REQUIRING_ANCHOR`，**必须同时把它 import 进来**（Task 2 的 `QUOTA_SHEETS` 在本组件里没用到，不要 import，否则 eslint 报未使用变量）。把 import 段改成：

```js
import {
  ROW_OP_SHEETS, ADD_LABELS, SUPPLY_TYPES, SHEETS_REQUIRING_ANCHOR, rowEntryOf,
} from '../lib/preview/rowOps';
```

- [ ] **Step 2: 在 BudgetWorkbook 里挂上操作条（此时还不接后端）**

在 `BudgetWorkbook.jsx` 顶部 import 段加：

```js
import PreviewRowToolbar from './PreviewRowToolbar';
import { rowOp } from '../lib/api/preview';
import { parseRowOpError } from '../lib/preview/rowOps';
```

（`rowOp` 与 `parseRowOpError` 在 Step 3 才用到，先一起加，避免两次改 import。）

在组件里加 state（紧跟 Task 3 的 `selection` 之后）：

```js
  /** 表四主材的插入供货类型（默认甲供，spec §7.1） */
  const [supplyType, setSupplyType] = useState('甲供材料');
```

在 `handleDiscard` 之前插入行操作处理函数：

```js
  /**
   * 执行行操作：服务端整体重建 + 客户端整体替换（spec §12 D2）。
   *
   * `sheet` 在这里统一补上：操作条只发 `{op, record_id, direction}`（它不该知道表名），
   * 而 `PreviewRowRequest.sheet` 是**必填**，漏了会直接 422。
   * 对话框路径（handlePickQuota）给的 payload 已经自带 sheet，此处不覆盖它。
   *
   * 成功时**只有** setSnapshot/editable/coordMap 三步：snapshot 换新对象会让下面
   * 那个依赖 [snapshot, editable, coordMap, renderKey] 的 effect 重新跑一遍，
   * 从而重建 Univer 实例 —— 与「放弃修改」走的是同一条重建路径，不需要额外递增 renderKey。
   */
  const handleRowOp = async (payload) => {
    if (savingRef.current) return;
    if (hasDirty) {
      // spec §12 D8：脏数据时**前端拦截，不自动保存**
      message.warning('有未保存的修改，请先保存或放弃');
      return;
    }
    const body = { ...payload, sheet: payload.sheet || selection.sheetName };
    savingRef.current = true;
    setSaving(true);
    try {
      const data = await rowOp(sessionId, body);
      setDirty(new Map());
      if (data.snapshot) setSnapshot(data.snapshot);
      setEditable(data.editable || {});
      setCoordMap(data.coord_map || {});
      message.success({ delete: '已删除', move: '已调整顺序', insert: '已插入' }[body.op] || '已完成');
    } catch (e) {
      console.error('[BudgetWorkbook] 行操作失败:', e);
      message.error(parseRowOpError(e).text);
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  };
```

把顶栏那段（约 `:522-540`）从

```jsx
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, paddingBottom: 8 }}>
        <Button
          type="primary"
          size="small"
          loading={saving}
          disabled={saving || dirtyCount === 0}
          onClick={handleSave}
        >
          保存修改（{dirtyCount}）
        </Button>
        <Button size="small" disabled={saving || dirtyCount === 0} onClick={handleDiscard}>
          放弃修改
        </Button>
        <Space size={4}>
          <Text type="secondary" style={{ fontSize: 12 }}>
            灰色底纹为只读区域（公式列 / 序号列等），不可编辑
          </Text>
        </Space>
      </div>
```

改成

```jsx
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8, paddingBottom: 8 }}>
        <Space size={12} wrap>
          <Button
            type="primary"
            size="small"
            loading={saving}
            disabled={saving || dirtyCount === 0}
            onClick={handleSave}
          >
            保存修改（{dirtyCount}）
          </Button>
          <Button size="small" disabled={saving || dirtyCount === 0} onClick={handleDiscard}>
            放弃修改
          </Button>
          <Text type="secondary" style={{ fontSize: 12 }}>
            灰色底纹为只读区域（公式列 / 序号列等），不可编辑
          </Text>
        </Space>
        <PreviewRowToolbar
          sheetName={selection.sheetName}
          selectedRow={selection.row}
          coordMap={coordMap}
          dirtyCount={dirtyCount}
          saving={saving}
          supplyType={supplyType}
          onSupplyTypeChange={setSupplyType}
          onOp={handleRowOp}
          onAdd={() => {}}
        />
      </div>
```

- [ ] **Step 3: 静态检查 + 手动验一遍删除 / 上移 / 下移**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx eslint src/components/PreviewRowToolbar.jsx src/components/BudgetWorkbook.jsx
```
Expected: 无输出。

手动验证（**这一步会真的写库**，用 session 13 或 12 都可以，操作可逆）：

1. 打开 `http://localhost:5173/agent/13/workbook`
2. 切到「表三甲」，点一个**数据行** → 操作条四个按钮应可用，右侧无原因文案
3. 点「删除行」→ 该行消失、下方行上移、提示「已删除」；点「上移」→ 相邻两行互换、提示「已调整顺序」
4. 点「保存修改」以外的地方先改一格（产生脏数据）→ 操作条应有禁用并显示「有未保存的修改，请先保存或放弃」。
   ⚠️ **订正（Task 4 实测）**：计划初稿这里还写了"点按钮会弹同文案的 warning" —— **复现不了，也不该期望**：四个按钮此时都是 `disabled`，而 **antd 的 disabled 按钮吞掉 click**，`onClick` 根本不触发（实测 `/preview/rows` 请求数 0、无 toast）。`handleRowOp` 里那条 `hasDirty → message.warning` 守卫**从操作条路径不可达**，它真正的调用方是 Task 5/6 的对话框（`onAdd`）。**保留该守卫是对的**（对话框路径需要它），但**断言只能断言"按钮 disabled + 原因文案"**，不能断言 toast（Task 7/8 的 E2E 已按此订正）。
5. 点表头或空白行 → 禁用并显示「请先选中一行数据（表头 / 合计行 / 空白行不能作为操作行）」

- [ ] **Step 4: 提交**

```bash
cd /home/clawhelper/telechat-latest && git add quota/frontend/src/components/PreviewRowToolbar.jsx quota/frontend/src/components/BudgetWorkbook.jsx && git commit -m "feat(web): 预览页行操作条（删除/上移/下移）+ 脏数据拦截"
```

---

## Task 5: 插入 —— 表三甲 / 表三丙（定额关键词检索 + 自动带出）

**Files:**
- Create: `quota/frontend/src/components/QuotaPickerModal.jsx`
- Modify: `quota/frontend/src/components/BudgetWorkbook.jsx`

- [ ] **Step 1: 建定额检索对话框**

Create `quota/frontend/src/components/QuotaPickerModal.jsx`：

```jsx
/**
 * 定额检索对话框 —— 表三甲 / 表三丙的「添加定额」（spec §8.1 / G2）。
 *
 * 用编辑器**同一个接口、同一套字段名**（EditableBudgetTable.jsx:45-64 是既有调用点，
 * 字段 shape 见 backend/app/api/budget_entries.py:178-184）：
 *   GET /agent/budget-entries/quota-search?q=&budget_type=&limit=
 *   → [{quota_no, quota_name, unit, skilled_days, unskilled_days, machines: [...]}]
 *
 * 本组件**不发插入请求、不碰 Univer**：它只负责"选中哪条定额"，由父组件提交。
 * 单位 / 工日由服务端按 quota_no 从参照库带出（spec §12 D4），前端不参与。
 */
import { useState } from 'react';
import { Modal, Input, Table, Typography, message } from 'antd';
import api from '../api';

const { Text } = Typography;

const QuotaPickerModal = ({ open, budgetType, submitting, onCancel, onPick }) => {
  const [keyword, setKeyword] = useState('');
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(false);
  const [picked, setPicked] = useState(null);

  const search = async (value) => {
    const q = (value || '').trim();
    if (!q) {
      message.info('请输入关键词（项目名称或定额编号）');
      return;
    }
    setLoading(true);
    try {
      const res = await api.get('/agent/budget-entries/quota-search', {
        params: { q, budget_type: budgetType, limit: 30 },
      });
      const hits = (res.data || []).map((h) => ({
        quota_no: h.quota_no,
        quota_name: h.quota_name,
        unit: h.unit || '',
        skilled_days: h.skilled_days || 0,
        unskilled_days: h.unskilled_days || 0,
        machines: h.machines || [],
      }));
      // 表三丙沿用编辑器的口径：只列"至少有一个台班>0 的仪表"的定额
      // （EditableBudgetTable.jsx:161-164）。不沿用的话用户可能选到没有仪表费的定额，
      // 插进去那行的台班合计/合价注定是 0 —— 而仪表明细本就留空由用户手填。
      const usable = budgetType === 'instrument'
        ? hits.filter((h) => (h.machines || []).some((m) => (m.machine_qty_per_unit || 0) > 0))
        : hits;
      setRows(usable);
      setPicked(null);
      if (!usable.length) message.info('没有匹配的定额');
    } catch (e) {
      message.error(e?.response?.data?.detail || e.message || '搜索定额失败');
    } finally {
      setLoading(false);
    }
  };

  const close = () => {
    setKeyword('');
    setRows([]);
    setPicked(null);
    onCancel();
  };

  const columns = [
    { title: '定额编号', dataIndex: 'quota_no', width: 120 },
    { title: '项目名称', dataIndex: 'quota_name' },
    { title: '单位', dataIndex: 'unit', width: 70 },
    { title: '技工(工日)', dataIndex: 'skilled_days', width: 95, align: 'right' },
    { title: '普工(工日)', dataIndex: 'unskilled_days', width: 95, align: 'right' },
  ];

  return (
    <Modal
      open={open}
      title={budgetType === 'instrument' ? '添加表三丙定额' : '添加表三甲定额'}
      width={760}
      okText="插入到选中行之后"
      cancelText="取消"
      okButtonProps={{ disabled: !picked, loading: submitting }}
      onOk={() => onPick({ quota_no: picked.quota_no })}
      onCancel={close}
      destroyOnHidden
    >
      <Input.Search
        placeholder="输入项目名称或定额编号，如 母线 / TSY3-031"
        enterButton="搜索"
        value={keyword}
        onChange={(e) => setKeyword(e.target.value)}
        onSearch={search}
        loading={loading}
        style={{ marginBottom: 12 }}
      />
      <Table
        rowKey="quota_no"
        size="small"
        loading={loading}
        dataSource={rows}
        columns={columns}
        pagination={false}
        scroll={{ y: 320 }}
        rowSelection={{
          type: 'radio',
          selectedRowKeys: picked ? [picked.quota_no] : [],
          onChange: (_keys, selectedRows) => setPicked(selectedRows[0] || null),
        }}
        onRow={(record) => ({ onClick: () => setPicked(record), style: { cursor: 'pointer' } })}
      />
      <Text type="secondary" style={{ fontSize: 12 }}>
        选中即由服务端带出单位与工日；插入位置＝打开对话框时选中的那一行的下方。
      </Text>
    </Modal>
  );
};

export default QuotaPickerModal;
```

⚠️ 字段名 `quota_name` / `skilled_days` / `unskilled_days` / `machine_qty_per_unit` 全部取自 `budget_entries.py:178-184` 与既有调用点，**不要**改成 `name` / `skilled` 之类。

- [ ] **Step 2: 在 BudgetWorkbook 里接上「添加定额」**

在 `BudgetWorkbook.jsx` 的 import 段加：

```js
import QuotaPickerModal from './QuotaPickerModal';
import { buildInsertPayload, QUOTA_SHEETS, rowEntryOf } from '../lib/preview/rowOps';
```

在 state 区加：

```js
  /** 「添加」对话框是否打开（表三甲/三丙的定额检索；Task 6 会复用给集成细表） */
  const [pickerOpen, setPickerOpen] = useState(false);
```

在 `handleRowOp` **之前**插入这两个函数（`hasDirty` 在 `:235` 已定义，可用）：

```js
  /** 当前选中行的 record_id（锚点）；没有选中数据行时为 null */
  const anchorIdOf = (sheetName, row) => (
    rowEntryOf(coordMap, sheetName, Number.isInteger(row) ? row - 1 : null)?.record_id ?? null
  );

  /**
   * 「添加」入口：按活动表分流。
   *   表三甲 / 表三丙        → 定额检索对话框（本 Task）
   *   集成工作量细表          → 集成内容 + 属性对话框（Task 6）
   *   表四主材 / 表四设备     → 直接提交（无检索；主材取供货类型，设备继承锚点大类）
   */
  const handleAdd = () => {
    if (hasDirty) {
      message.warning('有未保存的修改，请先保存或放弃');
      return;
    }
    const sheet = selection.sheetName;
    if (QUOTA_SHEETS.includes(sheet) || sheet === '集成工作量细表') {
      setPickerOpen(true);
      return;
    }
    const anchorId = anchorIdOf(sheet, selection.row);
    if (sheet === '表四主材') {
      handleRowOp(buildInsertPayload('表四主材', anchorId, { supply_type: supplyType }));
      return;
    }
    if (sheet === '表四设备') {
      handleRowOp(buildInsertPayload('表四设备', anchorId));
    }
  };

  /** 对话框里选定后的提交（新行插在**打开对话框时**选中的那一行之后） */
  const handlePickQuota = async (extra) => {
    const sheet = selection.sheetName;
    const anchorId = anchorIdOf(sheet, selection.row);
    await handleRowOp(buildInsertPayload(sheet, anchorId, extra));
    setPickerOpen(false);
  };
```

把操作条的 `onAdd={() => {}}` 改成 `onAdd={handleAdd}`，并在 `</PreviewRowToolbar>` 之后（同一个 `div` 内）挂对话框：

```jsx
        {QUOTA_SHEETS.includes(selection.sheetName) && (
          <QuotaPickerModal
            open={pickerOpen}
            budgetType={selection.sheetName === '表三丙' ? 'instrument' : 'construction'}
            submitting={saving}
            onCancel={() => setPickerOpen(false)}
            onPick={handlePickQuota}
          />
        )}
```

- [ ] **Step 3: 静态检查**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx eslint src/components/QuotaPickerModal.jsx src/components/BudgetWorkbook.jsx
```
Expected: 无输出。

- [ ] **Step 4: 手动验一遍（真写库，session 13）**

1. `http://localhost:5173/agent/13/workbook` → 切到「表三甲」→ 选中一个**中间**数据行
2. 点「添加定额」→ 对话框标题为「添加表三甲定额」
3. 搜 `TSY3-031` → 列表出现该定额 → 选中 → 点「插入到选中行之后」
4. 断言：提示「已插入」、网格里**选中行的下一行**是刚插入的定额、序号列与下方整体下移一格
5. 切到「表三丙」→ 点「添加定额」→ 标题为「添加表三丙定额」；搜索 `TSY1-079` 一类的关键词时，**没有台班的定额不应出现在列表里**
6. 再删掉刚才插入的行，恢复原状

- [ ] **Step 5: 提交**

```bash
cd /home/clawhelper/telechat-latest && git add quota/frontend/src/components/QuotaPickerModal.jsx quota/frontend/src/components/BudgetWorkbook.jsx && git commit -m "feat(web): 表三甲/三丙 添加定额对话框（关键词检索 + 服务端自动带出）"
```

---

## Task 6: 插入 —— 集成细表 / 表四主材 / 表四设备

**Files:**
- Create: `quota/frontend/src/components/WorkItemPickerModal.jsx`
- Modify: `quota/frontend/src/components/BudgetWorkbook.jsx`

- [ ] **Step 1: 建集成内容对话框**

Create `quota/frontend/src/components/WorkItemPickerModal.jsx`：

```jsx
/**
 * 集成内容选择对话框 —— 集成工作量细表的「添加集成内容」。
 *
 * 选项来自 `GET /agent/integration-workload/options`（与编辑器**同一份数据源**，
 * 见 EditableIntegrationWorkloadTable.jsx:112-117）：按 category 分组的 work_items
 * 加上一份全局 attrs。
 *
 * ⚠️ 本组件**不预解析单位工日**：解析由服务端在 insert 时用它自己的 resolve 实现完成
 * （spec §12 D4 的直接后果 —— "属性系数"语义只应有一处定义，前端再写一套必然漂移）。
 * 解析不出或**多命中需要消歧**时，后端返回 400 `workload_unresolved` 且透传成因，
 * 由 Task 4 的 parseRowOpError 映射成可读文案。
 */
import { useEffect, useState } from 'react';
import { Modal, Select, Typography, message } from 'antd';
import { getWorkloadOptions } from '../lib/api/integrationWorkload';

const { Text } = Typography;

const WorkItemPickerModal = ({ open, submitting, onCancel, onPick }) => {
  const [options, setOptions] = useState({ categories: [], attrs: [] });
  const [workItem, setWorkItem] = useState(null);
  const [attr, setAttr] = useState(null);

  useEffect(() => {
    if (!open) return;
    getWorkloadOptions()
      .then((opts) => setOptions({ categories: opts.categories || [], attrs: opts.attrs || [] }))
      .catch((e) => message.error(e?.response?.data?.detail || e.message || '加载集成内容选项失败'));
  }, [open]);

  const workItemOptions = (options.categories || []).map((c) => ({
    label: c.category,
    options: (c.work_items || []).map((w) => ({ value: w, label: w })),
  }));
  const attrOptions = (options.attrs || []).map((a) => ({ value: a, label: a }));

  const close = () => {
    setWorkItem(null);
    setAttr(null);
    onCancel();
  };

  return (
    <Modal
      open={open}
      title="添加集成内容"
      width={560}
      okText="插入到选中行之后"
      cancelText="取消"
      okButtonProps={{ disabled: !workItem, loading: submitting }}
      onOk={() => onPick({ work_item: workItem, attr: attr || '' })}
      onCancel={close}
      destroyOnHidden
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div>
          <Text type="secondary" style={{ fontSize: 12 }}>集成内容</Text>
          <Select
            showSearch
            style={{ width: '100%' }}
            placeholder="请选择或搜索（如 交换机）"
            value={workItem || undefined}
            options={workItemOptions}
            optionFilterProp="label"
            onChange={setWorkItem}
          />
        </div>
        <div>
          <Text type="secondary" style={{ fontSize: 12 }}>属性</Text>
          <Select
            style={{ width: '100%' }}
            placeholder="请选择（新增 / 利旧搬迁 / 扩容 / 现网调测）"
            value={attr || undefined}
            options={attrOptions}
            allowClear
            onChange={setAttr}
          />
        </div>
        <Text type="secondary" style={{ fontSize: 12 }}>
          单位与单位定额值由服务端解析带出；若同名集成内容命中多行，服务端会拒绝并要求消歧，不会替你猜。
        </Text>
      </div>
    </Modal>
  );
};

export default WorkItemPickerModal;
```

- [ ] **Step 2: 在 BudgetWorkbook 里分流到该对话框**

加 import：

```js
import WorkItemPickerModal from './WorkItemPickerModal';
```

把 Task 5 Step 2 里那段对话框挂载改成两个（**各按自己的表渲染**，互斥）：

```jsx
        {QUOTA_SHEETS.includes(selection.sheetName) && (
          <QuotaPickerModal
            open={pickerOpen}
            budgetType={selection.sheetName === '表三丙' ? 'instrument' : 'construction'}
            submitting={saving}
            onCancel={() => setPickerOpen(false)}
            onPick={handlePickQuota}
          />
        )}
        {selection.sheetName === '集成工作量细表' && (
          <WorkItemPickerModal
            open={pickerOpen}
            submitting={saving}
            onCancel={() => setPickerOpen(false)}
            onPick={handlePickQuota}
          />
        )}
```

`handlePickQuota` 无需改动：它取的 `extra` 就是对话框给的对象（`{quota_no}` 或 `{work_item, attr}`），而 `buildInsertPayload` 按 sheet 挑字段。

- [ ] **Step 3: 静态检查**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx eslint src/components/WorkItemPickerModal.jsx src/components/BudgetWorkbook.jsx
```
Expected: 无输出。

- [ ] **Step 4: 手动验三张表（真写库，session 13/12）**

| 表 | 操作 | 期望 |
|---|---|---|
集成工作量细表（**session 13 里是 0 行**） | 切到该表 → 操作条应显示**插入可用**、删除/上移/下移禁用（提示"请先选中一行数据"）→ 点「添加集成内容」→ 选一个集成内容 + 属性 → 插入 | 提示「已插入」；表里出现该行、单位与单位定额值由服务端带出；再切回该表时，四个按钮里插入仍可用、删/移仍禁用 |
表四主材 | 选一行甲供 → 供货类型选「乙供材料」→ 点「添加主材」 | 提示「已插入」；新行出现在**乙供段末尾**（不是甲供段锚点后面 —— spec §7.1） |
表四设备 | 选一行已有大类的设备行 → 点「添加设备」 | 提示「已插入」；新行归**该大类**；若选中一行没有大类（如小计行）→ 提示「锚点行没有设备大类，无法继承（表四设备只能挂在已有大类的行下面）」且**库里没变** |
表四设备（一行都没有时） | 该表在 coord_map 里缺失 | 插入按钮**禁用**，提示「表四设备需要先有一行已有设备（新行继承它的大类）」 |

- [ ] **Step 5: 提交**

```bash
cd /home/clawhelper/telechat-latest && git add quota/frontend/src/components/WorkItemPickerModal.jsx quota/frontend/src/components/BudgetWorkbook.jsx && git commit -m "feat(web): 集成细表/表四主材/表四设备 插入（跨段与继承大类语义打通）"
```

---

## Task 7: E2E 基建（隔离环境 + 冒烟用例）

**为什么需要"隔离环境"**：行操作是**真的写库**的。若 E2E 直接连日常的 8000/5173，用例会在 **session 13 的真实数据**上插行删行。所以要起一套自己的前后端，且后端指向**数据库副本**。

🔴 **隔离靠 `DATA_DIR` 环境变量，不是 `DATABASE_URL`**：`backend/app/config.py:7,22` 里 `DATABASE_URL` 是由 `DATA_DIR` 派生的**常量**，运行时设 `DATABASE_URL` 环境变量**完全无效**（有人因为设了它而把测试数据写进了真实开发库）。

🔴 **E2E 必须跑 dev server，不能用 `vite preview`**：`vite preview` 提供的是**生产构建**，`import.meta.env.DEV` 为 `false` ⇒ `window.__univerAPI` **不存在**，表现为 `wait_for_function` 超时而非明确报错（Task 1 的代码质量审查 Minor-7 提出的）。而本目录已经接了 `VITE_API_TARGET`，本来也必须用 `vite`（dev）才能生效。⇒ 在 `README.md` 里写明这一点，并给 `open_workbook` / `reload_workbook` 里的 `wait_for_function("!!window.__univerAPI")` **加清晰的失败文案**（例如用 `page.wait_for_function(..., timeout=…)` 包一层 try 后抛出"钩子不存在：请确认跑的是 dev server，而不是 `vite preview`"）。

**Files:**
- Create: `quota/e2e/pytest.ini`
- Create: `quota/e2e/conftest.py`
- Create: `quota/e2e/helpers.py`
- Create: `quota/e2e/run_e2e.sh`
- Create: `quota/e2e/README.md`
- Create: `quota/e2e/test_row_ops.py`（本 Task 只放 1 条冒烟）

- [ ] **Step 1: 建 `pytest.ini`**

Create `quota/e2e/pytest.ini`：

```ini
[pytest]
# 只收集本目录，避免向上找到 backend/pytest.ini 的配置（两者互不影响）
testpaths = .
norecursedirs = ../backend ../frontend ../docs
addopts = --tb=short -p no:cacheprovider
```

- [ ] **Step 2: 建 `conftest.py`**

Create `quota/e2e/conftest.py`：

```python
"""E2E 的 fixture：隔离后端 / 隔离前端 / 浏览器 / 登录态 / HTTP 客户端。

隔离原则（本文件最重要的部分）：
  1. **原库零写入** —— 把 quota/data/quota.db 复制到 pytest 的 tmp 目录，
     让隔离后端只写副本。用例可以随便插行删行，跑完 tmp 自动清理。
  2. **隔离靠 DATA_DIR** —— app/config.py 的 DATABASE_URL 由 DATA_DIR 派生
     （config.py:7,22），运行时设 DATABASE_URL **完全无效**。别重蹈覆辙。
  3. **前端也隔离** —— 前端经 vite 代理访问后端，代理 target 由 VITE_API_TARGET
     覆盖（Task 1 加的能力），所以浏览器里跑的是一套独立前后端，
     不会碰到 8000/5173 上的日常实例。

依赖：系统 python3（3.10）有 playwright 1.59 与 pytest 9，但**没有** pytest-playwright
      ⇒ 这里有自己写的 `pw` / `browser` fixture（不是疏漏）。
"""
import datetime
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

QUOTA_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = QUOTA_DIR / "backend"
FRONTEND_DIR = QUOTA_DIR / "frontend"
SOURCE_DB = QUOTA_DIR / "data" / "quota.db"

#: 用例统一操作的 session（owner 是 GPDI，见下）
TEMPLATE_SESSION_ID = 13
#: token 里的 username。get_current_user 按 username 查用户（services/auth.py:56-68），
#: 所以不需要密码，也不需要 /auth/login。
LOGIN_USERNAME = "GPDI"
LOGIN_USER_ID = 4


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_http(url: str, timeout: float = 120.0) -> None:
    """等某个 HTTP 端点可用（服务起不来时要失败得明确，而不是让用例超时）。"""
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                if resp.status < 500:
                    return
        except (urllib.error.URLError, OSError) as exc:  # 还没起来
            last = exc
        time.sleep(0.5)
    raise RuntimeError(f"服务未在 {timeout}s 内就绪: {url}（最后错误：{last}）")


@pytest.fixture(scope="session")
def token() -> str:
    """签一个与后端同构的 token（PyJWT 在系统 python3 里，不需要后端 venv）。"""
    import jwt  # 延迟 import：让"没装 PyJWT"报成一条清楚的用例错误

    secret = os.environ.get("JWT_SECRET", "dev-jwt-secret-key")
    payload = {
        "username": LOGIN_USERNAME,
        "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=2),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


@pytest.fixture(scope="session")
def isolated_data_dir(tmp_path_factory) -> Path:
    """把真实库**复制**一份给隔离后端用；原库从头到尾只读。"""
    assert SOURCE_DB.exists(), f"缺少真实数据源 {SOURCE_DB}"
    data_dir = tmp_path_factory.mktemp("e2e-data")
    shutil.copy2(SOURCE_DB, data_dir / "quota.db")
    return data_dir


@pytest.fixture(scope="session")
def backend_url(isolated_data_dir) -> str:
    port = free_port()
    env = {**os.environ, "DATA_DIR": str(isolated_data_dir)}
    # 明确抹掉：它是无效变量（config.py 不读它），留着只会误导后来人
    env.pop("DATABASE_URL", None)
    proc = subprocess.Popen(
        [str(BACKEND_DIR / ".venv" / "bin" / "python"), "-m", "uvicorn",
         "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(BACKEND_DIR), env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        wait_http(f"{url}/docs")
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture(scope="session")
def frontend_url(backend_url) -> str:
    port = free_port()
    env = {**os.environ, "VITE_API_TARGET": backend_url}
    proc = subprocess.Popen(
        ["npx", "vite", "--host", "127.0.0.1", "--port", str(port), "--strictPort"],
        cwd=str(FRONTEND_DIR), env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        wait_http(url)
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture(scope="session")
def pw():
    """自己起 playwright（没有 pytest-playwright，就没有它的 `playwright` fixture）。"""
    with sync_playwright() as p:
        yield p


@pytest.fixture(scope="session")
def browser(pw):
    b = pw.chromium.launch()
    yield b
    b.close()


@pytest.fixture
def page(browser, frontend_url, token):
    """已登录的页面：token 通过 init script 在页面脚本执行前写进 localStorage。

    这与"用户先登录再访问"等价（PrivateRoute 只检查 localStorage.token，App.jsx:16）。
    """
    context = browser.new_context(viewport={"width": 1700, "height": 1000})
    context.add_init_script(
        "window.localStorage.setItem('token', %s);"
        "window.localStorage.setItem('user', %s);"
        % (json.dumps(token), json.dumps(json.dumps({"id": LOGIN_USER_ID,
                                                     "username": LOGIN_USERNAME})))
    )
    pg = context.new_page()
    # 收集前端未捕获异常，用例末尾可断言"没有 JS 报错"
    pg.page_errors = []
    pg.on("pageerror", lambda exc: pg.page_errors.append(str(exc)))
    yield pg
    context.close()


@pytest.fixture
def api(pw, backend_url, token):
    """直连隔离后端的 HTTP 客户端（用于读服务端真值 / 清理数据）。"""
    ctx = pw.request.new_context(
        base_url=backend_url,
        extra_http_headers={"Authorization": f"Bearer {token}"},
    )
    yield ctx
    ctx.dispose()
```

- [ ] **Step 3: 建 `helpers.py`**

Create `quota/e2e/helpers.py`：

```python
"""E2E 通用操作。取值一律走"服务端公开 API"或"用户真实操作路径"。"""
from conftest import TEMPLATE_SESSION_ID


def preview(api, session_id=TEMPLATE_SESSION_ID):
    """读服务端的 coord_map / editable —— 这是"哪一行落在哪个坐标"的真值来源。"""
    r = api.get(f"/api/agent/sessions/{session_id}/preview", timeout=120_000)
    assert r.ok, f"GET /preview 失败: {r.status} {r.text()[:300]}"
    return r.json()


def row_of_record(coord_map, sheet_name, record_id):
    """某条记录落在第几行（1 基）；不在该表则 None。"""
    for row, entry in (coord_map.get(sheet_name) or {}).items():
        if entry.get("record_id") == record_id:
            return int(row)
    return None


def rows_sorted(coord_map, sheet_name):
    return sorted(int(r) for r in (coord_map.get(sheet_name) or {}))


def open_workbook(page, frontend_url, session_id=TEMPLATE_SESSION_ID):
    page.goto(f"{frontend_url}/agent/{session_id}/workbook", wait_until="load", timeout=120_000)
    # __univerAPI 由 setup.js 在 DEV 下常驻提供（Task 1）
    page.wait_for_function("!!window.__univerAPI", timeout=120_000)
    page.wait_for_selector("canvas", timeout=60_000)
    page.wait_for_timeout(3000)  # Univer 没有 ready 事件，等首屏网格绘完


def activate_sheet(page, sheet_name):
    page.evaluate(
        "(name) => {"
        " const ws = window.__univerAPI.getActiveWorkbook().getSheetByName(name);"
        " if (!ws) throw new Error('找不到工作表: ' + name);"
        " ws.activate();"
        "}",
        sheet_name,
    )
    page.wait_for_timeout(300)


def activate_row(page, sheet_name, row1based):
    """把选区放到该表某行的 A 列。

    ⚠️ 必须用 A1 字符串：`getRange(row, column, numRows, numColumns)` 的多参签名是
    **数量**语义而非 end 语义（T0 实测：传 (19,0,19,12) 得到 A20:L38，不是 A20:M20）。
    """
    activate_sheet(page, sheet_name)
    page.evaluate(
        "(a1) => window.__univerAPI.getActiveWorkbook().getActiveSheet().getRange(a1).activate()",
        f"A{row1based}",
    )
    page.wait_for_timeout(300)


def cell_value(page, sheet_name, a1):
    return page.evaluate(
        "([name, a1]) => window.__univerAPI.getActiveWorkbook()"
        ".getSheetByName(name).getRange(a1).getValue()",
        [sheet_name, a1],
    )


def wait_cell_value(page, sheet_name, a1, expected, timeout=30_000):
    """等某格渲染成期望值（重建实例后用它做同步点）。"""
    page.wait_for_function(
        "([name, a1, want]) => window.__univerAPI.getActiveWorkbook()"
        ".getSheetByName(name).getRange(a1).getValue() === want",
        arg=[sheet_name, a1, expected],
        timeout=timeout,
    )


def reason_text(page):
    """操作条右侧的禁用原因文案（PreviewRowToolbar 里的 data-testid）。"""
    return page.get_by_test_id("row-op-reason").inner_text().strip()


def insert_row_via_api(api, sheet, after_record_id, **extra):
    """用 API 直接插一行（给"删除 / 调序"用例造靶子，避免每次都走一遍 UI）。

    ⚠️ 调完必须 `reload_workbook`：页面里的 snapshot / coord_map 此时是**旧**的，
    而"选中行 → record_id"正是查它 —— 不刷新就会删错行（这是本套 E2E 最容易
    写出"看起来通过其实删错行"的地方）。
    """
    payload = {"op": "insert", "sheet": sheet, "after_record_id": after_record_id, **extra}
    r = api.post(f"/api/agent/sessions/{TEMPLATE_SESSION_ID}/preview/rows", data=payload,
                 timeout=120_000)
    assert r.ok, f"插入失败: {r.status} {r.text()[:300]}"
    return r.json()


def reload_workbook(page, frontend_url, session_id=TEMPLATE_SESSION_ID):
    """重新加载预览页，让浏览器里的快照与 coord_map 跟上服务端的改动。"""
    page.reload(wait_until="load", timeout=120_000)
    page.wait_for_function("!!window.__univerAPI", timeout=120_000)
    page.wait_for_selector("canvas", timeout=60_000)
    page.wait_for_timeout(3000)
    return page


def delete_row_via_api(api, sheet, record_id):
    r = api.post(f"/api/agent/sessions/{TEMPLATE_SESSION_ID}/preview/rows",
                 data={"op": "delete", "sheet": sheet, "record_id": record_id},
                 timeout=120_000)
    assert r.ok, f"删除失败: {r.status} {r.text()[:300]}"
    return r.json()
```

- [ ] **Step 4: 写一条冒烟用例（先确认基建真的能跑）**

Create `quota/e2e/test_row_ops.py`：

```python
"""行操作 E2E。

断言一律基于**服务端返回的 coord_map**：那才是"哪一行落在哪个坐标"的真值。
前端 state 看不见坐标漂移，所以不能作为断言依据。
"""
import pytest

from helpers import (
    activate_row, cell_value, delete_row_via_api, insert_row_via_api, open_workbook,
    preview, reason_text, reload_workbook, row_of_record, rows_sorted,
)

SHEET = "表三甲"


@pytest.fixture
def workbook(page, frontend_url):
    open_workbook(page, frontend_url)
    return page


def test_smoke_preview_and_selection(workbook, api):
    """基建冒烟：网格能加载、facade 常驻、选区与 coord_map 对得上。"""
    data = preview(api)
    assert SHEET in data["coord_map"], "表三甲应在 coord_map 里（session 13 有 19 行）"

    rows = rows_sorted(data["coord_map"], SHEET)
    assert rows, "表三甲不应为空"

    anchor_row = rows[0]
    activate_row(workbook, SHEET, anchor_row)
    # 选中数据行后：删除按钮应可用 ⇒ 原因文案为空
    assert reason_text(workbook) == ""
    # 且这一行确实是数据行（coord_map 里有 record_id）
    assert data["coord_map"][SHEET][str(anchor_row)]["record_id"] is not None
    assert workbook.page_errors == []
```

- [ ] **Step 5: 跑冒烟（**首次跑会拉起隔离前后端，可能要 1–3 分钟**）**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/e2e && timeout 600 python3 -m pytest test_row_ops.py::test_smoke_preview_and_selection -q
```
Expected: `1 passed`

⚠️ 若报"服务未在 120s 内就绪"，去探因（别把超时当通过）：
- 隔离后端：手动用同样方式起一次看日志——
  `cd quota/backend && DATA_DIR=/tmp/probe-data V=1 ./.venv/bin/python -m uvicorn app.main:app --port 8011`
- 隔离前端：`cd quota/frontend && VITE_API_TARGET=http://127.0.0.1:8011 npx vite --port 5175 --strictPort`

- [ ] **Step 6: 建 `run_e2e.sh` 与 `README.md`**

Create `quota/e2e/run_e2e.sh`：

```bash
#!/usr/bin/env bash
# 一键跑前端 E2E。等价于 `python3 -m pytest -q`，只是先做可用性自检。
set -euo pipefail
cd "$(dirname "$0")"

echo "== 依赖自检（必须是系统 python3，不是 backend/.venv）=="
python3 - <<'PY'
import importlib.metadata as m
import sys

print("python", sys.version.split()[0])
for pkg in ("pytest", "playwright", "PyJWT"):
    try:
        print(f"  {pkg} {m.version(pkg)}")
    except Exception:
        print(f"  {pkg} 缺失！")
PY

echo "== 真实数据源自检（隔离后端会把它复制到 tmp）=="
if [ ! -f ../data/quota.db ]; then
  echo "缺少 ../data/quota.db"; exit 1
fi
ls -l ../data/quota.db

exec python3 -m pytest -q "$@"
```

Run:
```bash
chmod +x /home/clawhelper/telechat-latest/quota/e2e/run_e2e.sh
```

Create `quota/e2e/README.md`：

```markdown
# 前端 E2E（Playwright + pytest）

## 怎么跑

```bash
cd quota/e2e && ./run_e2e.sh              # 全部
cd quota/e2e && ./run_e2e.sh -k delete    # 单条
cd quota/e2e && ./run_e2e.sh -x           # 遇到第一条失败就停
```

首次运行会自动拉起**隔离的**前后端（端口随机），整套约 1–3 分钟。

## 为什么是隔离的

行操作会**真的写库**（插入 / 删除 / 重排）。直接连日常的 8000/5173 会让用例在
**真实数据**上增删行。所以：

1. `data/quota.db` 被**复制**到 pytest 临时目录，隔离后端通过 `DATA_DIR` 指向副本 ——
   **原库全程只读**，跑完 tmp 自动清理。
2. 🔴 隔离**只能靠 `DATA_DIR`**：`app/config.py` 里 `DATABASE_URL` 是由 `DATA_DIR`
   派生的常量，运行时设 `DATABASE_URL` 环境变量**完全无效**。
3. 前端也另起一个 vite，靠 `VITE_API_TARGET` 把 `/api` 代理指到隔离后端。

用例因此可以在副本里"插入 → 断言 → 删除"自由折腾，也允许留下残留（反正在副本里）。

## 依赖

用**系统 python3**（3.10）：它有 `pytest` 与 `playwright`。
`backend/.venv` 里**没有** playwright，不要用它跑 E2E。
本项目刻意**不引入任何新的 Node 依赖**，也没有 pytest-playwright，
所以 `conftest.py` 里自己写了 `pw` / `browser` fixture。

## 登录态是怎么来的

`conftest.py` 用 PyJWT 按后端同构的 payload 签一个 token（`username` 声明即可，
`get_current_user` 按 username 查用户），再由 `add_init_script` 在页面脚本执行前写进
`localStorage`。这样不依赖密码，也不需要 `/auth/login`。

## 与"临时 /tmp 脚本"的区别

以前的验收靠 `/tmp/*.py` 临时脚本，改一次行为就要重写一遍，而且**不留回归保护**
（离开拦截已改四轮、缺陷全是漏测产物）。本目录把它们固化成可重复执行的用例。

窗口钩子 `window.__univerAPI` 由 `frontend/src/lib/univer/setup.js` 在 DEV 下**常驻**提供
（spec §8.3 / D11）—— 不再需要临时挂载，也就不会忘记还原。
```

- [ ] **Step 7: 提交**

```bash
cd /home/clawhelper/telechat-latest && git add quota/e2e && git commit -m "test(e2e): 前端 E2E 基建（隔离前后端 + DATA_DIR 副本库 + 登录态）与冒烟用例"
```

---

## Task 8: E2E 场景补全

**Files:**
- Modify: `quota/e2e/test_row_ops.py`
- Create: `quota/e2e/test_edit_guards.py`

- [ ] **Step 1: 补行操作场景（插入 / 删除 / 上移 / 下移）**

在 `quota/e2e/test_row_ops.py` 末尾追加：

```python
def test_insert_quota_row_lands_right_after_anchor(workbook, api):
    """走完整 UI：选中中间一行 → 添加定额 → 新行必须紧跟在锚点之后。"""
    before = preview(api)
    rows = rows_sorted(before["coord_map"], SHEET)
    assert len(rows) >= 3, "表三甲行数不足以区分「插到锚点后」与「插到末尾」"
    anchor_row = rows[1]
    anchor_id = before["coord_map"][SHEET][str(anchor_row)]["record_id"]
    before_ids = {e["record_id"] for e in before["coord_map"][SHEET].values()}

    activate_row(workbook, SHEET, anchor_row)
    workbook.get_by_role("button", name="添加定额").click()
    workbook.get_by_placeholder("输入项目名称或定额编号，如 母线 / TSY3-031").fill("TSY3-031")
    workbook.get_by_role("button", name="搜索").click()
    workbook.get_by_text("TSY3-031", exact=True).first.click()
    workbook.get_by_role("button", name="插入到选中行之后").click()
    workbook.get_by_text("已插入").wait_for(timeout=60_000)

    after = preview(api)
    new_ids = {e["record_id"] for e in after["coord_map"][SHEET].values()} - before_ids
    assert len(new_ids) == 1, f"应恰好新增 1 行，实际 {len(new_ids)}"
    new_id = new_ids.pop()

    # ① 锚点行没动 ② 新行紧邻其后 ③ 新行的定额编号确实落在它的行号上
    assert row_of_record(after["coord_map"], SHEET, anchor_id) == anchor_row
    assert row_of_record(after["coord_map"], SHEET, new_id) == anchor_row + 1
    assert cell_value(workbook, SHEET, f"B{anchor_row + 1}") == "TSY3-031"

    delete_row_via_api(api, SHEET, new_id)  # 清理，保证用例可重复执行


def test_delete_row_removes_only_target(workbook, api, frontend_url):
    anchor_row = rows_sorted(preview(api)["coord_map"], SHEET)[1]
    anchor_id = preview(api)["coord_map"][SHEET][str(anchor_row)]["record_id"]

    before_ids = {e["record_id"] for e in preview(api)["coord_map"][SHEET].values()}
    seeded = insert_row_via_api(api, SHEET, anchor_id, quota_no="TSY3-032")
    new_ids = {e["record_id"] for e in seeded["coord_map"][SHEET].values()} - before_ids
    assert len(new_ids) == 1, f"插入应恰好新增 1 行，实际 {len(new_ids)}"
    target_id = new_ids.pop()
    target_row = row_of_record(seeded["coord_map"], SHEET, target_id)

    # 页面里的快照是插入**之前**的 ⇒ 必须先刷新，否则按旧 coord_map 定位会删错行
    reload_workbook(workbook, frontend_url)
    activate_row(workbook, SHEET, target_row)
    workbook.get_by_role("button", name="删除行").click()
    workbook.get_by_text("已删除").wait_for(timeout=60_000)

    final = preview(api)
    assert row_of_record(final["coord_map"], SHEET, target_id) is None, "目标行应已消失"
    assert row_of_record(final["coord_map"], SHEET, anchor_id) == anchor_row, "锚点行不该动"


def test_move_up_swaps_two_rows(workbook, api, frontend_url):
    anchor_row = rows_sorted(preview(api)["coord_map"], SHEET)[1]
    anchor_id = preview(api)["coord_map"][SHEET][str(anchor_row)]["record_id"]

    before_ids = {e["record_id"] for e in preview(api)["coord_map"][SHEET].values()}
    seeded = insert_row_via_api(api, SHEET, anchor_id, quota_no="TSY3-032")
    new_ids = {e["record_id"] for e in seeded["coord_map"][SHEET].values()} - before_ids
    assert len(new_ids) == 1
    new_id = new_ids.pop()
    new_row = row_of_record(seeded["coord_map"], SHEET, new_id)
    assert new_row == anchor_row + 1

    reload_workbook(workbook, frontend_url)   # 同上：不刷新就会移错行
    activate_row(workbook, SHEET, new_row)
    workbook.get_by_role("button", name="上移").click()
    workbook.get_by_text("已调整顺序").wait_for(timeout=60_000)

    after = preview(api)
    assert row_of_record(after["coord_map"], SHEET, new_id) == anchor_row
    assert row_of_record(after["coord_map"], SHEET, anchor_id) == anchor_row + 1

    delete_row_via_api(api, SHEET, new_id)    # 清理，顺序随之恢复


def test_move_at_first_row_is_idempotent(workbook, api):
    """首行上移不是错误：服务端幂等返回（applied），页面不报错、顺序不变。"""
    rows = rows_sorted(preview(api)["coord_map"], SHEET)
    first_row = rows[0]
    first_id = preview(api)["coord_map"][SHEET][str(first_row)]["record_id"]

    activate_row(workbook, SHEET, first_row)
    workbook.get_by_role("button", name="上移").click()
    workbook.wait_for_timeout(5000)

    after = preview(api)
    assert row_of_record(after["coord_map"], SHEET, first_id) == first_row
    assert workbook.page_errors == []
```

⚠️ **"用 API 造完数据必须 `reload_workbook`"是本文件最容易写错的一处**：页面里的 `snapshot` / `coord_map` 是加载那一刻的快照，API 插入的新行**不在**里面。而操作条是拿页面里的 `coord_map[sheet][行号]` 去查 `record_id` 的 —— 不刷新就点删除，删掉的是**旧的那个 record**。这类错误在断言里表现为"目标行消失了"，但其实是删错了行，**必须靠 `reload_workbook` 从根上避免**（两条用例都已加上）。

⚠️ 用例用 `delete_row_via_api` 收尾做清理，是为了让整套用例**可重复执行**（副本库，清理只是让下次跑时基线一致）。删得不干净不会影响真实数据，只会让"No.1 用例看到 No.0 的残留"——所以清理写在不依赖顺序的位置（用例末尾）。

- [ ] **Step 2: 补编辑守卫场景**

Create `quota/e2e/test_edit_guards.py`：

```python
"""编辑守卫 E2E：脏数据拦截 / 放弃修改还原 / 离开拦截（含 C1 回归）。

这些行为此前只靠 /tmp 临时脚本验证过（离开拦截已改四轮，缺陷全是漏测产物），
本文件把它们固化成回归保护。**全部不写库**。
"""
import pytest

from helpers import (
    activate_row, cell_value, open_workbook, preview, reason_text, rows_sorted,
    wait_cell_value,
)

SHEET = "表三甲"
CONFIRM_TEXT = "有未保存的修改，确定离开吗？"
DIRTY_REASON = "有未保存的修改，请先保存或放弃"


@pytest.fixture
def workbook(page, frontend_url):
    open_workbook(page, frontend_url)
    return page


def _editable_cell(api):
    """找一个当前可编辑的格（用 editable 白名单，别猜列）。"""
    data = preview(api)
    rows = rows_sorted(data["coord_map"], SHEET)
    for row in rows:
        cols = data["editable"][SHEET][str(row)]
        for col in cols:
            if col in ("D", "E"):   # 单位 / 数量一类的可直接填的列
                return row, col
    raise AssertionError("表三甲里找不到可编辑的 D/E 列单元格")


def _type_into(page, sheet, row, col, text):
    """真实用户路径：选中格 → 输入 → 回车（走 set-range-values 命令链）。"""
    activate_row(page, sheet, row)
    page.evaluate(
        "(a1) => window.__univerAPI.getActiveWorkbook().getActiveSheet().getRange(a1).activate()",
        f"{col}{row}",
    )
    page.keyboard.press("Delete")
    page.keyboard.type(text)
    page.keyboard.press("Enter")
    page.wait_for_timeout(800)


def test_dirty_blocks_row_ops(workbook, api):
    row, col = _editable_cell(api)
    _type_into(workbook, SHEET, row, col, "123")

    # 保存按钮上的计数是"脏数据确实被采集到"的证据
    workbook.get_by_text("保存修改（1）").wait_for(timeout=30_000)
    assert reason_text(workbook) == DIRTY_REASON

    for label in ("删除行", "上移", "下移"):
        assert workbook.get_by_role("button", name=label).is_disabled(), f"{label} 应被脏数据禁用"
    assert workbook.get_by_role("button", name="添加定额").is_disabled()

    # ⚠️ 不要在这里断言 "点按钮弹 warning toast"：四个按钮此时都是 disabled，
    # 而 antd 的 disabled 按钮吞掉 click ⇒ onClick 不触发（Task 4 实测：请求数 0、无 toast）。
    # `handleRowOp` 里的 hasDirty 守卫真正的调用方是 Task 5/6 的对话框（onAdd 路径）——
    # 若要在 E2E 里覆盖它，应走"打开对话框 → 提交"的路径，而不是点禁用按钮。
    assert workbook.get_by_test_id("row-op-reason").inner_text().strip() == DIRTY_REASON


def test_discard_restores_grid(workbook, api):
    """放弃修改后网格必须还原（d9565e0 的行为，此前无回归保护）。"""
    row, col = _editable_cell(api)
    original = cell_value(workbook, SHEET, f"{col}{row}")

    _type_into(workbook, SHEET, row, col, "999")
    workbook.get_by_text("保存修改（1）").wait_for(timeout=30_000)
    assert cell_value(workbook, SHEET, f"{col}{row}") == 999

    workbook.get_by_role("button", name="放弃修改").click()
    # 重建实例是异步的，等它把值渲染回原值
    wait_cell_value(workbook, SHEET, f"{col}{row}", original, timeout=60_000)
    workbook.get_by_text("保存修改（0）").wait_for(timeout=30_000)
    assert workbook.page_errors == []


def test_leave_guard_pushstate_navigation(workbook, api):
    """网内导航（点「返回预算表编辑器」）→ 必须弹确认；取消则留在本页。"""
    dialogs = []
    workbook.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))

    row, col = _editable_cell(api)
    _type_into(workbook, SHEET, row, col, "7")
    workbook.get_by_text("保存修改（1）").wait_for(timeout=30_000)

    workbook.get_by_role("button", name="返回预算表编辑器").click()
    workbook.wait_for_timeout(1500)
    assert dialogs and dialogs[0] == CONFIRM_TEXT, f"应弹确认，实际 {dialogs}"
    assert "/workbook" in workbook.url, "取消后必须留在预览页"


def test_leave_guard_popstate_back_button(workbook, api):
    """浏览器后退键 → 必须弹确认（哨兵条目机制）。"""
    dialogs = []
    workbook.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))

    row, col = _editable_cell(api)
    _type_into(workbook, SHEET, row, col, "8")
    workbook.get_by_text("保存修改（1）").wait_for(timeout=30_000)

    workbook.go_back()
    workbook.wait_for_timeout(2000)
    assert dialogs and dialogs[0] == CONFIRM_TEXT, f"应弹确认，实际 {dialogs}"


def test_c1_sentinel_still_guards_after_discard(page, frontend_url, api):
    """C1 回归：干净时后退一次 → 再编辑 → 后退**必须**仍弹确认。

    以前写错去重判据（「这个 URL 上压过哨兵」而不是「当前条目是哨兵」）时，
    这条路径会连确认弹窗都不弹、脏数据静默丢失（commit a135c97 修的正是它）。
    """
    open_workbook(page, frontend_url)
    dialogs = []
    page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))

    row, col = _editable_cell(api)

    # ① 编辑 → 有脏数据（此时会压哨兵）
    _type_into(page, SHEET, row, col, "11")
    page.get_by_text("保存修改（1）").wait_for(timeout=30_000)

    # ② 放弃修改 → 脏数据归零（哨兵条目留在历史里，History API 删不掉）
    page.get_by_role("button", name="放弃修改").click()
    page.get_by_text("保存修改（0）").wait_for(timeout=30_000)
    wait_cell_value(page, SHEET, f"{col}{row}", cell_value(page, SHEET, f"{col}{row}"))

    # ③ 干净状态下按一次后退（无弹窗，落在哨兵下面那条同 URL 条目上）
    page.go_back()
    page.wait_for_timeout(2000)

    # ④ 再编辑 → 必须重新确认"当前条目不是哨兵"并压一条新的
    dialogs.clear()
    _type_into(page, SHEET, row, col, "12")
    page.get_by_text("保存修改（1）").wait_for(timeout=30_000)

    # ⑤ 后退必须弹确认 —— C1 就是在这里静默丢数据的
    page.go_back()
    page.wait_for_timeout(2000)
    assert CONFIRM_TEXT in dialogs, f"C1 回归：后退必须弹确认，实际 {dialogs}"
```

⚠️ 三个**执行时必须现场核实、按实际改**的点（不是可选）：
1. `_editable_cell` 里挑的列字母（`D`/`E`）要对照 `editable[SHEET]` 的真实内容确认；如果这些列在当前 session 不可编辑，就换一个**确实在 `editable` 里**的列，别硬编码。
2. `get_by_text("保存修改（1）")` 依赖按钮文案里的**全角括号**，与 `BudgetWorkbook.jsx:530` 的 `保存修改（{dirtyCount}）` 一致；若文案改了要同步。
3. `_type_into` 用键盘输入来产生脏数据。**若 `page.keyboard.type` 没有让计数变成 1**（例如焦点不在 canvas 上），改用点击 canvas 定位后输入，或改用 facade 的 `setValue` —— 但用 `setValue` 前**必须确认它确实走 `sheet.command.set-range-values` 命令链**（否则脏数据采集不到，用例会变成恒真的假绿灯）。

- [ ] **Step 3: 跑全部 E2E**

Run:
```bash
cd /home/clawhelper/telechat-latest/quota/e2e && ./run_e2e.sh -q
```
Expected: 全部 `passed`（首次约 2–5 分钟，含两次服务冷启动）

若某条失败：**先判断是用例写错了还是产品缺陷**，两者都要如实报告，不要为了让用例变绿而放宽断言（"断言写松"正是本项目已复现过的假绿灯来源）。

- [ ] **Step 4: 确认原库没被动过**

Run:
```bash
cd /home/clawhelper/telechat-latest && git status --porcelain && ls -l --time-style=full-iso quota/data/quota.db
```
Expected: 只有 ` M quota/data/quota.db`；且该文件的 mtime **早于**本次 E2E 开始时间（说明 E2E 只写了副本）。

- [ ] **Step 5: 提交**

```bash
cd /home/clawhelper/telechat-latest && git add quota/e2e/test_row_ops.py quota/e2e/test_edit_guards.py && git commit -m "test(e2e): 行操作/脏数据拦截/放弃修改还原/离开拦截三路径+C1 回归 场景入库"
```

---

## Self-Review（写完后按 spec 逐项核对的结果）

**1. Spec 覆盖**

| spec 条目 | 落在哪个 Task |
|---|---|
§7 各表插入语义（含 §7.1 跨段 / §7.2 继承大类） | Task 6（前端分流）+ 计划 1（服务端语义） |
§8.1 操作条 | Task 4（按钮/禁用/供货类型）+ Task 5/6（插入分流） |
§8.2 脏数据拦截 | Task 4 Step 2（`handleRowOp` 的守卫）+ Task 8（用例钉住） |
§8.3 E2E 可观测性（D11 常驻 DEV-only 钩子） | Task 1 |
§9 错误处理（400 文案） | Task 2（`parseRowOpError` + `ERR_TEXT`）+ Task 4 Step 2（`message.error`） |
§10.2 E2E 五个必覆盖场景 | Task 7（基建）+ Task 8（五个场景全在） |
§11 第 5 项（读选区） | **T0 已完成**（结论写在本计划 §0.2） |
§12 D1–D12 | 见下"决策对照" |
§13 风险表 | "E2E 依赖 DEV 钩子"→ Task 1；"选区 API 不可用"→ §0.2 已实测可用；"客户端陈旧快照"→ Task 2 的 `unknown_record` 文案 |
§15 T0–T5 | T0=§0.2（已完成）、T3/T4=Task 3–6、T5=Task 7–8 |

**决策对照**：D1（网格外）= 全篇前提；D2（服务端执行+整体替换）= Task 4 `handleRowOp`；D3（record_id 定位）= Task 2 `rowEntryOf`；D4（服务端带出）= Task 5/6 不预解析；D5/D9/D10 = 计划 1；D6（主材按供货段）= Task 4 的供货类型 + Task 6 验证；D7（设备继承大类）= Task 4 的 `SHEETS_REQUIRING_ANCHOR` + Task 6；D8（脏数据拦截）= Task 4；D11 = Task 1；D12（不删编辑器）**本计划全篇没有触碰 `BudgetEditorPage`**。

**2. 占位符扫描**：全文没有 TBD / "类似 Task N" / "加上适当错误处理" 之类。每个改代码的步骤都给了**完整代码**。两处"现场核实"（Task 8 Step 2 末的三点、Task 7 Step 5 的探因命令）都给出了**确定的判据与替代做法**，不是待填空白。

**3. 命名一致性核对**

- `rowEntryOf` / `hasAnyRow` / `parseRowOpError` / `buildInsertPayload` / `ADD_LABELS` / `SUPPLY_TYPES` / `ROW_OP_SHEETS` / `QUOTA_SHEETS` / `SHEETS_REQUIRING_ANCHOR` / `ERR_TEXT` —— 定义在 Task 2，使用在 Task 4/5/6，名字逐字一致
- `PreviewRowToolbar` 的 props（`sheetName/selectedRow/coordMap/dirtyCount/saving/supplyType/onSupplyTypeChange/onOp/onAdd`）—— 定义在 Task 4 Step 1，传入在 Task 4 Step 2，一致
- `QuotaPickerModal` 的 props（`open/budgetType/submitting/onCancel/onPick`）与 `WorkItemPickerModal`（`open/submitting/onCancel/onPick`）—— 定义与传入一致
- `handlePickQuota` / `handleAdd` / `handleRowOp` / `anchorIdOf` —— 定义在 Task 5，Task 6 复用，未改名
- E2E：`preview` / `row_of_record` / `rows_sorted` / `open_workbook` / `activate_row` / `cell_value` / `wait_cell_value` / `reason_text` / `insert_row_via_api` / `delete_row_via_api` / `reload_workbook` —— 全部在 `helpers.py` 里定义（Task 7 Step 3），Task 8 的 import 与用法一致

**4. 已知缺口（如实记录，不在本计划范围）**

- spec §10.1 第 11 项「溢出不回归」（往表四设备大类五插一行后验算小计公式）—— 属**后端**覆盖范围，计划 1 未做、本计划也不做；但 Task 6 的手动验证会往设备表插行（大类三已溢出，必然走 `insert_rows`），可作为一次人工观察。**是否补成后端 pytest 由用户决定。**
- 后端遗留 **I-3**（`/tmp/q13_e2e.py` 真实数据 E2E 未入库、"五张表真实坐标"无自动化护栏）与 **M4**（`test_preview_rows_api.py` 1823 行模板收敛）—— 本计划的 E2E **部分**覆盖了 I-3 的意图（真实数据坐标），但那是在副本库上、且只覆盖会话 13；是否把 I-3 彻底核销仍是独立决定。
- spec §11 第 1–4 项（数据验证是否 mock / 右键菜单 / 编辑态事件 / 格内浮层）—— 属第二版，本计划不做。

---

# 落地记录

> 与计划 1 同样的用法：每个 Task 完成后在这里追加一段**实际发生了什么**（含与计划不符之处与被证伪的判断），
> 供后续 Task 接手。**Step 的勾选框不维护**，进度以本节为准。

## 落地记录 · Task 1（`ae71dac`）

**状态**：DONE_WITH_CONCERNS → 经两阶段审查后收口（spec 审查：逐条相符；代码质量审查见下）

**改动**：`quota/frontend/src/lib/univer/setup.js`（DEV-only 钩子）、`quota/frontend/vite.config.js`（`/api` 代理 target 支持 `VITE_API_TARGET`），共 2 文件。

### ⚠️ 计划缺陷（实测才发现，已订正本文档 Step 2/Step 3）

`vite.config.js` 里用 `process` 会触发 eslint `no-undef`：`frontend/eslint.config.js:10-19` 对该项目 `**/*.{js,jsx}` 只声明了 `globals.browser`。**计划初稿写的「Expected: 无输出」是错的**（写计划时没真正跑过这一步）。处置：在该文件顶部加文件级豁免 `/* global process */` 并写明原因；**不去改 `eslint.config.js`**（给所有前端文件放开 node globals 的代价大于收益）。

审查者用 `npx eslint --no-inline-config vite.config.js` 复现了 `no-undef`（exit=1），确认那行指令**真的在起作用**、位置有效。

### 顺带拿到的证据（比计划要求的更强）

- 「生产构建不含 `__univerAPI`」这一条，计划因禁止 `vite build` 而列为未验证。审查者用**同一套原语**给了强旁证：
  `npx esbuild src/lib/univer/setup.js --define:import.meta.env.DEV=false --minify` → 产物里 `__univerAPI` **出现 0 次**；对照组（`--define:...=true` 或不 define）→ **1 次**。
  机制依据是 Vite 官方文档的明确表述（这些常量 "statically replaced at build time to make tree-shaking effective"）+ 默认 `build.minify: 'esbuild'` 的 DCE。
  ⚠️ **不要引用 vite dist 的具体行号**：我（编排者）最初记的 `node_modules/vite/dist/node/chunks/node.js:34573/22876-22879` 经第二位审查者实测**不可复现**（`grep -rc "import\.meta\.env" node_modules/vite/dist/` → 0 命中，而同目录 `grep -rc loadEnv` 有命中，说明搜索有效）——推测 Vite 8 已把这段下沉到 rolldown/oxc 依赖。结论不变，但那两个行号**不是有效证据**。
  **局限要说清**：这是间接证据，不覆盖整个打包图（动态属性访问会把字符串带进产物）。要终局确定性仍需 `vite build` + `grep -r __univerAPI dist/`。
- 运行时验证由审查者**独立重跑**（自写只读探针 `/tmp/rev_hook_probe.py`）：`hasAPI: true`、15 张表、**53 个请求全是 GET、零写请求** ⇒ 该验证没有污染 `quota/data/quota.db`。

### 修复轮（两轮，均由同一执行者 + 审查者把关）

| 提交 | 内容 | 触发 |
|---|---|---|
`a1aada8` | DEV 钩子加清理 + 契约写入 docstring + 注释收敛 | 代码质量审查 Minor-1/2/5 |
`e38be93` | **按实例判身份**（`devExposedUniver === univer`）+ JSDoc 说明移位到 `@param` 之前 | 复审 Minor-A/B/C |

### 🔴 本 Task 最有价值的发现：一个"名不副实的守卫"

计划初稿（我写的）给 DEV 指针设了一个"身份守卫"：

```js
let devExposedAPI = null;
// create：  devExposedAPI = univerAPI;  window.__univerAPI = univerAPI;
// dispose： if (devExposedAPI === window.__univerAPI) { delete window.__univerAPI; … }
```

复审者指出并证明：这两个变量**永远成对赋值、成对清空**（唯一写入点就那几行），不变式恒成立 ⇒ 该判据**等价于 `Boolean(window.__univerAPI)`**，**根本不携带"是哪一个实例"的信息**。后果：一旦出现"晚到的 `disposeUniver(旧实例)`"（此时指针已指向新实例 B），守卫仍为真 ⇒ **照样会删掉 B 的指针** —— 正是注释声称要避免的事。**结果对、理由不成立。**

修法：判据挂到 **`univer` 实例**上（`devExposedUniver === univer`）。执行者随后写了决定性探针（`/tmp/minor2_probe.py`）自证新判据真的按实例判：
- **S3**：指针指向 B 时记录"**旧判据此刻为 `true`**"（即旧写法必删）；
- **S4**：对**另一个**实例调 `disposeUniver` ⇒ 指针**仍在、仍指向 B、仍可用**（且入参的 `dispose()` 确实被调用）；
- **S5**：对当前实例调 ⇒ 指针被删（证明判据不是"永不删"）。

> **教训（可迁移）**：写"守卫"时先问一句「**这条判据在两个变量上做比较，它们会独立变化吗？**」
> 若两个变量只在同一处成对读写，这个比较就是恒真式，**等于没写**。真正的身份判断必须锚在**独立来源**上。

### 📌 遗留

- **未做终局验证**：`vite build` + `grep -r __univerAPI dist/`。是否要做由用户定（成本：一次带 Univer 的完整构建）。
- **给 `frontend/.gitignore` 补 `.env`**（审查 Minor-3）：现在只有 `*.local`，而 `frontend/.env` 若存在会被提交；且因 Vite 把 `.env` 的加载推迟到 config 求值之后，写进 `.env` 的 `VITE_API_TARGET` 会**静默不生效**（`vite.config.js` 里已加注释提醒）。需动第三个文件 —— **待用户裁定**。
- **不采纳 `import process from 'node:process'`**（审查 Minor-4）：lint 实测可通过，但审查者**没有**实跑验证 Vite 8 的 config 加载能否处理该内置模块 import；现写法（`/* global process */`）已由计划明确授权且有复现证据（去掉即 `no-undef`），**改动的风险大于收益**。
- **`BudgetWorkbook.jsx` 的 `cancelled` 分支**（执行者顺带报的既有瑕疵）：`createUniverInstance` 后立刻 `disposeUniver`，DEV 指针会被删又建。**推理上不可达** —— 该 effect body 全同步（`createUniverInstance` 是同步函数），cleanup 不可能在 body 中途运行。**不处理**，仅记录。
- **Task 7 必须写明**（审查 Minor-7）：E2E 启动器要注明**必须跑 dev server**（`vite preview` 是生产构建、`import.meta.env.DEV` 为 false、钩子不存在，届时表现为超时而非明确报错）；并给 `wait_for_function("!!window.__univerAPI")` 加清晰的失败文案。**已写入下方 Task 7 的补充要求。**
- 执行者报告有两处失真（不影响代码，记录以备参考）：称工作区只剩 `quota.db` 一个 ` M`（实际当时还有本计划文档的 ` M`，那是**我（编排者）**改的）；称 `vite.config.js` 新增 3 行（实际 4 行，含一个空行）。

## 落地记录 · Task 2（`b152c49` → `992df6f`）

**状态**：DONE → 两阶段审查（spec ✅ / 代码质量 Approved with minor issues）→ 修复后收口

**改动**：新建 `quota/frontend/src/lib/preview/rowOps.js`（约 153 行，零 import）+ `quota/frontend/src/lib/api/preview.js` 追加 `rowOp()`。

### 🔴 本节代码与初稿有实质差异 —— 以文件为准

**本计划的 Task 2 Step 2 代码块是初稿，已不是最终实现。** 最终以
`quota/frontend/src/lib/preview/rowOps.js` 为准，差异（均为审查意见）：

1. **`parseRowOpError` 的两处优先级修正（Important，都真实影响用户看到的文案）**
   - **I-1**：初稿的 `ERR_TEXT[code] || r.detail || …` 让 `ERR_TEXT` 优先，而 `ERR_TEXT.workload_unresolved = '解析不出该集成内容的单位工日'` **恰恰是后端 commit `e5e4bac` 刻意废掉的固定文案**（后端改为**透传 `hit.message`**，用来区分「无匹配」与「**多命中需消歧**」，见 `agent.py:1094-1097`）⇒ **前端在展示层把已修复的问题复活了**。修法：该 code 让 `r.detail` 优先，`ERR_TEXT` 仅作回落。
   - **I-2**：`/preview/save` 的 `rejected[]` **只有 `reason`、没有 `code`**（`preview_edit.py:266-316`），而后端在 `rejected` 之外附了一句**字符串** `detail`（`agent.py:1344`）。初稿在 `rejected` 非空时把这句话丢弃 ⇒ 界面显示「未知错误；未知错误」。修法：抽出 `summary`（字符串 detail）并在"条目认不出信息"时兜底。**对 `/preview/rows` 零影响**（那里 `detail` 是对象，`summary` 恒为空串）。
2. **`codes` 的注释写明不对称**：`/preview/save` 用 `reason` ⇒ 该路径 `codes` 恒为空，**调用方不能用它分支**。
3. **零 import 从"现状描述"升级为"不变量 + lint 护栏"**：
   `/* eslint no-restricted-imports: ["error", { "patterns": ["react", "antd", "axios", "@univerjs/*"] }] */`
   —— 前端没有测试框架，这些断言的唯一执行手段是裸 node；一旦这里 import 了东西（哪怕一行 antd `message`），断言静默失效而没人发现。执行者做了**两向对照**验证护栏真的会拦（加 `import { message } from 'antd'` → 报 `no-restricted-imports`，还原后 exit=0）。
4. **`rowEntryOf` 用 `??` 而非 `||`**（条目若为 falsy 的 `0`/`''` 不该被换成 null），并删掉冗余的 `String()`。
5. **`SUPPLY_TYPES` 明确为"刻意重复"**：与 `EditableMaterialTable.jsx:8` 逐字重复是**决定**，不是疏漏 —— 结构化编辑器按 D12 最终退场，反向 import 会制造注定要拆的依赖。
6. **`buildInsertPayload`**：表四设备改显式分支；尾行兜住"未知 sheet"并注明由服务端 `unknown_sheet` 拒绝（**刻意不 throw**，保持本文件无异常路径）；JSDoc 补"`extra` 缺字段 ⇒ 键被 JSON 丢弃 ⇒ 服务端 `missing_*` 400，属安全失败"。

### 被证伪的一条审查结论（记录下来，避免后人再传播）

spec 审查者认为 `rowEntryOf` "只认字符串键，Python 侧构造的字典会全 `null`"（O2）。代码质量审查者**实测证伪**：JS 的成员访问本身就把下标强制转字符串，`{20: x}` 与 `{'20': x}` 是同一属性 ⇒ `rowEntryOf({'表三甲': {20: {…}}}, '表三甲', 19)` **命中**。真正会失效的是 `Map`，而 `coordMap` 全仓库只有两个赋值点（`BudgetWorkbook.jsx:221` / `:494`）且**都来自 HTTP JSON** ⇒ 该失败模式在本代码库不可达。**结论：不修。**

### 值得后续 Task 沿用的做法

- 纯函数层用**裸 node + `assert`** 做 TDD 与回归（本项目前端无测试框架、且 spec 禁止引入新 Node 依赖）：`node --input-type=module -e "…"` 或落 `/tmp/*.mjs`。
- 审查者用"**加一行临时 import 看 lint 是否报错 → 还原 → 再跑一次确认 exit=0**"的两向对照来证明护栏有效 —— 这是验证"某种保护真的在起作用"的通用范式。
- 4 处后端源码行号引用（`agent.py:731-737`、`budget_workbook.py:280`、`preview_rows.py:36-46`、`EditableMaterialTable.jsx:8`）经审查者抽查**全部属实**。

## 落地记录 · Task 3（`4620bb9` → `5325602` → `502ec50`）

**状态**：DONE_WITH_CONCERNS → 两轮修复后收口。执行者用**真实浏览器 + 真实 Univer + 隔离副本库**（自建 `/tmp/t5_probe.py`）采集数据，并用"注释掉监听"的**因果对照**证伪/证实结论。

**改动**：只改 `quota/frontend/src/components/BudgetWorkbook.jsx`。

### 🔴 最重要的发现：T0 的一条结论是错的（已在 §0.2 订正）

| | 内容 |
|---|---|
**T0 原结论** | "订阅在程序化 `activate()` / 鼠标点击 / 方向键 / 同格重复点击下都会触发" |
**实测真相** | `onSelectionChange`（底层 `selectionMoveEnd$`）**不响应程序化 `activate()`**。T0 的 `P4a_afterActivate: 1` 其实是**订阅注册时自身补发的那一次**。对照实验：订阅后**静置无交互** → `after=1`；随后 `getRange('B33').activate()` → `count=0` |
**影响** | 若不处理，E2E 用 facade 设选区时操作条不会刷新 |

**解法（比"键盘微动"更根本）**：程序化 `activate()` **会**派发命令事件 **`sheet.operation.set-selections`** ⇒ 在 `disposables` 里追加订阅它、命中即刷选区。因果对照（注释掉该监听重跑同一路径）：

```
[BEFORE_after_programmatic_activate_A20]  probe.row = 5（旧值）  facade.row = 20  ❌ 不一致
加回监听后                                probe.row = 20        facade.row = 20  ✅ 一致
```

⇒ **选区状态现在在"所有设置选区的路径"下都准确**，不再只对用户手势准确。附带实测：该命令在 **鼠标点击 / 方向键 / 拖拽（每步 move 一次）/ 切表 / 程序化 activate** 下都会派发；`doc.operation.set-selections` 与它并存，只订阅 `sheet.` 那条已足够。

### 次重要的发现：切表/首次挂载时同步读选区恒为 `null`

`ActiveSheetChanged` 派发期间 `getSelection().getCurrentCell()` 与 `getActiveRange()` **都是 null**（用 `params.activeSheet` 直读也一样），下一拍才恢复（新表默认 A1）。⇒ 这两处的读选区必须**延后一拍**：新增 `readSelectionDeferred()`（`setTimeout(…, 0)` + **复用 effect 里已有的 `cancelled` 守卫，不新增状态**），用在首次读取与 `ActiveSheetChanged` 里；`onSelectionChange` 那处仍用同步读。

实测修复前后：首次挂载/切表 `row` 由 `null` → `1`；**连续快速切两次表**最终仍是最后点的那张（无"晚到定时器改回旧值"）。

### 计划代码与实现的三处差异（以文件为准）

1. **`selection` 在本 Task 里必然"赋值未使用"**（Task 4 才消费）⇒ 在 state 那行加了 `// eslint-disable-next-line no-unused-vars`。**Task 4 落地时要删掉它**（那时 `selection` 已被消费）。
2. **计划里那句 `// eslint-disable-next-line react-hooks/set-state-in-effect` 是多余的**：本仓库 `eslint-plugin-react-hooks@7.1.1` 对"经函数间接调用 setState"不报该规则；加上反而被报 `Unused eslint-disable directive` ⇒ 已删掉该指令（保留了说明注释）。
3. 新增了 `readSelectionDeferred` 与第六个订阅（见上）。

### 验收数据（覆盖矩阵，probe＝React 侧算值 / facade＝直读）

| 路径 | 一致 |
|---|---|
初次挂载 / 切表（表三甲、表三丙） | ✅ `row=1`（非 null） |
**程序化 `getRange('A20').activate()`** | ✅ `20` |
真实鼠标点击 / `ArrowDown` / `ArrowRight` | ✅ |
连续快速切两次表 | ✅ 最终为最后点的那张 |
脏数据采集无回归 | ✅ 输入后 `保存修改（1）`、放弃后 `保存修改（0）`、`pageerror_count=0` |

### 📌 遗留

- **本 Task 无仓库内回归保护**：上述验证全在 `/tmp` 一次性探针里（`quota/e2e/` 属 Task 7）。**Task 7 应把"覆盖矩阵"至少固化成 2 条用例**（程序化 activate → 操作条可用；切表 → 选区跟随），否则这轮踩到的坑没有护栏。
- `doc.operation.set-selections` 是否需要一并订阅**未探明**（当前只订阅 `sheet.` 那条，已满足需求）。
- 提醒后续 Task：删 TEMP 钩子时**不要用 `grep -c "__wb"` 判净** —— 文件里本就有既存的 `__wbSentinel`（离开拦截的正式代码）会误报；用临时钩子专名。

## 落地记录 · Task 4（`2bffff6` → `7b5d044`）

**状态**：DONE_WITH_CONCERNS → 执行者自己的实测报出两条问题，其中一条是真缺陷 → 修复后收口。

**改动**：新建 `quota/frontend/src/components/PreviewRowToolbar.jsx`；修改 `BudgetWorkbook.jsx`（挂操作条 + `supplyType` state + `handleRowOp` + 删 Task 3 的临时 lint 指令 + 订正 `IRange[]` 注释）。

### 🔴 真缺陷（已修，`7b5d044`）：`hasAnyRow` 让细表插入**永久禁用**

`coord_map['集成工作量细表']` 在 session 13 里**有 10 行、`record_id` 全是 `null`**（生成器派生的**预填显示行**；DB 表 `integration_workload_entries` 是 0 行）⇒ 旧判据 `hasAnyRow`（"有没有键"）为真、`hasAnchor` 为假 ⇒ `canInsert` **恒为假**，而它本该走"无锚点插入"。**§0.5 决策 A 那条分支永远走不到，Task 6 会直接卡死。**

**根因是判据选错**：该看"有没有 **`record_id` 非 null 的条目**"（＝有没有真正的 DB 记录），不是"`coord_map` 有没有键"。修法：`hasAnyRow` → **`hasAnyRecord`**（`Object.values(...).some(e => Number.isInteger(e?.record_id))`），插入条件 = `hasAnchor || !hasAnyRecord(...)`。

修复后实测（隔离副本库 + 真实浏览器，**四条路径全部只读断言**）：

| 情形 | 结果 |
|---|---|
细表（选中预填行） | 插入 **enabled**、原因文案空；删/移仍 disabled ✅ |
表三甲（表头行） | 插入 disabled +「请先选中一行数据…」 ✅ |
表四设备（无锚点） | 插入 disabled +「表四设备需要先有一行已有设备（新行继承它的大类）」 ✅ |
参数表（不在五张表内） | 四按钮 disabled +「当前工作表不支持行操作（…）」 ✅ |

### 🔴 探查结论：细表的预填行与 DB 行 **either/or，不叠加**

直接打隔离后端 `{"op":"insert","sheet":"集成工作量细表","after_record_id":null,"work_item":"高端服务器","attr":"新增"}`：

- **HTTP 200**、`applied: true`
- 重建后 `coord_map['集成工作量细表']` **只剩 1 行（第 11 行）**、`record_id` 整数 1 个 / `null` **0 个**
- 副本库确有 1 行（`id=10, sort_order=1, unit='台', unit_days=8.0`），再拉 `GET /preview` 复核稳定
- **原 10 条预填行整体消失**。根因：`budget_workbook.py:222-235` 的 `_wl_payload = 真 DB 行 if _wl_rows else prefill_workload_entries(...)`
- ⇒ Task 6 的锚点只能是 `null`；且**必须处置"插一行后另外 9 条预填行消失"这个用户可见现象**

### 计划缺陷（已订正）

1. **`hasAnyRow` 的判据** —— 见上（真正的缺陷，不是文档问题）。
2. **"脏数据时点按钮会弹 warning"是错的**：四个按钮此时都 `disabled`，而 **antd 的 disabled 按钮吞掉 click** ⇒ `onClick` 不触发（实测 `/preview/rows` 请求数 0、无 toast）。`handleRowOp` 里那条 `hasDirty → message.warning` **从操作条路径不可达**，真正调用方是 Task 5/6 的对话框（`onAdd`）。**保留该守卫是对的**，但 Task 7/8 的 E2E **不能断言 toast**（计划里那条已订正为断言 `data-testid="row-op-reason"` 的文案）。
3. `IRange[]` 注释订正（"不带 sheet 维度"不准确）。

### 验收方式值得沿用

执行者**没有直接写真实库**，而是复制 `quota/data/quota.db` 到 `/tmp`、用 `DATA_DIR` 起第二个后端（8011）+ 第二个 dev server（5175，`VITE_API_TARGET` 指过去），在**副本上做真实点击**，并核验真库 md5/mtime/行数**前后一致**。⇒ 这套"隔离双实例"就是 Task 7 要固化进 `quota/e2e/` 的做法，`vite.config.js` 的 `VITE_API_TARGET` 支持（Task 1）在这里第一次真正被用上。

### 技术细节（记下来省得再踩）

- **antd v6 的 message DOM 是 `.ant-message` / `.ant-message-notice-title`**（不是 v5 的 `.ant-message-notice-content`）—— 用旧选择器抓不到 toast 文案。
- 行操作后 `record_id` **每次都变**（bulk-upsert 整表重插，实测 83… → 158…）—— 这正是"操作后立刻清空选区"那条落地补充要防的窗口。
- 执行者用 `button.disabled`（DOM 属性）判 disabled 比 `get_by_role` 更稳。

### 收口（`b2bacc0`，代码质量审查 I-1/I-2/M-1）

- **`handleRowOp` 改为返回布尔**（`false` = 被拦截或失败 / `true` = 真成功）⇒ **Task 5/6 的调用点必须写成 `if (await handleRowOp(...)) setPickerOpen(false);`**，否则失败时弹窗也会关掉、用户以为自己取消了。
- 抽出 `applyServerSnapshot(data)`（保存 / 行操作共用的 4 行落地）；**刻意不含 `setSelection`** —— 保存不移动行，"行号 ↔ record_id" 映射不变，清空只会带来一帧无谓的禁用闪烁。
- 订正 JSDoc 的事实性错误（原写"成功时只有三步"，实际还有 `setDirty`/`setSelection`）。

### 🔴 我（编排者）给的一条验收判据被证伪（记下来，防止后人重犯）

我要求"保存成功后断言 `row-op-reason` 为空、选中行没变成 1"，用来证明"保存不清选区"。执行者实测发现**这条断言的前提不成立**：`/preview/save` 的响应带 `snapshot` ⇒ `setSnapshot(新对象)` ⇒ 那个依赖 `[snapshot, editable, coordMap, renderKey]` 的 effect 重跑 ⇒ **重建 Univer 实例** ⇒ 新实例选区默认 A1 ⇒ 延后读回 `row=1`。**所以保存后选区必然回到第 1 行，与 `applyServerSnapshot` 清不清选区无关**（改动前的代码同样如此，已用"同脚本同副本库跑 HEAD vs 新版本、观测逐字节相同"证明）。

它的替代做法值得沿用：用**临时钩子记录 `selection` 的每一帧**，并加**反向对照**（故意把 `setSelection` 塞进 `applyServerSnapshot` → 该测试报 `RESULT_2_DISCRIMINATING=False`，证明它真能抓住这个回归；还原后恢复 `True`）。

### 📌 本次新暴露的、**spec 未覆盖**的功能缺口（待用户裁定）

**保存后选区不保留**：由于保存会整体重建，用户改完一格点保存后，选中行会跳回第 1 行（表头行）⇒ 操作条变禁用、要继续操作得重新选行。这不在 spec 范围内（spec 只要求"脏数据拦截"），但**是真实体验缺口**。修法需要"重建后回写原选区"，属独立小改进。

## 落地记录 · Task 5（`63f0df7` → `2550766`）

**状态**：DONE_WITH_CONCERNS → 两阶段审查（spec ✅ / 质量 Approved with minor issues）→ 修复后收口。

**改动**：新建 `quota/frontend/src/components/QuotaPickerModal.jsx`（117 行）；`BudgetWorkbook.jsx` 接线（`anchorIdOf` / `handleAdd` 分流 / `handlePickQuota` / `onAdd={handleAdd}` / 挂载对话框）。

### 🔴 质量审查抓到的真坑（I1，已修）：成功路径的状态残留 → **会重复插入同一条定额**

`keyword / rows / picked` 三个 state 活在 `QuotaPickerModal` 组件本身，而该组件只要活动表 ∈ QUOTA_SHEETS 就**始终挂载** ⇒ `destroyOnHidden` 只销毁 Modal **子树**（Input/Table 的 DOM），**对这三个 state 完全不起作用**。真正的重置只有 `close()`，而 `close()` 只接在 `onCancel` 上：

- 取消路径干净 ✅
- **成功路径**是父组件直接 `setPickerOpen(false)`、**绕过 `close()`** ⇒ 插入成功后三个 state 全残留 ⇒ 下次打开同一张表：上次搜索结果还在、上一条定额仍被选中、OK 直接可点 ⇒ **点 OK 会再插一条同样的定额**。

**修法**：重置挂到 **`open` 信号**上（`useEffect([open])`，`!open` 时清空），`close()` 退化为 `() => onCancel()`；**删掉 `destroyOnHidden`**（在此结构里是安慰剂）。修复后实测（隔离副本库 + 真实浏览器，18 条断言全过）：成功路径重开 → 搜索框空/列表空/无选中/确定 disabled；取消路径同样干净；重开后再次插入正常。

> **教训（可迁移）**：`destroyOnHidden` 只销毁子树，**清不掉组件自身的 state**；"打开→填→提交"类对话框的重置必须挂在 `open` 信号上，且要同时覆盖"取消"与"成功"两种关闭方式。

### 裁决：`hasDirty` 守卫从**所有** UI 路径不可达 —— 保留为防御性双保险

Task 4 时只知道它从操作条不可达（按钮 disabled 吞 click）；Task 5 实测发现**对话框路径也不可达**：脏数据时「添加定额」按钮本身就被 `canInsert`（含 `!dirty`）禁用 ⇒ `handleAdd` 根本不会被调用。spec 复审裁决：**保留守卫、不要让按钮可点**——可见的拦截是"按钮禁用 + 原因文案"（持久且带解释），比一次性 warning 更强；让按钮可点属于行为回退。⇒ **Task 7/8 的 E2E 不得断言 warning toast，只能断言 disabled + 文案**。

### 其它已修/已记

- **搜索竞态**（M1）：连续搜索时慢的旧响应会覆盖新列表并弹「没有匹配」⇒ 加 `seqRef` 请求序号守卫（`finally` 也守卫，否则旧请求会把新请求的 loading 关掉）。
- `(h.machines || [])` 冗余清理；`onOk` 加 `if (!picked) return;`。
- `handlePickQuota` 依赖 **Modal 遮罩 + 焦点圈禁**保证"确定那一刻"与"打开那一刻"的选区一致 —— 已写进注释（防止将来有人加 `mask={false}`）。
- ⚠️ **eslint 指令的落点教训**：`react-hooks/set-state-in-effect` 报在 **`setKeyword('')` 那一行**（不是 `useEffect` 行）——disable-next-line 必须**紧贴报错行**，放在 `useEffect` 上方会报 `Unused eslint-disable directive`。与 Task 3 的发现一致：该规则对"经函数间接调用 setState"不报、对 effect 内**直接**调用才报。

### 留给 Task 6 的口子

`handleAdd` 里「集成工作量细表 → `setPickerOpen(true)`」分支已就位，但对话框挂载条件是 `QUOTA_SHEETS.includes(...)` ⇒ **在细表上点「添加集成内容」目前没有反应**（不渲染任何对话框）。Task 6 必须接上，否则该按钮是个哑按钮。

### 环境备注

跑隔离后端若报缺 `aiosmtplib`：`pip install --user aiosmtplib`（系统 python3 用户 site，已装，未动仓库）。

## 落地记录 · Task 6（`332ed33`）

**状态**：DONE → 合并式审查（规格 ✅ / 质量 Approved with minor issues）→ Minor 已修。

**改动**：新建 `quota/frontend/src/components/WorkItemPickerModal.jsx`（约 97 行）；`BudgetWorkbook.jsx` 挂第二个对话框（条件 `selection.sheetName === '集成工作量细表'`，**接上了 Task 5 留下的哑按钮口子**）。

### 实测（隔离副本库 + 真实浏览器，8 项全过）

| 项 | 结果 |
|---|---|
细表（DB 0 行、10 条预填行）选中预填行 → 「添加集成内容」 | 对话框打开、work_item 按 category 分组可搜索、attr 4 项 |
插入成功 | toast「已插入」；**预填 10 行消失、只剩新插 1 行**（用户已裁定接受）；新行 `unit=台`、`unit_days=8.00` 由服务端带出（`__univerAPI` 读格核对，与 `resolve` 一致） |
**多命中**（操作系统安装/新增） | toast 为**后端透传的成因原文**「多个匹配,请传item_name消歧」⇒ **Task 2 的 I-1 修复在真实链路生效** |
表四主材跨段 | 甲供锚点 + 乙供类型 ⇒ 新行落**乙供段末尾**（coord 行 45），不在甲供锚点后 ✅（spec §7.1） |
表四设备继承大类 | 新行 `sort_order=2` 紧跟锚点（sort 1）、`equipment_category` 同为「二」，网格上落在锚点与下一设备之间、后续行下移 ✅ |
`pageerror` | 0 |

⚠️ **「表四设备无大类锚点」的 UI 路径在 session 13 不存在**（所有设备行都在有大类的段内）⇒ 用 **API 级**验证替代：`POST /preview/rows {after_record_id:null}` → 400 `unknown_category`。**前端 toast 文案链路未实跑**，由 Task 7/8 的 E2E 补。

### 审查结论（合并式：规格 + 质量）

- **规格全过**（3 条批准适配照做）；**两个对话框不串台有结构保证**：`QUOTA_SHEETS` 不含细表 ⇒ 两挂载条件互斥；即便程序化路径串台，最坏是"多弹一个未请求的对话框"，`handlePickQuota` 现读 `selection.sheetName`，**不会拿细表上下文插错数据**。
- **Minor-1（已修）**：重置方向写反了（代码"打开时清"、注释说"关闭时清"）⇒ 统一为**关闭时清**（与 QuotaPickerModal 同向），消除"打开瞬间闪一帧旧选择"。由编排者直接修复（`task` 工具当时连续故障）。
- **裁决：不抽通用 PickerModal**（剩余 Task 7/8 是 E2E，不会有第三种对话框；两调用点差异实质）；**options 不缓存**（每次打开取最新，避免陈旧缓存引入第二处状态）。

### ⚠️ 工具故障记录

`task` 子代理派发在本轮多次报 `missing required argument subagent_name`（提示词较长时稳定复现）⇒ **派发提示词要尽量精简，规格细节指向计划文件的具体小节**；小修复可由编排者直接做。

