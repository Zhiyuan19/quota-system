# Visio 组网图在线编辑 + AI 编排 技术方案 v0.1

> 状态：方案评审稿（未开工），日期 2026-12-23
> 前置：P1–P7 已有 FastAPI 后端、`visio_extract.py`（vsd/vsdx 解析）、ProjectContext/Planner/Chat 编排、Univer「前端壳 + 文件为真相源」在线编辑范式

## 1. 结论（3 句）

1. **主链路照搬 Excel 侧已经跑通的范式**：基线 .vsdx 进 → 解析成「图模型」→ AI 只产出**受约束的 drawing ops** → 确定性写回引擎改 OPC/XML 另存新 .vsdx → 校验 + 差异 + 溯源。LLM 不碰 XML、不画坐标。
2. **vsdx 原生读写走自研包内 XML 增量写回**（不重绘、不丢样式）；**.vsd 只作输入**（本机 Visio 一次性转 vsdx 归档，之后不再编辑 vsd 原生对象）。
3. **在线编辑不做「网页版 Visio」**：服务端把页面渲染成带 shape 锚点的 SVG 供点选/预览，手工编辑只提交增量 op（增删节点、改标签、连线、拖动），保真度由原始 vsdx 兜底，像素级走「下载后用 Visio 精修」的混合流。

---

## 2. 现有资产盘点（已可复用 vs 需新建）

| 已有（直接复用） | 位置 | 说明 |
|---|---|---|
| vsdx/vsdm 解析：页/节点/连线/坐标 | `services/visio_extract.py` | 已有 3 页 173 节点 70 连线实测（三期网络图） |
| vsd → vsdm 转换（Visio COM，缓存） | 同上 | 仅 Windows 本机有效 |
| 缩略图提取、VLM 识图交叉校验 | `visio_extract.py` / `vision.py` | 作直读兜底 |
| 项目事实模型 / @引用文件上下文 | `project_context.py` | 现含 topology 摘要（较粗） |
| 受约束 JSON 规划 + 预演 + 1 轮自动修复 | `planner.py` | drawing ops 可完全套用 |
| 会话/确认生成/幂等/变更集落库 | `api/chat.py`、`api/changesets.py` | 新增 `target=visio` 分支 |
| 「前端壳 + 文件真相源」编辑范式 | Univer 编辑器 | 画布复制同一分工 |

| 需新建 | 模块（建议） | 职责 |
|---|---|---|
| 图模型规范化 | `services/diagram_model.py` | visio_extract 原始输出 → 语义图（节点类型/角色/分区/标题栏/母版字典） |
| 母版与设备字典 | `services/diagram_catalog.py` | 角色识别规则、母版↔设备型号映射、缺失母版兜底策略 |
| vsdx 写回引擎 | `services/vsdx_writer.py` | to 目标的 op 应用：增删改节点/边/标签/位置/标题 |
| 确定性布局 | `services/diagram_layout.py` | 分层布局/网格对齐/避让，算出 PinX/PinY |
| 图纸校验器 | `services/diagram_validator.py` | 10 项（见 §7）+ 重解析 round-trip 一致 |
| SVG 渲染器 | `services/diagram_render.py` | page → SVG + shape 锚点（点选/高亮/缩略图） |
| 历史拓扑资产库 | 表 `topology_assets` + `services/topology_library.py` | 历史项目 Visio 入库、指纹、混合检索 |
| 绘图规划器 | `services/diagram_planner.py` | drawing ops 提示词/约束/预演/引用校验 |
| 画布前端 | `frontend/src/DiagramEditor.jsx` | React + SVG 画布，点选/拖拽/连线/提交 op |
| 联合一致性校验 | `services/cross_check.py` | Visio 节点 ↔ Excel 设备清单/端口表/布线表 |

---

## 3. 范围边界（明确不做什么）

| 做 | 不做（本期） |
|---|---|
| 打开 .vsdx / .vsdm 浏览，节点/连线/分区可视化 | 不承诺「像素级复刻 Visio 渲染引擎」（字体/主题/主题线型等按近似渲染） |
| .vsd 只读导入（转 vsdx 存档后按 vsdx 编辑） | 不做 .vsd 二进制原地写回（闭源老格式，无可靠开源写库） |
| 增量编辑：增删改节点、连线、标签、移动、标题、克隆模板片段 | 不做任意绘图（自由曲线、图层、容器约束、自定义金属模板） |
| 新建母版仅限文件内已有母版或标准母版库 | 不引入用户自定义 stencil 上传编辑 |
| AI 从历史项目 Visio 取模板/片段按新需求改写 | 不做「从零自动画出一张完整组网图」；必须锚定某个基线/模板 |
| 与 Excel 图纸做一致性校验（先告警） | 本期不做 Excel↔Visio 双向自动联动（放 P11 评估） |

---

## 4. 总体架构

```
┌──────────────────────────── 前端 ────────────────────────────┐
│ 项目工作台  │  右侧设计助手对话窗(复用 P7)  │  Visio 画布(新)   │
│ 文件/事实    │  自然语言→建议卡片→确认生成   │  SVG+锚点 点选/拖拽 │
└──────┬───────┴───────────────┬─────────────┴────────┬────────┘
       │ /api/files           │ /api/chat            │ /api/diagrams
┌──────▼───────────────────────▼──────────────────────▼────────┐
│                      编排层（FastAPI）                        │
│  会话历史 + 项目上下文  →  diagram_planner → 预演校验         │
│  changeset(target=visio)：基线 vsdx → apply drawing ops → 新包  │
└──────┬───────────────────────┬──────────────────────┬────────┘
       │                       │                      │
┌──────▼───────┐   ┌───────────▼──────────┐  ┌────────▼─────────┐
│ 解析/渲染     │   │ 写回/布局/校验        │  │ 历史拓扑资产库    │
│ visio_extract│   │ vsdx_writer           │  │ topology_assets  │
│ diagram_model│   │ diagram_layout        │  │ 指纹+结构化+语义  │
│ diagram_render│  │ diagram_validator     │  │ Top-K 模板召回    │
│ (SVG/PNG)    │   │ round-trip 重解析     │  │                  │
└──────────────┘   └───────────────────────┘  └──────────────────┘
       │                       │                      │
  .vsd/.vsdx/.vsdm        新 .vsdx 产物          历史项目 Visio 归档
```

