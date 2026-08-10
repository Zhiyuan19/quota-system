# 表四设备对齐预算模板 — 设计文档

**日期**：2026-07-22
**作者**：Athena + Claude
**状态**：已批准，待 plan → 实现

---

## 1. 背景与目标

### 1.1 现状

quota 系统当前生成 4 sheet 的预算表 xlsx（表三甲 / 表三丙 / 表四主材 / 表四设备）。其中表四设备是扁平明细结构：
- 明细行 G=E×F, H=G×0.13, I=G+H
- 单一 小计1 + 干线物流/省库仓储/末端配送 3 个附加费 + 合计一

预算模板 `/home/clawhelper/telechat-latest/预算模板.xlsx` 的表四设备是**五级分组结构**（一配套器材 / 二主合同设备 / 三利旧搬迁设备 / 四通用软件 / 五应用软件），每个大类下有子组、小计、附加费、合计，末尾还有总计/设计收费计费额/监理收费计费额三行，且引用参数表/表五数据。

### 1.2 目标

让 quota 生成的表四设备 sheet **完全对齐预算模板**：
- 生成 6 sheet：表三甲 / 表三丙 / 表四主材 / 表四设备 / **参数表** / **表五**
- 表四设备采用模板的五级分组结构（复用模板现有行，超出时插行）
- 附加费百分比做成可编辑（两处：一配套器材下、二主合同设备下）
- 前端设备大类可改
- 参数表/表五从模板复制（保留格式公式，清空具体项目值）

### 1.3 非目标

- 不生成模板的其他 8 个 sheet（下拉表单/信息填写表/表一/表二/表二下浮后/表三乙/工程投资分析表/集成工作量细表）
- 不改表三甲/表三丙/表四主材的生成逻辑（保持现状）
- 不实现四通用软件/五应用软件的真实数据（预留空结构）
- 不引入模板的动态公式引擎（{占位符} 语法）

---

## 2. 架构

```
预算模板.xlsx (只读基底, quota/backend/app/templates/预算模板.xlsx)
    │
    ├── 复制 → 参数表 sheet（清空项目具体值，保留公式）
    ├── 复制 → 表五 sheet（清空项目具体值，保留公式）
    ├── 复制 → 表四设备 sheet（保留全部格式/合并/公式/结构）
    │         └── 填入 quota 设备（自动归大类 → 顺序填 → 超出插行）
    │         └── 附加费百分比用 session.equipment_budget_config 值
    └── quota 现有逻辑 → 表三甲/表三丙/表四主材（不变，覆盖模板同名 sheet）
```

**实现要点**：
- 用 `openpyxl.load_workbook(TEMPLATE_PATH)` 加载模板作为基底 wb
- 表四设备 = 模板自带 sheet，只改写**数据行**的 B/C/D/E/F 列值；G/H/I 保留模板公式
- 子组标题行、小计行、附加费行、合计行、总计三行**全部原样保留**（复用模板行）
- 模板中 {占位符} 单元格（row 7-8 的 `{表四设备.器材名称}` 等）保持原样不动（这是模板工具的标记，非真实数据）

---

## 3. 大类映射规则（自动归类）

**优先级**：先看配套类型 → 再看采购状态

| 优先级 | 大类 | 判定规则 |
|--------|------|---------|
| 1 | **一、配套器材** | `equipment_type ∈ {cabinet, pdu, cable_mgmt, optical_protector}`（无论 status） |
| 2 | **三、利旧/搬迁设备** | 非配套 且 `purchase_status ∈ {existing, relocation}` |
| 3 | **二、主合同设备** | 非配套 且 `purchase_status == "new"` |
| 4 | **四、通用软件** | 预留空（无数据源） |
| 5 | **五、应用软件** | 预留空（无数据源） |

**填充**：同大类内按模板预留区的子组顺序填入（1.1 → 1.2 → ... → 2.6 → 3.1 → ...），一台设备一个子组行；超出该子组预留行数时**插入新行**（保留该行模板格式/公式）。

---

## 4. 数据模型改动

### 4.1 `BudgetEquipmentEntry` 增加字段

| 列 | 类型 | 说明 |
|----|------|------|
| `equipment_category` | VARCHAR(16) DEFAULT '' | 大类 "一"/"二"/"三"/"四"/"五"（替代现有 `category_group` 的 room 字符串用法） |

（保留现有 `category_group` 列，向前兼容旧数据；新逻辑用 `equipment_category`）

### 4.2 `AgentSession.equipment_budget_config` 扩展

```json
{
  "logistics_rate": 0.0517,     // 干线物流费（一配套器材）
  "warehouse_rate": 0.0364,     // 省库仓储费（一配套器材）
  "delivery_rate": 0.0263,      // 末端配送费（一配套器材）
  "e2e_delivery_rate": 0.0134,  // 端到端配送费（二主合同设备）
  "wh2_rate": 0.0364,           // 省库仓储费（二主合同设备）
  "delivery2_rate": 0.0046      // 末端配送费（二主合同设备）
}
```

---

## 5. 模板文件放置

| 路径 | 说明 |
|------|------|
| `quota/backend/app/templates/预算模板.xlsx` | 从项目根 `/home/clawhelper/telechat-latest/预算模板.xlsx` 复制，随部署 |

- 模板文件作为只读资源，运行时不修改
- 每次生成从模板加载 → 复制参数表/表五 → 填表四设备 → 覆盖表三甲/丙/四主材 → 输出到内存 BytesIO

---

## 6. 前端改动

