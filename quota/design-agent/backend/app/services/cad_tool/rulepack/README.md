# 规则资产包（rulepack）· 使用说明

> 版本：`rulepack 1.0` · 2026-12-23 · 对应 C 方案「规则资产 + 语义适配」
> 包内只含**数据**（YAML 库 / golden 真值 / 模板文件 / 清单），**不含可执行逻辑**。

---

## 一、包里有什么（20 个文件，约 730 KB）

| 目录 / 文件 | 作用 | 说明 |
| --- | --- | --- |
| `template_mapping.yaml` | 规则总表（列映射 / 业务规则 / 枚举 / 配置项） | 唯一权威规则源 |
| `device_form_library.yaml` | 设备形态库（端口**怎么排**） | 4 形态 |
| `device_spec_library.yaml` | 型号规格库（端口**排多少**） | 86 型号 |
| `optical_module_library.yaml` | 光模块参数字典 | 153 条 / 8 速率系列 |
| `cable_media_library.yaml` | 线缆介质库 | 连接器 / 介质 / 长度档 |
| `high_availability_library.yaml` | 高可用技术档案（HA-1…HA-4） | **pending_business_signoff** |
| `network_topology_rules.yaml` | 天翼全栈云 4.0 规范提取（91 条） | **pending_business_signoff，未接入流水线** |
| `golden_standard_spec.yaml` | 金标准口径文档 | 比对层契约 |
| `golden/manifest.yaml` + `golden/rules/*.yaml` | 七份基线真值 + 版本绑定 + 哈希 | 工程放行（`business_signoff_pending=true`） |
| `templates/完整设计表.xlsx` | **唯一权威版式源**（11 Sheet）+ 金标准材料表 |
| `templates/组网.txt` | 离线组网描述基线（8 条） |
| `templates/光模块技术参数.xlsx` | 光模块字典源表 |
| `templates/网络设备默认模板表格.xlsx` | 端口表样式骨架 |
| `rulepack.yaml` | 清单：逐文件 sha256、版本绑定、签字状态、加载方式 | 校验锚点 |

---

## 二、在宿主环境加载

前置：Python 3.10+，`pip install openpyxl PyYAML`（CLI 路径不需要 FastAPI；要 Web 页面再装 `fastapi uvicorn pydantic`）。

```bash
# 1) 拷贝 cad/、run_demo.py、rulepack/（以及可选的 web/、tests/）到宿主
# 2) 指定规则包（模板也自动指向 rulepack/templates/）
export CAD_RULEPACK_DIR=/path/to/rulepack      # Windows: set CAD_RULEPACK_DIR=...
python run_demo.py                             # 用包内模板 + 组网.txt 出表
```

- 设了 `CAD_RULEPACK_DIR` 但目录缺 `rulepack.yaml` → **启动即报错**，不会静默退回散落文件；
- `CAD_TEMPLATE_DIR` 显式设置时优先于包内 `templates/`（想用自己项目的模板时用）；
- 不设 `CAD_RULEPACK_DIR` → 行为与仓库原布局完全一致（零变化）；
- 包内清单完整性：`python -m cad.rulepack verify --no-source`（宿主无仓库源文件时加 `--no-source`）；
  仓库内重建：`python -m cad.rulepack build`（顺带比对包与源是否漂移）。

---

## 三、语义适配通道：宿主 LLM → `ConnectionRule[]` → 闸门 → 出表

红线：**模型只做语义理解**（把自由写法 / 拓扑图翻成 `ConnectionRule` JSON），不参与端口分配、线缆选型、材料计算与任何单元格取值；产出是草稿，**必须人工确认**。

### 3.1 JSON 契约

```json
{
  "source": "host-llm",
  "rules": [
    {
      "device_types": ["业务交换机"],
      "uplinks": [
        {"specs": [{"count": 2, "speed": "100GE"}], "peer_type": "出口交换机", "peer_count": 2,
         "text": "每台设备2*100GE分别上联2台出口交换机"}
      ],
      "interconnect": {
        "specs": [
          {"count": 2, "speed": "100GE", "purpose": "peer_link"},
          {"count": 1, "speed": "25GE", "purpose": "keepalive"}
        ],
        "unqualified": false,
        "text": "2*100GE+1*25GE互联"
      },
      "ha_tech": "", "ha_members": null, "line_no": 4
    }
  ]
}
```