---

## 5. 图模型（中间表示，AI 与编辑都只面对它）

```jsonc
Diagram { id, project_id, file_id, source_format, pages:[Page], catalog:{masters, devices} }
Page {
  page_id, name, background:false, size:{w,h},
  title_block: { text, shape_id },              // 识别出的页面标题（如「2027年…本期业务层网络图」）
  nodes: [Node], edges: [Edge], zones: [Zone],
  texts: [ {shape_id, text, x, y} ]             // 说明文字/图例/设计院署名
}
Node {
  node_id: "p1:s44",            // 稳定锚：页号 + shape ID
  shape_id, master_id, master_name,
  kind: "network_device|server|storage|security|cloud|terminal|rack|text|title|decor|unknown",
  role: "核心交换|接入交换|管理交换|存储节点|防火墙|云资源池|…",   // 规则+模型二级判定
  label: "万兆接入层交换机1（业务）",
  props: { vendor, model, note },                // 从 label/属性段/映射表抽取
  bbox:{x,y,w,h}, group_id
}
Edge {
  edge_id: "p1:c77",
  connector_shape_id, src_id, dst_id,
  label: "10GE 光纤", line:"dynamic|right_angle",
  plane: "业务|管理|存储|其它"                    // 由端点角色+标签推断
}
Zone { zone_id, title:"政务云业务层", member_ids:[…], bbox }   // 一层框/子图分组
```

要点：
- `node_id/edge_id` 是引用的唯一凭据，AI 只能引用上下文里出现过的 id。
- `kind/role/plane` 由**确定性规则**判定（母版名关键字、label 关键字、归属 zone、拓扑位置），模型仅做「不确定项的二次校正」，且校正结果回写可审计。
- 缺省识别不到的先归 `unknown`，不猜；在上下文里如实标出。

---

## 6. 写回引擎 vsdx_writer（方案核心，风险最高）

### 6.1 写回原则
1. **只动变化的页**：复制基线包，仅重写目标 `visio/pages/pageN.xml`，其余部件（母版、主题、媒体、页面 rels）字节级保留。
2. **不新增母版**：节点图标只能从「文件内 masters.xml 已有母版」或「标准母版库（预置 12 个：路由器/交换机/防火墙/核心交换机/存储/服务器/云/机柜/终端/负载均衡/专线/未知）」中选；母版库缺失时降级为「最接近母版 + 文本标注」，并在报告里写明。
3. **ID 只增不复用**：`next_id = max(existing)+1`，页内唯一；新增段位于 `Connects` 之前。
4. **Connect 成对写**：每个新连线 = 1 个连接线 Shape（克隆动态连接线母版，`BeginX/EndX/…`）+ 2 条 `Connect`（`BeginX→端点1`、`EndX→端点2`），端点按 `Connections.Xn` 索引匹配；删除节点时级联删除其所有 Connect 与孤立连接线 Shape。
5. **坐标只由布局引擎给**：节点 `PinX/PinY` 由 `diagram_layout.py` 计算；LLM 只给相对关系（`after=xxx; direction=right`）。

### 6.2 drawing ops（与 ChangeSet 同一套外壳，新增 `target:"visio"`）

| op | 字段 | 说明 |
|---|---|---|
| `add_node` | kind, master, label, after/zone, direction, props | 新增节点，位置由布局引擎计算 |
| `remove_node` | node_id, cascade=true | 级联删连线 |
| `relabel_node` | node_id, label / props | 改文案、改设备型号（保留形状与位置） |
| `add_edge` | src_id, dst_id, label, plane | 新连线（自动选动态连接线母版） |
| `remove_edge` | edge_id | 删连线（不动端点） |
| `relabel_edge` | edge_id, label | 改速率/介质标注 |
| `move_node` | node_id, dx, dy | 手工拖动 |
| `clone_subgraph` | source:{file_id,page,node_ids} / zone_id, anchor, label_map | **复用历史模板/片段**（核心能力） |
| `apply_template` | template_id, page, replace_page | 整页套用历史图纸为基线 |
| `set_title` | shape_id/text 或 文本 | 改页面标题（年份/项目名/平面） |
| `annotate` | text | 记录性说明 |

### 6.3 写回产物
- `outputs/{project}/diagrams/{name}.vsdx`（新文件，不覆盖基线）
- `write_report.json`：变更节点/边、母版选择、坐标、provenance（op ← 用户话术/输入文件/历史模板）、校验结果
- 同步缩略图（PNG）与页面 SVG，供工作台卡片/差异面板
- 重解析 round-trip：重解析产物 → 与目标模型 diff 必须为 0（否则校验失败）

### 6.4 必须先用真实文件验证的 5 个技术假设（开工前 2 天 spike）

