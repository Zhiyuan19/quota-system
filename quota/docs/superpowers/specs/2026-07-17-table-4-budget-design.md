# 表四主材 / 表四设备 预算生成与编辑 — 设计文档

**日期**：2026-07-17
**作者**：Athena + Claude
**状态**：已批准，待 plan → 实现

---

## 1. 背景与目标

### 1.1 现状

quota 项目当前 `quota_generate_budget` agent tool 只产出 **表三甲**（建筑安装工程量预算）和 **表三丙**（仪器仪表使用费预算）两个 sheet。用户在 `BudgetEditorPage` 可以预览/编辑这两张表并填工日定额，单价由 DB 派生计算。

### 1.2 目标

学习原模板 `/home/clawhelper/telechat-latest/2026年广东公司超节点二期配套建设项目-预算20260326.xlsx` 的 **表四主材**（国内主材表）和 **表四设备**（国内设备表），复用表三甲/丙已建立的「DB 单真源 + AntD 可编辑表格 + 公式保留下载」架构，新增：

- 两张新 sheet 在 `generate_budget.py` 同一脚本里一并生成（与表三甲/丙共享一个 xlsx）
- 独立 DB 表 + 独立 CRUD API
- 独立可编辑表格组件
- 公式保留（G/E*F、H/G\*0.13、I/G+H 三个税率公式 + 表四设备的 3 个附加费百分比公式）

### 1.3 非目标

- **不**支持批量导入多个装架图后的合并（每个 session 独立）
- **不**支持表五 / 工程投资分析表 / 集成工作量细表（后续单独 spec）
- **不**支持物料代码（表四设备的 K 列）由系统自动生成，只允许用户手动填
- **不**改 agent 主流程：仍由 `quota_generate_budget` 一个 tool 触发全 4 张 sheet 生成

---

## 2. 架构总览

```
                         agent session
                ┌────────────────────────────┐
                │ materials_raw              │
                │ equipment_confirmed        │
                │ equipment_budget_config    │ ← 新增 JSON 列
                └──────────┬─────────────────┘
                           │
                           ▼
            quota_generate_budget (同一 agent tool)
                           │
        ┌──────────────────┼──────────────────────┐
        ▼                  ▼                      ▼
  generate_budget.py   write_table_4_xxx    反向解析 xlsx → DB
   (表三甲+丙, 现有)   (新增, 4 sheet)     (新: material/equipment)
        │                  │                      │
        └──────────────────┴──────────────────────┘
                           │
                           ▼
                  预算表.xlsx (4 sheet)
                           │
                           ▼
                  BudgetEditorPage (前端)
                  ├ EditableBudgetTable      (表三甲)
                  ├ EditableBudgetTable      (表三丙)
                  ├ EditableMaterialTable    (新: 表四主材)
                  └ EditableEquipmentTable   (新: 表四设备)
                           │
                           ▼
                  bulk-upsert → DB
                           │
                           ▼
                  GET /download → 重写 xlsx 4 sheet
```

---

## 3. 数据模型

### 3.1 新表 `BudgetMaterialEntry`（主材）

| 列 | 类型 | 说明 |
|----|------|------|
| `id` | INTEGER PK | |
| `agent_session_id` | INTEGER FK → agent_sessions.id | 索引 |
| `material_name` | VARCHAR(512) NOT NULL | 器材名称（B 列） |
| `material_spec` | VARCHAR(512) NOT NULL DEFAULT '' | 规格程式（C 列） |
| `unit` | VARCHAR(32) NOT NULL DEFAULT '' | 单位（D 列） |
| `quantity` | FLOAT DEFAULT 0 | 数量（E 列） |
| `unit_price` | FLOAT DEFAULT 0 | 单价除税价（F 列，用户填） |
| `supply_type` | VARCHAR(16) DEFAULT '甲供材料' | 供货类型（K 列），枚举：甲供材料 / 乙供材料 / 自购 |
| `material_category` | VARCHAR(16) DEFAULT '其他' | 主材类型（L 列），枚举：光缆 / 电路 / 塑料 / 木材 / 水泥 / 其他 |
| `remark` | VARCHAR(512) DEFAULT '' | 备注（J 列） |
| `sort_order` | INTEGER DEFAULT 0 | 行序（拖拽排序 / 新增行时递增） |
| `created_at` | TIMESTAMP | |

### 3.2 新表 `BudgetEquipmentEntry`（设备）