| 字段 | 约束 |
| --- | --- |
| `device_types` | 非空字符串数组（同一文件内不得重复） |
| `uplinks[].specs[].speed` | `GE / 10GE / 25GE / 40GE / 50GE / 100GE / 200GE / 400GE / 800GE` |
| `specs[].count` / `peer_count` | 正整数 |
| `specs[].purpose` | `""`（普通）/ `peer_link`（PL-1 高速组）/ `keepalive`（PL-2 低速组） |
| `interconnect.unqualified` | 只写「互联」没写数量/速率时 `true`（由 PL-1/2/5 运行期补齐） |
| 未知字段 | **直接拒绝**（不忽略、不兜底） |
| 文本字段 | 含 `eval/exec/compile/lambda:` 等可执行迹象 → 拒绝 |

### 3.2 三道闸门（`review_topology_draft`）

| 闸门 | 判什么 | 不过怎么办 |
| --- | --- | --- |
| `schema` | 字段 / 类型 / 枚举 / 未知字段 / 代码迹象 | `rejected`，不落盘、不确认 |
| `structure` | 规则非空、设备类型不重复、每条至少一条链路 | `rejected` |
| `confirmation` | 只有 `confirmed=true`（或文件带 `status=confirmed` 且 `confirmed_by` 非空）才通过 | `draft_pending_human_review`，**不生效、不出表** |

生效后写 `output/topology_drafts/confirmed_rules.json`（带 `confirmed_by` / `confirmed_at` 与闸门留痕）；未确认草稿写 `draft_rules.json`。回滚 = 删除确认件，改用组网描述 `.txt`。

### 3.3 三种调用方式

```bash
# CLI：草稿只审阅（退出码 3，不出表）→ 加 --confirm-topology 确认并出表
python run_demo.py 设备清单.xlsx rules.json
python run_demo.py 设备清单.xlsx rules.json --confirm-topology
```

```http
POST /api/topology/review
{"rules": [ ... ], "confirmed": false}      # 或 {"confirmed": true} 重审已有草稿
→ {"effective": false, "status": "draft_pending_human_review", "gates": [...], "draft_path": "..."}

POST /api/generate
{"use_semantic_rules": true}                 # 用已确认稿替代组网描述文本（无确认件 → 409）
```

```python
from cad.generation.semantic import review_topology_draft
from cad.pipeline import run

review = review_topology_draft("rules.json", confirmed=False)   # 审阅
assert review["effective"] is False                              # 草稿不生效
review = review_topology_draft("rules.json", confirmed=True, confirmed_by="张三")
res = run(topology=review["confirmed_path"])                     # 等价出表，stats 与离线一致
```

- 未确认 JSON 直接送 `run(topology="rules_draft.json")` 会抛 `TopologyGateError`，**不静默降级**；
- 离线 `.txt` 路径与既有行为完全不变（`RunResult.topology_source = "offline_text"`；语义通道为 `"json_topology"`）。

---

## 四、迁移到别的 agent 的最小步骤

1. 拷贝 `rulepack/` + `cad/` + `run_demo.py`（要页面再拷 `web/`）；`output/`、`hardware_manuals/`、`work_extract/`、`tests/` 不必带。
2. 设 `CAD_RULEPACK_DIR`，跑 `python run_demo.py` 验证 `stats`：29 台版 164 链路 / 128 布线 / 6 材料。
3. 宿主 LLM 按 §3.1 契约产出 JSON → 人工审阅 → `--confirm-topology` 或 `/api/topology/review` 确认。
4. 需要并发 / 多租户时：`output/` 与 `project_input.json` 目前固定在工具根目录，应把工作目录做成任务级隔离（后续 CLI `--out` 改造项）。

## 五、仍然待办 / 边界

- 业务方签字：七份基线、HA 库、组网规范库均 `engineering_release` / `pending_business_signoff`，**不等于业务方已签**；
- 规则包是"资产快照"：YAML 改了要重新 `python -m cad.rulepack build`（`verify` 会报漂移）；
- 语义通道只覆盖「组网关系」这一层；模型不产出端口分配 / 线缆选型 / 材料数量，这些仍全由规则与字典确定性计算。