| # | 假设 | 验证方式 | 失败时退路 |
|---|---|---|---|
| 1 | 克隆母版实例（动态 Connect 线）能被 Visio 正常识别 | 用 `三期网络图.vsd` 转换包做增线/删线，Visio COM 打开无「修复」提示 | 改为手写 BeginX/EndX + Connections 索引 |
| 2 | 删除节点后渲染无残留 | Visio 打开 + LibreOffice 转 PNG 双验 | 对残留连接线做二次清理 |
| 3 | 新增文本/中文标签不乱码、不溢出 | 写 `<Text>` + 继承母版 Character 段 | 拷贝同页同类 shape 的 Character 段 |
| 4 | 新增节点落在 group/zone 内仍可见 | 对比渲染 | 新节点统一放页顶层，zone 用保持式标注 |
| 5 | Visio COM 在服务端可无头调用且合规 | Windows 服务账号 + Visio 许可确认 | 服务器侧改用 Aspose.Diagram（见 §9） |

---

## 7. 在线编辑与渲染

### 7.1 渲染（服务端 SVG）
- `Shape` 几何（Geometry 段）→ SVG path；`Foreign` 对象（EMF/PNG/OLE）→ 转 PNG 内嵌（EMF 用 Windows GDI+ 或 LibreOffice 批转）；文本/字号/颜色按 Character/Paragraph 段近似。
- SVG 每个可交互元素带 `data-node-id` / `data-edge-id`；输出 `{svg, hotspots, page_meta}`。
- 真值渲染兜底：`LibreOffice headless` 或 Visio COM 导出 PNG/PDF 作缩略图，与 SVG 互校（防止渲染器遗漏元素）。
- 性能：一页 200 shape 级 SVG <150KB，前端秒开；多页按页懒加载。

### 7.2 交互编辑（增量式，不做 Web 版 Visio）
| 动作 | 前端行为 | 提交 op |
|---|---|---|
| 点选节点/连线 | 高亮 + 右侧显示属性/溯源/关联 Excel 行 | — |
| 拖动节点 | 本地预览移动，松手提交 | `move_node`（布局引擎吸附网格） |
| 改标签/型号 | 行内编辑 | `relabel_node` |
| 新增节点 | 左侧母版面板拖入画布 | `add_node`（坐标取落点，吸附） |
| 画连线 | 节点端口拖到另一节点 | `add_edge` |
| 删除 | 选中按 Del | `remove_node` / `remove_edge` |
| 套用模板/片段 | 右侧「历史模板」卡片选择 | `apply_template` / `clone_subgraph` |

- 提交走 `POST /api/diagrams/{cid}/ops`：一次批量应用、一次备份、一次校验、一次重渲染（沿用 P5 缓存思路：DiagramStore LRU，热响应毫秒级）。
- 支持放弃/撤销（沿用 changesets 的 `revisions` + `cell_edits` 同构表 `diagram_edits`）。
- 混合流：画布只解决「看得懂、改得动」；复杂排版给出「下载 .vsdx 用 Visio 精修后重新上传为新基线」的按钮，形成闭环。

### 7.3 差异可视化
- 语义 diff：节点新增（红框）/删除（虚线）/改标签（黄底）/连线增删（粗线/虚化），沿用组网图纸现有配色语义。
- 与 Excel 图纸的 diff 并列展示（一个变更里两边的改动）。

---

## 8. AI 智能体：历史 Visio 复用 + 自然语言改图

### 8.1 流程（一轮对话）

```
用户话术 + @文件 + 项目上下文
   │
   ├─① 需求要素抽取（业务平面/管理层/存储层、设备角色、规模、年代、厂商）
   ├─② 历史拓扑检索 → Top-3 模板/片段（结构化+图指纹）
   ├─③ 上下文拼装：基线图模型(带 id) + 候选模板摘要 + Excel 基线设备/端口 + 设备目录
   ├─④ LLM → {reply, assumptions, questions, ops:[drawing ops], citations}
   ├─⑤ 预演：内存应用 → 布局 → 校验10项 → 紧凑 diff → 引用校验（非法则自动修复 1 轮）
   └─⑥ 建议卡片 → 用户点「确认并生成图纸」→ 复用 ops 确定性写回 → 新 vsdx 变更集
```

### 8.2 历史拓扑资产库（“提取过往项目 Visio”的落地）

| 维度 | 做法 |
|---|---|
| 入库 | 历史 .vsd/.vsdx 上传到资产库（按项目/年份/网络平面打标）→ 解析成图模型 → 存 `topology_assets`（含页面图指纹、节点角色直方图、zone 标题、标题栏文本） |
| 结构化过滤 | 平面（业务/管理/存储）、角色集合覆盖率、节点规模区间、年份/厂商 |
| 指纹相似 | 页面级 Weisfeiler-Lehman 子树哈希 + 角色邻接矩阵，算结构相似度 |
| 语义召回 | 可选：对「页面标题 + 节点标签序列」做 embedding 向量检索（与结构化结果加权融合） |
| 召回输出 | 每个候选给：来源项目/年份/页名、节点数、角色分布、与当前需求的吻合点与差异点（不是把整张图塞给模型） |
| 复用方式 | ① `apply_template` 整页为基线再改；② `clone_subgraph` 只搬某个 zone（如「接入层+汇聚层」）；③ 只取「设备清单/命名习惯/连线标注习惯」作风格参考 |
| 脱敏 | 入库前剔除客户名/IP/项目编号进检索文本，仅保留拓扑结构与角色（原图文件仍加密留档） |

**经验数据**：现有真实样本 `三期网络图_20211130.vsd` → 3 页（业务层/管理层+背景页），173 节点/70 连线，master 102 个（含 Catalyst/交换机/云/服务器等）。说明历史图纸是**可直接拆成角色化模板**的，且母版可跨文件复用需另做母版库映射。