| 列 | 类型 | 说明 |
|----|------|------|
| `id` | INTEGER PK | |
| `agent_session_id` | INTEGER FK → agent_sessions.id | 索引 |
| `equipment_name` | VARCHAR(512) NOT NULL | 器材名称（B 列） |
| `equipment_spec` | VARCHAR(512) NOT NULL DEFAULT '' | 规格程式（C 列） |
| `unit` | VARCHAR(32) NOT NULL DEFAULT '' | 单位（D 列） |
| `quantity` | FLOAT DEFAULT 0 | 数量（E 列） |
| `unit_price` | FLOAT DEFAULT 0 | 单价除税价（F 列，用户填） |
| `material_code` | VARCHAR(64) DEFAULT '' | 物料代码（K 列） |
| `needs_installation` | BOOLEAN DEFAULT TRUE | 是否需要安装（L 列） |
| `category_group` | VARCHAR(16) DEFAULT '' | 分组（一/二/三/...，用于排序展示） |
| `remark` | VARCHAR(512) DEFAULT '' | 备注（J 列） |
| `sort_order` | INTEGER DEFAULT 0 | 行序 |
| `created_at` | TIMESTAMP | |

### 3.3 新增 JSON 列 `AgentSession.equipment_budget_config`

| 列 | 类型 | 默认值 | 说明 |
|----|------|--------|------|
| `equipment_budget_config` | JSON (TEXT) | `{"logistics_rate": 0.0517, "warehouse_rate": 0.0364, "delivery_rate": 0.0263}` | 表四设备 3 个附加费百分比 |

---

## 4. API 端点

### 4.1 主材 CRUD（仿 `budget_entries.py`）

```
GET   /api/agent/budget-materials/by-session/{session_id}        列表
PATCH /api/agent/budget-materials/{entry_id}                     单条改
POST  /api/agent/budget-materials/by-session/{session_id}        新增
DELETE /api/agent/budget-materials/{entry_id}                    删除
POST  /api/agent/budget-materials/by-session/{session_id}/bulk-upsert  整张覆盖
```

### 4.2 设备 CRUD（同上镜像）

```
GET   /api/agent/budget-equipment/by-session/{session_id}
PATCH /api/agent/budget-equipment/{entry_id}
POST  /api/agent/budget-equipment/by-session/{session_id}
DELETE /api/agent/budget-equipment/{entry_id}
POST  /api/agent/budget-equipment/by-session/{session_id}/bulk-upsert
```

### 4.3 附加费百分比配置

```
GET  /api/agent/sessions/{session_id}/equipment-budget-config   读
POST /api/agent/sessions/{session_id}/equipment-budget-config   写
```

Body 示例：`{"logistics_rate": 0.0517, "warehouse_rate": 0.0364, "delivery_rate": 0.0263}`

---

## 5. xlsx Sheet 公式模板

### 5.1 表四主材（`表四主材` sheet）

| A | B | C | D | E | F | G | H | I | J | K | L |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 序号 | 器材名称 | 规格程式 | 单位 | 数量 | 单价(元) | 合计(元) | 增值税 | 含税价 | 备注 | 供货类型 | 主材类型 |
| =SUBTOTAL(103,$E$7:E7) | 多模光纤 | LC-LC,OM3,... | 条 | 4 | **{unit_price}** | **=E\*F** | **=G\*0.13** | **=G+H** | ... | 甲供材料 | 光缆 |

注：粗体部分为公式，xlsx 写入时直接写 `=E7*F7` 字符串，`openpyxl` 不解析。

### 5.2 表四设备（`表四设备` sheet）

明细行同表四主材结构（G/H/I 公式同上）。**尾部 3 行附加费**：

| 行 | B | C | G | H | I |
|---|---|---|---|---|---|
| 干线物流费 | 干线物流费 | 小计1×5.17% | `=G{小计1}*{logistics_rate}` | `=G*0.06` | `=G+H` |
| 省库仓储费 | 省库仓储费 | 小计1×3.64% | `=G{小计1}*{warehouse_rate}` | `=G*0.06` | `=G+H` |
| 末端配送费 | 末端配送费 | 小计1×2.63% | `=G{小计1}*{delivery_rate}` | `=G*0.06` | `=G+H` |
| 合计一 | （配套设备合计） | | `=SUM(小计1:G{末端配送费})` | `=SUM(H列)` | `=SUM(I列)` |

注：附加费税率用 6%（交通运输业税率，原模板即如此），与明细行的 13% 不同。

### 5.3 写入策略

- 数据行（D/F/J/K/L 等列）从 DB 写入字符串/数值
- G/H/I 列从字符串 `=E*F` 等写入，让 Excel 打开时自动重算
- 表头 / 表格编号 / 项目名称等元数据行（如 A1=`="国内器材"&概算预算&"表（表四）甲"`）写为字符串，**公式保留**（`openpyxl` 写字符串包含 `=` 开头即可被识别为公式）

