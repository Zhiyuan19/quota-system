# 集成工作量细表（可编辑）— 设计

## 背景与动机

预算模板「集成工作量细表」的工日数据原本依赖外部工作簿([2]Data)的「集成定额」命名区域，当前断链。
新建 integration_work_quota 表(118条集成工日定额)后，需在预算表编辑器(BudgetEditorPage, 现有4表:
表三甲/表三丙/表四主材/表四设备)新增**第5个可编辑表——集成工作量细表**，让用户在线编辑确认，
下载预算表时将该表重建进 xlsx。

## 目标 / 非目标

### 目标
1. 新增可编辑表组件(EditableIntegrationWorkloadTable), 加入 BudgetEditorPage。
2. 数据持久化到新表 integration_workload_entries(DB 单真源, 参考 budget_equipment_entries 模式)。
3. 增删行; 合计计列行随之变化。
4. 集成内容下拉: 选项来自 integration_work_quota.work_item, 按 category(硬件设备类/通用软件类/系统及数据管理类/收尾类)分组。
5. 属性下拉: 新增/利旧搬迁/扩容/现网调测; 库表无该属性系数时选项禁用(灰)。
6. 选定集成内容+属性后, 自动查库表得单位定额值=base_days×系数, 填入。
7. 从 equipment_confirmed 预填行(设备型号/数量/单位), 但可编辑。
8. 下载预算表时, 从 integration_workload_entries 重建集成工作量细表 sheet(含插行扩展)。

### 非目标
- 不动准备/验收阶段(只做施工阶段)。
- 不改其他4表的现有逻辑。

## 数据表 integration_workload_entries

参考 budget_equipment_entries 模式(SQLAlchemy model, __tablename__="integration_workload_entries"):

| 列 | 类型 | 说明 |
|---|---|---|
| id | Integer PK | |
| agent_session_id | Integer FK | 会话 |
| sort_order | Integer | 行序 |
| device_name | String | C 设备型号 |
| work_item | String | D 集成内容(库表 work_item) |
| attr | String | E 属性(新增/利旧搬迁/扩容/现网调测) |
| unit | String | F 单位 |
| quantity | Float | G 数量 |
| unit_days | Float | H 单位定额值(工日)=base×系数 |
| total_days | Float | I 合计定额值=G×H |
| created_at | DateTime | |

## 后端 API(参考 budget_materials.py 的 bulk-upsert 模式)

1. GET /agent/integration-workload/by-session/{id}
   - 读 integration_workload_entries; 若空则从 session.equipment_confirmed 预填返回(不落库, 供前端展示)
2. POST /agent/integration-workload/by-session/{id}/bulk-upsert
   - 全删重写该 session 行(与 budget_materials 一致)
3. GET /agent/integration-workload/options
   - 返回 { categories: [{category, work_items:[...]}], attrs: [新增/利旧搬迁/扩容/现网调测] }
   - 从 integration_work_quota 聚合 category+work_item; attrs 按行可选性由前端判断(系数列非空)
4. GET /agent/integration-workload/resolve?work_item=...&attr=...
   - 查库表返回 {base_days, coef, unit_days} 或 {ok:false}
   - work_item 定位行; attr 对应系数列(attr_new/reloc/expand/online); 系数空→{ok:false}

## 前端组件 EditableIntegrationWorkloadTable.jsx

参考 EditableMaterialTable 结构 + 新能力:

- 加载: GET by-session → 若 DB 空则预填(equipment_confirmed 每台 include_in_budget 设备一行:
  C=name, G=quantity, F=unit; D/E 空或智能匹配)
- 列: 序号 | 设备型号(可编辑Input) | 集成内容(Select, options分组) | 属性(Select) |
  单位(Input) | 数量(InputNumber) | 单位定额值(只读, 自动) | 合计(只读, G×H) | 操作(删除)
- 增行按钮(新增空行), 删行按钮(每行)
- 集成内容 Select: 按 category 分组(OptGroup), 选项=work_item
- 属性 Select: 四档; 选中集成内容后, 若该 work_item 无对应属性系数则禁用该选项
- 联动: 选 work_item → 调 resolve 接口(带 attr) → 填 unit_days; 改 attr → 重查
- 保存: bulk-upsert 全量写 DB
- 合计计列: 底部合计行 = sum(total_days)

## 下载重建(集成工作量细表 sheet)

download 端点: 读 integration_workload_entries(按 sort_order) → 用 fill_integration_workload(或类似)
填入细表施工阶段(行11起, 超出插行, 更新实施阶段小计SUM)。复用已建 integration_workload.py 的
fill 逻辑(但数据源改为 DB 行而非 equipment_confirmed 映射)。

## 验证
- 前端: 第5表出现, 可增删行, 下拉分组, 选后自动出定额, 保存后再加载一致, 无系数属性禁用
- 下载: 细表施工阶段含确认数据, 行数一致, 小计SUM正确, 插行正常
- DB: integration_workload_entries 增删改后 bulk-upsert 幂等

## 风险
- equipment_confirmed 预填的智能匹配(equipment_type+grade→work_item)依赖映射; 匹配不到则留空让用户选
- 自动查值依赖 resolve 接口; 网络/库表缺失时给出提示不阻塞
- 插行与小计SUM: 复用已验证模式