### 8.3 防幻觉硬约束（写进系统提示 + 预演校验）
1. 节点/连线只能引用上下文给的 `node_id/edge_id`；引用不存在 → 该 op 拒绝并触发修复。
2. 新增节点 `kind/master` 必须在「可选母版表 / 设备目录」内；型号不得编造。
3. 不输出坐标；只给锚点（`after`/`zone`/`direction`）。
4. 单轮 ops ≤ 40；跨页操作需显式 `page`。
5. `citations` 只能是真实输入文件名/模板 id/历史文件页名。
6. 需求不清（如没说是业务层还是管理层）→ ops 空 + `questions` 追问（沿用现状行为）。
7. 全程回复中文，先结论后细节，卡片里给出「依据」「待确认」。

### 8.4 与现有对话窗的整合
- 复用 `chat` 会话与 `meta` 结构；消息 `meta` 增加 `diagram_ops`、`diagram_diff`、`diagram_validation`、`diagram_citations`。
- 确认生成：同一条消息同时可产 Excel 产物与 Visio 产物（见 §9），回执给出两个「打开/下载」入口。
- 助手侧新增一个只读工具视图：「历史模板库」可浏览/勾选为模板（手动指定比自动召回更可控）。

---

## 9. 与 Excel 图纸的关系（避免两套真相源）

| 层 | 定位 | 权威度 |
|---|---|---|
| 设备清单/端口表/布线表/耗材表（xlsx） | 工程口径、算量、造价、校验 | **物理真相源** |
| Visio 组网图（vsdx） | 拓扑呈现、汇报、评审 | **视图层** |

- `cross_check.py` 规则（先告警不拦）：Visio 中的网络设备节点应在设备清单中可匹配（按名称/型号/角色）；新增设备（add_device）默认同时要求有对应拓扑节点或明确「不上图」；连线标签（速率/介质）与布线表记录不矛盾；拓扑节点数 vs 端口表本端设备数偏差提示。
- 一个「项目变更」可聚合 `xlsx changeset + visio changeset`，UI 同时展示两边 diff。
- P11 评估自动联动：`add_device` 带 `diagram` 参数时自动生成 `add_node + add_edge` 到 Visio；反向 Visio 改 → 生成「待同步 Excel」清单，人工确认。

---

## 10. 校验器（Visio 版，10 项 + round-trip）

| # | 检查 | 级别 |
|---|---|---|
| 1 | 包结构完整（zip、[Content_Types]、必需部件） | 错 |
| 2 | Shape ID 页内唯一，Connect 两端均存在 | 错 |
| 3 | 无孤儿连接线（缺起点或终点） | 错 |
| 4 | 节点文本为空但被判定为设备类 | 告警 |
| 5 | 新增节点使用的母版已登记（文件内/母版库） | 错 |
| 6 | 连线两端角色合法（规则表可配，如存储节点直连管理交换需标注） | 告警 |
| 7 | 关键网络设备缺速率/介质标注 | 告警 |
| 8 | 与 Excel 设备清单/端口表交叉一致 | 告警/错（可配） |
| 9 | 标签长度/面积溢出 shape（按可见字数估算） | 告警 |
| 10 | 页面标题符合命名规范（年份 + 项目 + 平面） | 告警 |
| 11 | 重解析 round-trip 与目标模型 diff = 0 | 错 |

统一 `{ok, summary, errors, warnings, checks}`，与现有 `validator.py` 同构，前端校验面板复用。

---

## 11. 组件选型对比

| 能力 | 自研（推荐） | 开源/转换器 | 商业库 |
|---|---|---|---|
| vsdx 解析 | ✅ 已有 `visio_extract.py` | — | Aspose.Diagram 可作校验对照 |
| vsd 读取 | ✅ 已有 Visio COM（Windows） | LibreOffice/libvisio **只读**，保真一般 | Aspose.Diagram（跨平台，需授权） |
| vsdx 写回 | ✅ `vsdx_writer`（OPC/XML 增量，可控、无水印） | 无成熟开源写库 | Aspose.Diagram（省事，按开发者/年授权） |
| 在线渲染 | ✅ SVG（几何+文本近似） | LibreOffice headless 导 PNG/PDF 兜底；Visio COM 导出 | — |
| 编辑画布 | ✅ React+SVG 轻画布（增量 op） | draw.io/mxGraph（导入导出丢 Visio 格式，双轨不建议） | — |
| 历史检索 | ✅ 结构化 + WL 哈希 | — | — |
| 布局 | ✅ 分层（Sugiyama）+ 网格吸附 | — | — |

**服务器部署注意**：Visio COM 只在「Windows + 已装 Visio + 授权」可用；若未来后端要迁 Linux 容器，须二选一：① 保留一台 Windows 转换 worker（vsd→vsdx 一次性任务）② 采购 Aspose.Diagram 替换转换与写回。写回引擎接口设计成 `DiagramBackend` 抽象，留好切换位。

---

## 12. 分阶段实施（建议 P8–P11）

| 阶段 | 内容 | 关键验收 | 估时 |
|---|---|---|---|
| **P8 图模型与只读闭环** | `diagram_model`、`diagram_catalog`（角色/母版字典）、SVG 渲染、资产入库+模板检索、`/api/diagrams` 只读预览/节点点选 | 三期网络图 3 页全渲染可点选；历史库能召回同平面模板 Top3 | 2 周 |
| **P9 写回引擎** | 5 项 spike 先过 → `vsdx_writer`（11 个 op 中的 8 个基础 op）、`diagram_layout`、校验 11 项、changeset(target=visio)、diff/溯源/下载 | 真实 vsdx：新增节点+连线+改标题+删节点，Visio 打开无修复、round-trip=0、校验通过 | 2 周 |
| **P10 AI 绘图编排** | `diagram_planner`、模板复用 `apply_template/clone_subgraph`、预演+修复、对话窗接入、确认生成 | 自然语言「把三期的接入层模板套到新项目，管理网加 2 台存储节点并连到存储交换」→ 合理 ops → 生成可打开 vsdx | 1.5 周 |
| **P11 画布编辑 + 联合一致性** | 拖拽/连线/改标签提交、撤销、差异高亮、cross_check、试点验收、文档 | 试点：一套真实项目从历史模板→AI 改图→手工微调→导出全链路 | 2 周 |