---

## 6. 前端组件

### 6.1 `EditableMaterialTable`（新组件）

文件：`frontend/src/components/EditableMaterialTable.jsx`

列：

| 列 | 来源 | 可编辑 | 类型 |
|----|------|--------|------|
| 序号 | 派生 | 否 | 数字 |
| 器材名称 | `material_name` | ✅ | Input |
| 规格程式 | `material_spec` | ✅ | Input |
| 单位 | `unit` | ✅ | Input |
| 数量 | `quantity` | ✅ | InputNumber |
| 单价(元) | `unit_price` | ✅ | InputNumber |
| 合计(除税) | `quantity * unit_price` | 否（派生显示） | 数字 |
| 增值税(13%) | `合计 * 0.13` | 否 | 数字 |
| 含税价 | `合计 + 增值税` | 否 | 数字 |

底部「+ 新增行」按钮 → 本地 state 加空行；点击「保存修改」→ bulk-upsert 把所有行一次性 POST。

### 6.2 `EditableEquipmentTable`（新组件）

文件：`frontend/src/components/EditableEquipmentTable.jsx`

- 表格顶部 1 行配置区：3 个 `InputNumber` 控件（干线物流费 / 省库仓储费 / 末端配送费，默认从 `equipment_budget_config` 取），保存时 POST 到 `/equipment-budget-config`
- 主表格列同 `EditableMaterialTable`，但 K/L 列改为物料代码 + 是否需要安装（Checkbox）
- 底部「+ 新增行」+「保存修改」

### 6.3 `BudgetEditorPage` 集成

文件：`frontend/src/pages/BudgetEditorPage.jsx`

页面结构改为纵向堆叠 4 段：

```jsx
<EditableBudgetTable sessionId={id} budgetType="construction" />   {/* 表三甲 */}
<EditableBudgetTable sessionId={id} budgetType="instrument" />     {/* 表三丙 */}
<EditableMaterialTable sessionId={id} />                            {/* 表四主材 新增 */}
<EditableEquipmentTable sessionId={id} />                           {/* 表四设备 新增 */}
```

顶部「下载预算表」按钮保持不变，仍调 `/download`。

---

## 7. 数据流（端到端）

### 7.1 首次生成（agent tool）

1. 用户在对话里要求「生成预算」
2. LLM 调用 `quota_generate_budget()` → `_generate_budget()`
3. 子进程跑 `generate_budget.py`，产 4 sheet xlsx
4. `_xlsx_to_budget_entries()` 反向解析表三甲+丙 → `BudgetEntry`（现有）
5. **新增** `_xlsx_to_material_entries()` → `BudgetMaterialEntry`，所有 `unit_price=0`，从 session.materials_raw 的 type 推断 material_category（type 含「光/缆」→ 光缆；含「线/电/缆」→ 电路；含「塑/管」→ 塑料；含「木」→ 木材；含「水泥」→ 水泥；其他 → 其他）
6. **新增** `_xlsx_to_equipment_entries()` → `BudgetEquipmentEntry`，所有 `unit_price=0`，从 session.equipment_confirmed 取 equipment_name/spec/quantity/unit
7. session.status = 'done'

### 7.2 用户编辑

1. 用户点击对话界面「预算编辑」入口 → `/agent/{id}/budget`
2. 前端 4 个表格并发拉数据（`/budget-entries/by-session/{id}?budget_type=...` × 2 + `/budget-materials/by-session/{id}` + `/budget-equipment/by-session/{id}`）
3. 用户在表四主材填单价 → 实时计算合计/增值税/含税价显示
4. 用户在表四设备改附加费百分比 → 触发保存到 `equipment_budget_config`
5. 用户点「保存修改」→ 4 个 bulk-upsert 并发

### 7.3 下载

1. 用户点「下载预算表」→ `GET /api/agent/sessions/{id}/download`
2. 后端 `_build_xlsx(session, db)`：
   - 从 DB 读所有 `BudgetEntry` + `BudgetMaterialEntry` + `BudgetEquipmentEntry`
   - 复用现有 `generate_budget.py` 的 `BudgetGenerator` 类的 sheet 写入函数（需要把表四的两个新函数挂到同一 `wb`）
   - F 列写 DB 的 `unit_price`，G/H/I 列写公式字符串
3. 返回 `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`

---

## 8. 错误处理