### 6.1 `EditableEquipmentTable.jsx`

- 新增**"大类"列**（Select: 一/二/三/四/五），初始值来自后端 `equipment_category`，用户可改
- 附加费配置区扩展为 **6 个输入框**（原 3 个 + 新增：端到端配送费 / 省库仓储费(二) / 末端配送费(二)）
- 保存时 `equipment_category` 一并提交（table4.js 的 `saveEquipment` payload 增加该字段）

### 6.2 `frontend/src/lib/api/table4.js`

- `getEquipmentBudgetConfig` / `setEquipmentBudgetConfig` 的 schema 扩展为 6 字段

---

## 7. 数据流（端到端）

### 7.1 生成（agent tool）

1. `quota_generate_budget` → `_generate_budget()` 子进程跑 `generate_budget.py`
2. 生成 xlsx（6 sheet）→ `_xlsx_to_budget_entries` + `_seed_material_entries` + `_seed_equipment_entries`
3. `_seed_equipment_entries` 写入 `equipment_category`（自动归类结果）

### 7.2 用户编辑

1. `BudgetEditorPage` 表四设备段显示大类下拉
2. 用户改大类 → 保存 → `equipment_category` 更新
3. 用户改附加费百分比 → 保存到 `equipment_budget_config`

### 7.3 下载

1. 用户点「下载预算表」→ `GET /api/agent/sessions/{id}/download`
2. 后端 `_download_budget`：
   - `load_workbook(TEMPLATE_PATH)`
   - 清空参数表/表五具体项目值
   - 表四设备：按 `equipment_category` 分类 → 顺序填入模板预留行 → 超出插行 → 写 B/C/D/E/F 值，G/H/I 保留公式 → 附加费百分比用 config
   - 表三甲/丙/四主材：quota 现有逻辑 `create_sheet` 覆盖
   - 返回 BytesIO

---

## 8. 错误处理

| 场景 | 处理 |
|------|------|
| 模板文件不存在 | HTTPException 500 "模板文件缺失，请检查部署" |
| quota 设备数 > 模板预留行 | 自动插行（复制上一行格式/公式，公式引用随行号调整） |
| 附加费 config 缺字段 | 用 DEFAULT 值（0.0517/0.0364/0.0263/0.0134/0.0364/0.0046） |
| 设备无 equipment_category | 默认归"二、主合同设备" |
| 旧数据 category_group 有 room 字符串 | 忽略（只用新的 equipment_category） |

---

## 9. 验证 / 验收标准

- [ ] **AG-1**：下载 xlsx 包含 6 个 sheet（表三甲/丙/四主材/四设备/参数表/表五）
- [ ] **AG-2**：表四设备 sheet 结构与预算模板一致（五级分组、小计、附加费、总计三行）
- [ ] **AG-3**：表四设备 G/H/I 列保留模板公式（`=F*E`, `=G*0.13`, `=G+H`）
- [ ] **AG-4**：参数表/表五保留模板公式，具体项目值已清空
- [ ] **AG-5**：设备按大类映射规则正确归类（配套→一，existing/relocation→三，new→二）
- [ ] **AG-6**：设备数 > 模板预留行时正确插行且公式正确
- [ ] **UI-1**：表四设备前端显示"大类"下拉
- [ ] **UI-2**：附加费配置区 6 个输入框，修改后保存生效
- [ ] **DL-1**：前端改大类后下载生效
- [ ] **DL-2**：附加费百分比修改后下载 xlsx 中公式反映新值

---

## 10. 关键文件清单

| 文件 | 改动类型 | 说明 |
|------|---------|------|
| `quota/backend/app/templates/预算模板.xlsx` | 新增 | 模板基底 |
| `quota/backend/app/models/__init__.py` | 改 | `BudgetEquipmentEntry.equipment_category` |
| `quota/backend/app/database.py` | 改 | 迁移新列 |
| `quota/backend/app/agent/models.py` | 改 | config 默认 6 字段（可选，用 DEFAULT dict 替代） |
| `quota/backend/app/api/budget_equipment.py` | 改 | schema 加 `equipment_category` |
| `quota/backend/app/api/equipment_config.py` | 改 | schema 6 字段 |
| `quota/backend/app/api/agent.py` | 改 | `_download_budget` 重写表四设备 + 复制参数表/表五 |
| `quota/backend/app/scripts/generate_budget.py` | 改 | 新增 `write_table_4_equipment_v2()`（五级结构+插行+复模板） |
| `quota/backend/app/agent/hermes/tools/quota/quota_budget.py` | 改 | seed 时写 `equipment_category` |
| `quota/frontend/src/components/EditableEquipmentTable.jsx` | 改 | 大类列 + 6 附加费配置 |
| `quota/frontend/src/lib/api/table4.js` | 改 | config schema 6 字段 |

---

## 11. 后续扩展（不在本次 scope）

- 表三乙、表一、表二、工程投资分析表、集成工作量细表（其他 sheet 对齐）
- 四通用软件/五应用软件的真实数据源
- 模板 {占位符} 动态引擎支持

---

## 12. 风险与权衡

| 风险 | 缓解 |
|------|------|
| 模板行结构变化导致写入错位 | 以固定行号映射表（row 12→1.1, row 16-18→1.2...）配置化 |
| 插行破坏公式引用 | 插行后用 openpyxl 重新计算后续公式行号 |
| 模板文件版权/敏感性 | 作为资源文件放项目内，不外部传播 |
| 参数表/表五清空不彻底 | 定义明确的清空字段清单（C2-D15 等） |