---

## 13. 风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| vsd 老格式无可靠写库 | 不能在线编辑 .vsd | 明确范围：vsd 只读→自动转 vsdx 存档再编辑；UI 明示 |
| Visio COM 无头/许可风险 | 服务器不可用 | 需求验证：本机 COM 已通；生产走 Windows worker 或 Aspose 二选一 |
| 母版/字体缺失导致样式漂移 | 渲染/导出不一致 | 只用文件内母版；字体白名单+回退；渲染双引擎互校（SVG vs LibreOffice/Visio 导出） |
| 组嵌套/子形状文本解析缺失 | 节点漏识别或层级乱 | 递归子 Shapes，group 只作 zone 容器，不单独当节点 |
| EMF/OLE 对象无法直接显示 | 部分图形空白 | 服务端转 PNG 缓存；无法转的占位并告警 |
| LLM 幻觉设备/坐标/id | 生成错图 | 硬约束（§8.3）+ 预演校验 + 1 轮修复 + 必须引用真实 id |
| 历史图纸含客户敏感信息 | 合规 | 入库检索文本脱敏，原图权限控制；引证只给项目代号 |
| 200+ shape 页面的写回/渲染耗时 | 体验 | 页级懒加载/缓存；单页写回实测目标 <1s |
| 画布交互复杂度蔓延 | 工期失控 | 画布只做增量 op 集合（8 类动作）；不做任意绘图；复杂排版回 Visio |

---

## 14. 需要老板拍板的 5 件事

1. **vsd 的定位**：接受「vsd 只读导入，编辑只在 vsdx 上进行」吗？（若要原生编辑 vsd，成本和风险大幅上升）
2. **写回保真底线**：必须保留原 vsdx 的母版/样式/其他页字节不变（→ 自研写回），还是允许重新生成一张新图（→ 可考虑商业库/更简单路径）？
3. **在线编辑深度**：本期做到「点选/拖拽/连线/改标签/套模板」增量编辑即可，还是期望在网页里完成全部 Visio 排版？
4. **历史 Visio 资产**：过往项目 Visio 图纸是否有集中归档、大概多少份、能否作为模板库入库（这是 AI 复用能力的天花板）？
5. **Excel↔Visio 联动节奏**：本期只做一致性告警，还是要一步做到「改设备清单自动同步拓扑」？

---

## 15. 接口草案（供评审）

```
GET    /api/projects/{pid}/diagrams                      图纸列表（基线/历史模板）
POST   /api/projects/{pid}/diagrams/import               上传 vsd/vsdx（vsd 自动转 vsdx 存档）
GET    /api/diagrams/{did}/render?page=                  页面 SVG + hotspots + meta
GET    /api/diagrams/{did}/model                         图模型（节点/边/分区/角色）
GET    /api/diagrams/{did}/thumbnail                     缩略图 PNG
POST   /api/projects/{pid}/diagrams/search               历史模板检索（结构化+指纹）
POST   /api/diagrams/{did}/changesets                    创建 visio 变更集（ops 预演不落盘）
POST   /api/diagram-changesets/{cid}/apply               确定性写回 → 新 vsdx + 校验 + diff
GET    /api/diagram-changesets/{cid}/validation|diff|provenance
GET    /api/diagram-changesets/{cid}/download            下载 .vsdx
POST   /api/diagram-changesets/{cid}/ops                 批量 draw op（画布提交，含备份/撤销）
POST   /api/chat/messages/{mid}/apply-visio              确认卡片 → 复用 diagram_ops 生成
```

---

## 16. 参考与样本

- 真实样本：`fixtures/inputs/三期网络图_20211130.vsd`（转 `.vsdm` 3 页 / 212、210、180 shape / 77、71、61 Connect / 102 master / 23 媒体件）
- 现有实现：`backend/app/services/visio_extract.py`、`planner.py`、`api/chat.py`、`api/changesets.py`
- 关联方案：`../docs/设计图纸辅助生成智能体-开发方案-v1.md`、本目录 `README.md` P1–P7 记录

---

## 附：开源方案调研（2026-12-23）

结论：**没有「开箱即用、又能原生读写 vsdx、又能 AI 改图」的一体化开源方案。** 存在四类局部成熟件，可组合使用：

### A. 在线 Visio 编辑器（网页版对标）

| 项目 | 能力 | 关键限制 | 许可 |
|---|---|---|---|
| **OwlOffice-flow** | TS+SVG+JSZip 纯前端；VSDX 读写、多页/图层/组合/泳道/跳线/自动布局/避障；网络拓扑图形组 | 20MB 内；复杂母版与嵌入对象受限；OLE/EMF 不支持；今年新项目社区小 | MIT |
| **DiaCraft** | 纯 Rust；读写 vsdx/vsdm/vssx 等；Web(WASM)/桌面/CLI/MCP 四形态；275 stencil 6883 master；ShapeSheet | 0.2.x 早期版本，部分控件未完成；文档主语言英 | MIT/Apache-2.0 |
| **draw.io / diagrams.net** | 成熟度最高；Web+桌面；自托管 Docker；`embed=1&proto=json` + postMessage 可 iframe 集成；embed 的 load 可直接吃 `application/vnd.visio` data URI | **VSDX 导出 26.1.0 起已移除**（官方明确不恢复，仅 Atlassian 保留）；VSDX 导入会被「拍平」，母版/图层/粘附细节丢失；原生格式是 .drawio | Apache-2.0（核心非全开） |
| **LibreOffice Draw** | 经 libvisio 读 vsd/vsdx，可转 PDF/SVG/PNG；可 headless 做渲染兜底 | 不能存回 Visio 格式；非绘图工具定位 | MPL |