| 场景 | 处理 |
|------|------|
| 第一次打开预算页时 `BudgetMaterialEntry` 表为空 | 显示空表格，标题旁附「请上传装架图后让 agent 生成预算」提示 |
| 用户在表四设备清空 3 个附加费百分比 | 视为 0；保存时 config 全为 0 也允许 |
| `materials_raw` 为空（agent 还没跑 `quota_parse_diagram`） | `quota_generate_budget` tool 应先返回错误「请先解析装架图」（现状已有） |
| 用户新增行后点保存 → 后端某条 insert 失败 | 整个 bulk-upsert 回滚，前端 message.error 显示 |
| xlsx 写入时 G 列写公式失败 | 降级为写入数值（`quantity * unit_price` 计算结果），Excel 打开时公式丢失但仍可显示 |
| 用户修改 `equipment_budget_config` 时网络失败 | 前端 retry 一次，失败后 message.error，config 不持久化 |

---

## 9. 验证 / 验收标准

- [ ] **AG-1**：跑通 `quota_generate_budget` 后，`SELECT * FROM budget_material_entries WHERE agent_session_id=?` 非空
- [ ] **AG-2**：同样 `SELECT * FROM budget_equipment_entries WHERE agent_session_id=?` 非空
- [ ] **AG-3**：下载的 xlsx 包含 4 个 sheet（表三甲、表三丙、表四主材、表四设备）
- [ ] **UI-1**：`BudgetEditorPage` 显示 4 段表格
- [ ] **UI-2**：表四主材填单价 → 合计/增值税/含税价 实时联动
- [ ] **UI-3**：表四设备改附加费百分比 → 总计联动
- [ ] **UI-4**：「+ 新增行」按钮可用；新行保存后刷新页面仍在
- [ ] **UI-5**：「保存修改」后服务端 DB 单价正确
- [ ] **DL-1**：下载 xlsx 用 Excel 打开，G/H/I 列仍是公式（不是数值），F 列显示用户填的单价
- [ ] **DL-2**：xlsx 在 Excel/WPS 中打开，合计/含税价自动算对
- [ ] **CFG-1**：`equipment_budget_config` 修改后下载的 xlsx 中附加费公式百分比正确反映

---

## 10. 关键文件清单

### 后端

| 文件 | 改动类型 | 说明 |
|------|---------|------|
| `backend/app/models/__init__.py` | 改 | 新增 `BudgetMaterialEntry` / `BudgetEquipmentEntry`；`AgentSession` 加 `equipment_budget_config` |
| `backend/app/database.py` | 改 | 迁移新表 + 新列 |
| `backend/app/api/budget_materials.py` | 新建 | 主材 CRUD |
| `backend/app/api/budget_equipment.py` | 新建 | 设备 CRUD |
| `backend/app/api/equipment_config.py` | 新建 | 附加费百分比读写 |
| `backend/app/main.py` | 改 | 注册 3 个新 router |
| `backend/app/scripts/generate_budget.py` | 改 | 新增 `write_table_4_material()` + `write_table_4_equipment()`；在 `main()` 调用 |
| `backend/app/agent/hermes/tools/quota/quota_budget.py` | 改 | 在 `_generate_budget` 末尾调用 2 个新 `_xlsx_to_*_entries` |
| `backend/app/api/agent.py` | 改 | `/download` 端点重写 xlsx 时同步写 4 sheet |

### 前端

| 文件 | 改动类型 | 说明 |
|------|---------|------|
| `frontend/src/components/EditableMaterialTable.jsx` | 新建 | 主材编辑表 |
| `frontend/src/components/EditableEquipmentTable.jsx` | 新建 | 设备编辑表 + 附加费配置 |
| `frontend/src/pages/BudgetEditorPage.jsx` | 改 | 集成 4 段表格 |
| `frontend/src/api.js` | 改 | 增 3 组 API 调用（materials / equipment / config） |

---

## 11. 后续扩展（不在本次 scope）

- 表五（工程建设其他费）— 需新增 `BudgetOtherFeeEntry` 模型
- 表一 / 表二（总预算 / 工程费）— 需新增 `BudgetSummaryEntry`
- 集成工作量细表 — 已在 `materials_raw` 中有部分数据，可复用
- 多 session 跨表汇总（项目维度）

---

## 12. 风险与权衡

| 风险 | 缓解措施 |
|------|---------|
| `openpyxl` 写公式时若被 LibreOffice 重新计算可能值固化 | 写公式字符串而非预计算值；测试用 Excel + WPS 两种软件打开验证 |
| 4 sheet 共享一个 wb 后，xlsx 文件大小可能超过 1MB | 可接受；如性能不佳再考虑拆分 |
| `equipment_budget_config` 默认 5.17% / 3.64% / 2.63% 与新政策可能不符 | 前端允许任意修改，初始默认值可在 `agent_session` 创建时读取 `Parameter 表` |
| 用户手动加行时 sort_order 冲突 | 使用时间戳 + 随机后缀保证唯一性 |