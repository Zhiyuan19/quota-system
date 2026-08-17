# 集成工作量细表（可编辑）实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development.

**Goal:** 在预算表编辑器新增第5个可编辑表（集成工作量细表），支持增删行、下拉选集成内容(按大类分组)+属性、自动查库表填定额、从 equipment_confirmed 预填、确认后下载带进 xlsx。

**Architecture:** 后端新模型 IntegrationWorkloadEntry + 4个API(list/bulk-upsert/options/resolve)；前端新组件 EditableIntegrationWorkloadTable + 接入BudgetEditorPage；download 读DB重建细表sheet。

**Tech Stack:** FastAPI + SQLAlchemy async + aiosqlite(后端); React 19 + AntD 6 + Vite(前端, 用 .local/node/bin/npm 跑)。

**Spec:** docs/superpowers/specs/2026-08-15-integration-workload-editor-design.md

**分支:** feat/integration-workload-editor (基于当前 feat/integration-quota 或 main)。

---

## File Structure
| 文件 | 责任 |
|---|---|
| app/models/__init__.py | 追加 IntegrationWorkloadEntry 模型 |
| app/api/integration_workload.py | **新建** 4个API端点 |
| app/main.py | 注册 integration_workload router |
| app/scripts/integration_workload.py | **新建** fill_integration_workload_sheet(同步, download用) |
| app/api/agent.py | download 端点调用 fill |
| frontend/src/components/EditableIntegrationWorkloadTable.jsx | **新建** 可编辑表组件 |
| frontend/src/lib/api/integrationWorkload.js | **新建** 前端API封装 |
| frontend/src/pages/BudgetEditorPage.jsx | 加第5个表 |

---

## Task 1: 后端模型 + API

**Files:** app/models/__init__.py(追加), app/api/integration_workload.py(新建), app/main.py(注册)

### Step 1: 追加 IntegrationWorkloadEntry 模型
在 app/models/__init__.py 末尾(IntegrationWorkQuota 后)追加:
- __tablename__ = "integration_workload_entries"
- id, agent_session_id(FK agent_sessions.id), sort_order, device_name(String), work_item(String), attr(String), unit(String), quantity(Float), unit_days(Float), total_days(Float), created_at

### Step 2: 新建 app/api/integration_workload.py
4个端点(参考 budget_materials.py 风格):
1. GET /by-session/{id}: 读 integration_workload_entries; 空则从 session.equipment_confirmed 预填返回(不落库)
2. POST /by-session/{id}/bulk-upsert: 全删重写(参考 budget_materials bulk_upsert)
3. GET /options: 从 integration_work_quota 聚合 {categories:[{category, work_items:[...]}], attrs:[...]}
4. GET /resolve: 参数 work_item+attr, 查库表返回 {ok, base_days, coef, unit_days} 或 {ok:false}

### Step 3: app/main.py 注册 router
import + app.include_router(integration_workload.router, prefix="/agent/integration-workload", tags=["integration-workload"])

### Step 4: 验证
- .venv/bin/python -c "from app.models import IntegrationWorkloadEntry; print(IntegrationWorkloadEntry.__tablename__)"
- 启动后端确认无 import 错

### Step 5: commit "feat(integration-workload): IntegrationWorkloadEntry模型 + 4个API端点"

---

## Task 2: 前端可编辑组件

**Files:** frontend/src/components/EditableIntegrationWorkloadTable.jsx(新建), frontend/src/lib/api/integrationWorkload.js(新建), frontend/src/pages/BudgetEditorPage.jsx(加第5表)

### Step 1: 新建 integrationWorkload.js API封装
- getWorkload(sessionId), saveWorkload(sessionId, entries), getOptions(), resolveDays(workItem, attr)

### Step 2: 新建 EditableIntegrationWorkloadTable.jsx
参考 EditableMaterialTable 结构 + 新能力:
- 加载: getWorkload → 若空则预填(equipment_confirmed 每台 include_in_budget 一行: device_name=name, quantity, unit; work_item/attr 空或智能匹配)
- 列: 序号 | 设备型号(Input) | 集成内容(Select OptGroup按category) | 属性(Select) | 单位(Input) | 数量(InputNumber) | 单位定额值(只读) | 合计(只读=G×H) | 删除按钮
- 增行按钮
- 联动: 选work_item+attr → resolveDays → 填unit_days; 改attr重查; 无系数属性禁用
- 保存: saveWorkload bulk-upsert
- 合计行: sum(total_days)

### Step 3: BudgetEditorPage 加第5表
import + 在 EditableEquipmentTable 后加 <EditableIntegrationWorkloadTable sessionId={...} />

### Step 4: 验证(Vite HMR)
- 浏览器打开预算编辑器, 第5表出现, 预填设备行, 下拉分组, 选后自动出定额, 增删行, 保存

### Step 5: commit "feat(integration-workload): 前端可编辑集成工作量细表组件 + 接入编辑器"

---

## Task 3: 下载重建细表 sheet

**Files:** app/scripts/integration_workload.py(新建/完善), app/api/agent.py(download调用)

### Step 1: 新建/完善 fill_integration_workload_sheet(ws, workload_rows)
同步纯函数: 把 integration_workload_entries 的行(按sort_order)填入细表施工阶段(行11起):
- C=device_name, D=work_item, E=attr, F=unit, G=quantity, H=unit_days, I=G×H公式
- 超出53行插行(63后), 更新实施阶段小计SUM
- H/I 数字格式0.00

### Step 2: download 端点调用
在 download_budget 保存前:
- 读 integration_workload_entries(按sort_order)
- 若有数据: ws=wb["集成工作量细表"]; fill_integration_workload_sheet(ws, rows)

### Step 3: 验证
- 用确认后的session下载, 细表施工阶段含数据, 行数一致, 小计SUM正确, 插行正常
- 之前修的sheet顺序仍正确

### Step 4: commit "feat(integration-workload): download重建集成工作量细表sheet"

---

## 注意
- 后端测试用 .venv/bin/python; 前端用 PATH=/home/clawhelper/.local/node/bin:$PATH npm run dev (Vite 5173)
- 参考 budget_materials.py / EditableMaterialTable.jsx 的既有模式, 保持风格一致
- 不动其它4表逻辑; 不动准备/验收阶段
- 预填智能匹配: equipment_type+grade → work_item(用映射规则); 匹配不到留空