### B. AI 改图（自然语言 → 图）

| 项目 | 定位 | 与 vsdx 关系 |
|---|---|---|
| **DayuanJiang/next-ai-draw-io** | ~37.6k star，Apache-2.0；AI 对话修改**已有画布**（选中局部改 / 流式高亮 / 版本卡回退 / 缩略图）；25+ 模型（含 DeepSeek/Ollama）；部署 Docker/内网 | 仅 `.drawio/.svg/.png`，**不支持 vsdx**；思路可直接借鉴（AI 读写共享画布模型、变更高亮与可撤销） |
| **jgraph/drawio-mcp**（官方） | MCP 协议；生成 XML/Mermaid/CSV；ELK 分层布局、libavoid 正交避障；10000+ shape 检索；Tool Server 本地不出网 | **无 vsdx 支持**；不直接修改已有文件（需自己传 XML） |
| **lgazo/drawio-mcp-server** | 1.5k star，MIT；MCP 控制 draw.io 编辑器：增删改节点/连线/图层/页面，导入导出 XML/SVG/PNG；自带内置编辑器 | 只作用 draw.io 模型，无 vsdx |
| **cisco-open/network-sketcher** | 434 star，Apache-2.0；网络工程师向：结构化数据+自然语言 → L1/L2/L3 拓扑；导 SVG/PPTX/drawio；Cisco ACI/Meraki/NetBox 导入；Local MCP/Web/离线 | 网络拓扑领域最贴近的参考；**输出不是 vsdx**（可转 drawio） |
| **TopFac** | MIT；中文；自然语言/结构化文本 → draw.io 拓扑；Nuxt+Hono 轻量；版本对比 | 输出 `.drawio`；小而完整，逻辑可参考 |
| **SamyiHu/dsh-visio** | DSH 插件；vsdx SVG 预览 + 形状编辑 + 连线 + 关系审计 | 极小项目（2 star），仅作思路参考 |

### C. vsdx 底层读写库

| 库 | 能读 | 能写 | 备注 |
|---|---|---|---|
| **dave-howard/vsdx (Python)** | shapes/text/connects/几何/属性/嵌套 | **import 支持最全的开源读库**；可改文本、移动、删形状、`add_connector_between` 加连线、复制形状/页、Jinja 模板渲染；最近更新支持 py3.14 | 新连接器支持仍标注不完整；适合做基础读写，高级样式仍需补 XML |
| **wijnberg-net/vsdx-go** | Go 库读写 vsdx | 社区极小（3 star） | 仅备选 |
| **Aspose.Diagram**（商业） | 读写 vsd/vsdx 全格式，支持渲染导出 | 跨平台，不依赖 Visio | 价格/授权需评估；可作为「写回/转换」兜底 |
| **Visio COM (pywin32)** | Windows+本机 Visio | 100% 兼容 | 无头服务有许可与稳定性风险 |

### D. 对原方案的修正建议

1. **在线编辑画布**：原方案「自研 SVG 增量画布」改为 **先评估 OwlOffice-flow / DiaCraft 直接接入或 fork**（它们已实现 vsdx 读写、多页、组合、避障、SVG 渲染），自研只补「业务 op 接口 + AI 编排层 + 溯源校验」。若对复杂母版/EMF 保真要求高，则退回「draw.io embed 编辑器 + vsdx→drawio 转换」的双轨方案（代价：无法原生存回 vsdx）。
2. **AI 改图**：可复用 next-ai-draw-io 的交互范式（AI 修改高亮、版本卡回退、选中区域局部改），但模型层用我们现有的「受约束 ops + 确定性写回」，不直接把整图 XML 交给模型改。
3. **历史拓扑复用**：network-sketcher 的「结构化数据→L1/L2/L3 拓扑 + 导出」逻辑，可参考其数据模型组织我们的资产库；它不生成 vsdx，需自己接 writer。
4. **渲染兜底**：保留 LibreOffice headless 导图（已有 lo_recalc 基础设施）与 DiaCraft Web(WASM) 作 SVG 渲染对照。

> 数据来源：各项目 GitHub README 与 npm 页面，2026-12-23 检索。

---

## 附：真实样本实测记录（2026-12-23）

