# 集成工作量细表施工阶段填充 — 设计

## 背景与动机

预算模板「集成工作量细表」的工日数据原本依赖外部工作簿([2]Data, 2018项目文件)中的「集成定额」命名区域,
当前断链(refreshError=1)。现改为:从新建的 integration_work_quota 表(118条集成工日定额,存于
quota/data/quota.db)查询,把项目设备数据填充到细表的「施工阶段」(行11-63),替代断链的外部引用。

本设计只做「施工阶段」。准备/验收阶段不处理。

## 数据流

```
项目设备 equipment_confirmed(include_in_budget=True)
  -> 按 (equipment_type->item_name + grade等级映射 + purchase_status->属性) 查库表 integration_work_quota
  -> 单位定额值 = base_days × 属性系数
  -> 填入细表施工阶段(行11起, 超出在63后插行扩展)
```

## 映射规则

### 1. equipment_type -> item_name
| equipment_type | item_name | 说明 |
|---|---|---|
| server | PC Server | |
| switch | 网络交换机 | |
| router | 路由器 | |
| switch_card | 网络交换机 | 板卡, 走扩容 |
| optical_module | - | 跳过(不计入) |
| 其它未知 | - | 跳过并告警 |

### 2. grade 等级映射(high/mid/low -> 库表各设备档)
按"等级语义"映射, 不要求文本一致(高档=高端 都算"高"):
| item_name | high | mid | low |
|---|---|---|---|
| PC Server | 高端 | 中端 | 低端 |
| 网络交换机 | 高档 | 中档 | 低档 |
| 路由器 | 高档 | 中档A(默认) | 低档 |
| switch_card | 高端(默认) | (board 默认高端) | - |

### 3. purchase_status -> 属性
| purchase_status | 设备 | 属性 | 系数列 |
|---|---|---|---|
| new | server/switch/router | 新增 | attr_new(1.0) |
| existing | server/switch/router | 利旧搬迁 | attr_reloc |
| relocation | server/switch/router | 利旧搬迁 | attr_reloc |
| switch_card 任意 | - | 扩容 | attr_expand |

### 4. include_in_budget
True 才填入; False 跳过。

## 填入细表每行(施工阶段)
| 细表列 | 值 |
|---|---|
| C 设备型号 | equipment_confirmed.name |
| D 集成内容 | 库表 work_item |
| E 属性 | 属性名(新增/利旧搬迁/扩容) |
| F 单位 | equipment_confirmed.unit |
| G 数量 | equipment_confirmed.quantity |
| H 单位定额值 | base_days × 属性系数 (保留两位) |
| I 合计定额值 | = G × H |

## 插行扩展(参考表四生成逻辑 write_table_4_equipment_v2)
- 施工阶段数据行范围 11~63;行64 是"实施阶段小计" =SUM(I11:I63)。
- 设备超过 53 台(行11~63)时,在行63之后、行64之前 insert_rows 插入行。
- 每插一行,把行64小计 SUM 终点从 I63 扩展为 I(最后一个数据行)。
- 统一数据行 H/I 数字格式为 0.00(避免会计格式)。

## 关键细节
- 单位定额值 H = base_days × 系数,保留两位小数(round 2)。
- 查不到库表匹配(item_name/grade 不存在)时:跳过并在日志/前端提示该设备未匹配。
- 属性系数缺失(如网络交换机选利旧搬迁但 attr_reloc 为 None)时:按不支持处理(error/告警)。

## 实现组件
1. 扩展 budget download 生成逻辑:在集成工作量细表 sheet 填充施工阶段。
   - 新增函数 fill_integration_workload(ws, equipment_confirmed, quota_rows),
     或在 api/agent.py download 端点中调用。
2. 查询库表: integration_work_quota 按 (item_name, grade) 查 base_days + 四系数。
3. 插行扩展 + 小计 SUM 范围更新。

## 验证
- 用现有 session(28 台 include_in_budget)跑填充,抽查:
  - PC Server high -> item_name=PC Server, grade=高端, attr_new=1 -> H=8*1=8, work_item=高端服务器
  - 交换机(existing) -> 利旧搬迁 attr_reloc=1 -> H=base*1
  - switch_card -> 扩容 attr_expand -> H=base*系数
  - optical_module -> 跳过
  - 数量>53 插行, 小计 SUM 覆盖到新插行
- 细表施工阶段行数 = include_in_budget 设备数(排除光学模块);

## 风险与回滚
- equipment_type/grade 映射依赖实际设备数据; 未覆盖类型跳过并告警。
- 插行需保持小计公式正确; 参考表四已验证的 insert_rows + SUM 扩展模式。
- 回滚: 该填充逻辑是 download 生成的一部分, 单提交可回退。