样本：`三期网络图_20211130.vsd` 经本机 Visio 转换的 `.vsdm`（697,584 B；3 页，page1/2/3 = 212/210/180 个 Shape、77/71/61 个 Connect、109/113/112 段文字，共 602 shape / 209 Connect / 334 Text；102 个 master、23 个媒体件、165 个 zip 部件）。测试目录 `C:\Users\linzy\AppData\Local\Temp\visio-test\`，浏览器 Edge（headless + Playwright），本机 Visio 16 作最终验收。

### 1. OwlOffice-flow 0.1.0（npm，纯前端 TS+SVG）

| 场景 | 结果 |
|---|---|
| 导入 3 页原始 vsdm | ❌ 提示 `This version supports single-page VSDX diagrams.`，不加载 |
| 单页化（只留 1 页）后导入 | ❌ 提示 `The file contains grouped shapes or embedded objects this version cannot edit.`，不加载（真实组网图含大量 Group / Foreign 对象） |
| 仅普通页（无背景页）导入 | ❌ 仍报单页/分组限制，未加载 |
| Demo 内建流程图（6 shape 6 connector） | ✅ 正常显示、可编辑 |

**结论：0.1.0 对真实项目组网图不可用**（单页限制 + 分组/嵌入对象限制，两个硬伤都撞上）。

### 2. DiaCraft 0.2.8（Rust，Web WASM 构建 `diacraft-0.2.8-web.zip`，31 MB）

（egui canvas，无 DOM；用 Chrome DevTools 协议模拟把文件拖放到 canvas 上打开；`Ctrl+S` 触发下载）

| 步骤 | 结果 |
|---|---|
| 打开 3 页真实 vsdx | ✅ 成功，底部出现 3 个页面标签（`政务云管理层网络图` / `政务云业务层网络图` / `背景-3`），拓扑渲染完整（交换机、服务器、虚线框、图例、标题栏） |
| 原样保存 round-trip | ✅ 165/165 部件中 **164 个字节完全一致**，仅 `docProps/app.xml` 变化（4717→4677 B，Application 从 Microsoft Visio 改为 DiaCraft）；3 页 shape/connect/text 计数逐页完全一致（602/209/334）；147 个 master+media 部件字节全同 |
| 实际编辑：画矩形 + 输入 `AI-NODE-TEST` + 保存 | ✅ 成功；`visio/pages/page3.xml` 新增 1 个 Shape（ID 2079，Type=Shape，Standard 几何 5 点、4 个连接点、Text=`AI-NODE-TEST`），总计数 603 shape / 209 connect / 335 text；母版、媒体件、其他页字节不变 |
| 编辑后再次打开 DiaCraft | ✅ 正常，矩形与文字都在 |
| 二次 round-trip（对编辑后文件再存） | ✅ **164/164 部件完全一致**（导出幂等，稳定） |
| 本机 Visio 16 打开编辑后 vsdx | ✅ 正常打开（需注意样本实际是 macroEnabled 类型、契约扩展名应为 `.vsdm`）；3 页齐全；第 1 个页面「政务云管理层网络图」124 shape（原 123 + 新增 1）；新增矩形 `AI-NODE-TEST` 在 Visio 中正确渲染，中文备注/标签全部正常 |

**发现的限制：**

1. **中文在 DiaCraft Web 画布上显示为方块（tofu）**。原因：Web 版 wasm 内嵌字体仅 DejaVu Sans + Ubuntu-Light + Hack（都不含 CJK 字形），Web 版无法像桌面版那样访问系统字体，日志为 `No font for (U+XXXX) in ...: rendering the tofu glyph instead`。**文件数据本身没问题**——同一文件在 Visio 中打开中文完全正常，DiaCraft 也是按原字符写回 XML（`AI-NODE-TEST` 是 ASCII 所以显示正常）。→ **Web 版对中文组网图目前不可用于「看」，只能用于结构化编辑/读写**。桌面版（0.2.7 起有「系统字体回退」）理论可解决，需另行验证。
2. **缩略图丢失**：导出时丢弃 `docProps/thumbnail.emf` 及其 `_rels/.rels` 关系（165→164 个部件），`docProps/core.xml` 的 `dcterms:modified` 等被改写。
3. 保存时的告警文案里有 `shapes on hidden layers was not saved`：**本样本 3 页都没有定义 Visio 图层**（`LayerMember` 全空、无 `<Layers>` 节点），未触发；但**含隐藏图层的真实文件会丢隐藏图层上的形状**，需在选型/校验中单列。
4. 保存格式：DiaCraft 支持把打开的文件按**原格式**写回（`.vsdx` 进 → `.vsdx` 出；`.vsdm` 进 → `.vsdm` 出），也支持 .drawio / .excalidraw / .odg / .svg / .png 等多种另存。

### 3. 对选型结论的影响（修订 §附.D）

- **DiaCraft Web 0.2.8 是目前唯一能打开真实多页 vsdx 并做近乎无损 round-trip 的开源编辑器**（结构保真度远超 draw.io：draw.io 导入 vsdx 会拍平母版/图层且导出丢 vsdx）。其 round-trip 已实测**字节级幂等**，可作为「在线编辑画布」候选。
- 但 **中文渲染方块是硬伤**（Web 版无 CJK 字体），且**隐藏图层会丢**、缩略图丢失。落地建议：
  - 短期：DiaCraft 只用作**编辑/读写引擎**（或 CLI/WASM 服务端 DOM 外调用），**展示层用服务端 SVG 渲染**（我们自己的 SVG 渲染器，字体栈走系统 CJK）规避方块问题；
  - 或评估 **fork DiaCraft** 注入 CJK 字体（wasm 内嵌字体或 Web 字体加载入口）—— 需评估 Rust/wasm 改造量；
  - **draw.io embed** 仍留作「纯展示 + 轻编辑」的轻量双轨，不承担 vsdx 原生写回。
- **OwlOffice-flow 0.1.0 对真实组网图不可用**，不建议投入。
- AI 层仍按原方案「受约束 ops + 确定性写回 + 校验」，不直接让模型改 XML。

> 实测产物：`C:\Users\linzy\AppData\Local\Temp\visio-test\`（`43_diacraft_edited.vsdx`、`51_diacraft_edited2.vsdx`、`sample.vsdx`；截图 `35/42/43/44/45/50_*.png`，Visio 验收图 `visio_check_p1/p2/p3.png`）

---

## 附：DiaCraft Web 注入 CJK 字体实测（2026-12-23）

**结论：注入成功。** 在 DiaCraft 0.2.8 源码上改 3 个文件 + 增加 1 个字体子集文件（2.1 MB），用 WSL 的 Rust 1.95.0 重新构建 wasm，Web 版打开真实 3 页中文组网图后，**画布图形标签、备注、图例、标题栏中文全部正常显示（不再是方块）**；编辑链路（画矩形→输入中文→保存）与 Visio 验收全部通过。

### 1. 做法（最小改动，3 个文件 + 1 个字体）

| 文件 | 改动 |
|---|---|
| `crates/fonts/faces/cjk/WenQuanYiZenHei-sub.ttf`（新增） | 文泉驿正黑子集：GB2312 一二级汉字 + 常用中文标点 + ASCII，6886 字形，2.1 MB（原字体 16.8 MB TTC） |
| `crates/fonts/src/lib.rs` | 新增 `CJK_SANS_FAMILY = "WenQuanYi Zen Hei"` 与 `CJK_SANS_FACES`（`include_bytes!` 该 TTF） |
| `crates/fonts/src/db.rs` | `built_in()` 的字体链末尾追加 `.chain(CJK_SANS_FACES)` —— 让**画布渲染**（`diacraft_fonts::FontDb`，含中文回退搜索 `covering_checked`）能找到中文字形 |
| `crates/ui-egui/src/fonts.rs` | `font_definitions_with()` 把 CJK 字体加入 egui `Proportional` / `Diacraft-Strong` 回退链（Ubuntu-Light、Hack 之后）—— 让**文本框/界面上的中文**不再画豆腐块 |

> 注：Web 版走 `FontDb::bundled()`（不是 `CRAFT_FONTS_DIR`，后者在 wasm 构建被 `build_input.rs` 刻意忽略），所以必须改源码内嵌；纯二进制 patch 不可行（wasm 数据段校验 + 字体非标准编码）。

### 2. 构建方法（本机无 Windows Rust 工具链，全在 WSL Ubuntu-22.04 完成）

- 工具：`rustup target add wasm32-unknown-unknown`；`wasm-bindgen 0.2.130`（musl 预编译，与 Cargo.lock 一致）；`binaryen wasm-opt version_133`。**预编译 trunk 0.22.2 在本机 WSL（glibc 2.35）跑不了（需 2.39）**，故绕过 trunk：直接 `cargo build --profile web --target wasm32-unknown-unknown -p diacraft-web --locked`（8 分 32 秒）→ `wasm-bindgen --target web` → `wasm-opt -Oz`。
- 加速：GitHub 直连慢，WSL git 配 `insteadOf https://github.com/ → https://gh-proxy.com/https://github.com/`，crates.io 直连正常。
- 复刻打包（`cargo xtask site --web` 的产物布局）：把 `wasm-opt` 后的 33.6 MB wasm 按 8 MiB 切成 5 个 part，更新 `manifest.json`（glue/parts/sha256/总 bytes）与 `index.html`（glue 的 modulepreload href+sha384 integrity、parts preload 链接），其余（assets、stencils、start.js）不动。
- 脚本/产物：`visio-test\pack_webcjk.py`、补丁 `visio-test\cjk_font_inject.patch`、字体 `visio-test\WenQuanYiZenHei-sub.ttf`；成品目录 `visio-test\web-cjk\`。

### 3. 验证结果

| 项 | 结果 |
|---|---|
| 体积 | 原版 wasm 32.09 MB → CJK 版 33.64 MB（+1.55 MB，+4.8%）；分片后单 part ≤ 8 MiB，仍满足 25 MiB 上限 |
| 打开真实 3 页 vsdx | ✅ 3 页标签齐全，画布中文（`备注：1.NRU：采用负荷分担方式…`、`城域网`、`独立池一`、标题栏 `广东南方电信规划咨询设计院有限公司` 等）**全部正常**；对比原版同位置全是方块 |
| 编辑输入中文 | ✅ 画矩形 → 键盘输入 `政务云核心交换机` → 正在编辑的文本框内中文正常（egui 字体链生效）→ Escape 提交后画布中文正常 |
| 保存写回 | ✅ 164 部件，新增 Shape（ID 2079，Text=`AI-NODE-TEST`）保留，中文文本按原字符写回 |
| Visio 16 打开保存文件 | ✅ 3 页齐全（124/127/125 shape），中文渲染正常，新增矩形与文字正确 |
| 二次保存幂等 | ✅ 重开 → 保存 → 164/164 部件字节一致，sha256 相同 |
| 控制台报错 | ✅ 无 |

### 4. 对选型结论的修订

- 原「Web 版中文方块是硬伤」**已解除**：fork 注入 CJK 字体只需改 3 个文件 + 1 个 2.1 MB 子集字体，改造量很小，可维护（升级版本时重新打这 3 处即可，或向上游提 PR 增加 `CRAFT_FONTS_DIR` 之外的 wasm 字体注入口）。
- 剩余限制不变：① 导出丢 `docProps/thumbnail.emf` 缩略图；② 含隐藏图层的文件会丢隐藏图层上的形状（保存告警）；③ 按原格式写回（vsdx→vsdx / vsdm→vsdm）；④ 子集仅覆盖 GB2312 + 常用标点，生僻字/繁体/日韩文字仍会缺字（可用同样方法换更大子集或装全量字体，代价是体积）。
- 落地建议更新为：**DiaCraft Web（CJK 改造版）直接作为在线编辑画布**，不再必须依赖服务端 SVG 兜底中文；AI 层仍按「受约束 ops + 确定性写回 + 校验」不变。
