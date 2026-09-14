# 预算表 Excel 在线预览/编辑 — 设计

**日期：** 2026-09-12
**状态：** 已确认，待实施（P0）

---

## 1. 背景与问题

用户在 `BudgetEditorPage`（`/agent/:sessionId/budget`）编辑完预算后，只能点「下载预算表」拿到 xlsx 文件，用本地 Excel 打开才能看到**最终版式**（合并单元格、五级分组、公式链、表五费率联动）。

问题：**结构化编辑器的视图 ≠ 最终 xlsx 的视图**。用户在网页上看到的 5 张 antd 表格，看不到参数表/表一/表二/表二下浮后/表五/工程投资分析表，也无法确认"下载出来的到底长什么样"。

目标是在**下载按钮旁边再加一个按钮**，直接在当前网页打开生成的 xlsx 的在线预览，后续支持单元格级编辑。

---

## 2. 目标 / 非目标

### 目标
- G1：`BudgetEditorPage` 顶栏新增「在线预览」按钮，紧邻「下载预算表」左侧
- G2：点击后进入独立页面，在线渲染生成的预算表（**14 个 sheet**，含合并单元格、列宽行高、数字格式、公式计算结果）
- G3：**预览所见 == 下载所得**（两者共用同一份工作簿合成逻辑）
- G4（P1）：业务数据区支持单元格级编辑，保存后回写 DB
- G5（P2）：支持在数据区末尾插行/删行

### 非目标
- 不做多人协同编辑
- 不做图表 / 透视表 / 打印
- 不放开模板区、公式区、表头、费率（参数表/表二/表五）的编辑
- 不自研 xlsx 的浏览器端导入导出（由后端 openpyxl 桥接）
- 聊天页 `AgentChatPage` 暂不加入口（用户明确排除）

---

## 3. 现状关键事实（2026-09-12 实测）

| 事实 | 数值 / 说明 |
|---|---|
| 模板 sheet 数 | **14**（不是 8）：下拉表单 / 信息填写表 / 参数表 / 表一 / 表二 / 表二下浮后 / 表三甲 / 表三乙 / 表三丙 / 表四主材 / 表四设备 / 表五 / 工程投资分析表 / 集成工作量细表 |
| 模板路径 | `backend/app/templates/预算模板.xlsx`（`get_template_path()`） |
| 生成入口 | `GET /api/agent/sessions/{id}/download`（`api/agent.py:633-880`），**约 200 行建表逻辑内联在路由函数里** |
| 构建方式 | `load_workbook(模板)` → 清项目值 → 填表四主材/表四设备 v2/表三甲/表三丙/集成工作量细表 → 重算表五 D21 → 按模板顺序重排 sheet |
| 模板公式缺陷 | `HLOOKUP(集成定额, ...)` 依赖外部命名区域，模板里本来就断链，现有代码用 `IFERROR(...,0)` 包住 |
| `_add_cached_values()` | 只认 `=A*B` 与 `=SUM(X1:X2)` 两种形态，**无法解析模板的跨表公式链** |
| 前端包管理器 | **pnpm 11.1.3**（`node_modules/.pnpm/`） |
| 前端栈 | React 19.2 + antd 6.3 + Vite 8（rolldown-vite） |
| 后端运行环境 | `backend/.venv`，Python 3.11.15 |
| 后端测试基线 | `cd backend && ./.venv/bin/python -m pytest tests/ -q` → **43 passed** |

---

## 4. 方案选型

### 采纳：Univer OSS + 自研 openpyxl ↔ snapshot 桥

| 能力 | `@univerjs/*` (OSS, Apache-2.0) | `@univerjs-pro/*` (商业) |
|---|---|---|
| 渲染引擎 / 单元格编辑 / 多 sheet / 数字格式 / 筛选排序 / 数据验证 | ✅ | — |
| **公式引擎** | ✅ `@univerjs/engine-formula` | 性能增强版 |
| **xlsx 导入 / 导出** | ❌ 属 Pro | ✅ |

**关键洞察：Univer 的 xlsx 导入导出属 Pro，但本项目不需要它。** 后端已有 `openpyxl`：

- **读**：`openpyxl` 读模板 → 转成 Univer 的 `IWorkbookData` snapshot（JSON）
- **写**：前端 snapshot → 后端 → `openpyxl` 回写

因此**只需 OSS 版即可同时获得「单元格编辑 + 真实公式计算」**，无需购买 Pro。公式引擎在 OSS 内，顺带解决了「模板公式链无缓存值、`_add_cached_values` 算不出来」的问题。

### 被否方案

| 方案 | 否决理由 |
|---|---|
| 前端 SheetJS 渲染 HTML 表格 | 社区版读不到 cellStyles，合并单元格需手搓，渲染结果是"裸表"，用户不会信任 |
| 服务端 openpyxl → 自研 HTML | **只读**。用户明确要求单元格级编辑，做两套会重复投入 |
| LibreOffice headless → PDF | 只读；镜像 +400~700MB（含 CJK 字体）；每次预览 1-3s |
| OnlyOffice / Collabora 容器 | 保真度最高且可编辑，但需独立容器 + WOPI 回调 + JWT，对"预览+轻编辑"过重 |
| Luckysheet / Handsontable | 前者 2021 年停更；后者非 GPL 需商业授权 |

---

## 5. 架构

```
POST /generate (或已有 session)
        │
        ▼
┌──────────────────────────────────────────────┐
│ build_budget_workbook(db, session) -> Workbook │  ← 从 download_budget 抽取
│  （唯一的建表逻辑，download / preview 共用）    │
└──────────────────────────────────────────────┘
        │                              │
        ▼                              ▼
┌────────────────┐        ┌───────────────────────────┐
│ GET /download  │        │ workbook_to_univer_       │
│ 直接存 xlsx     │        │ snapshot(wb) -> IWorkbookData │
│ 返回二进制      │        └───────────────────────────┘
└────────────────┘                    │
                                      ▼
                         ┌──────────────────────────┐
                         │ GET /preview             │
                         │ → {snapshot, editable,   │
                         │    coord_map}            │
                         └──────────────────────────┘
                                      │
                                      ▼
                         ┌──────────────────────────┐
                         │ BudgetWorkbookPage.jsx   │
                         │  Univer 只读 / 可编辑     │
                         └──────────────────────────┘
```

### 文件结构

| 文件 | 职责 |
|---|---|
| `backend/app/services/budget_workbook.py` | **新增**。`build_budget_workbook()` — 唯一的建表逻辑 |
| `backend/app/services/xlsx_to_univer.py` | **新增**。openpyxl `Workbook` → Univer `IWorkbookData` |
| `backend/app/api/agent.py` | `download_budget()` 改为调用 builder；新增 `GET /preview` |
| `backend/tests/test_budget_workbook.py` | **新增**。验证建表产物结构 |
| `backend/tests/test_xlsx_to_univer.py` | **新增**。验证 snapshot 形状与关键单元格 |
| `frontend/src/lib/univer/setup.js` | **新增**。`createUniver()` 单例 + locale |
| `frontend/src/components/BudgetWorkbook.jsx` | **新增**。Univer 容器（props: `sessionId` / `editable`） |
| `frontend/src/pages/BudgetWorkbookPage.jsx` | **新增**。`/agent/:sessionId/workbook` 页面 |
| `frontend/src/lib/api/preview.js` | **新增**。`getPreview()` |
| `frontend/src/App.jsx` | 新增路由 |
| `frontend/src/pages/BudgetEditorPage.jsx` | 顶栏 43-52 行加按钮 |

---

## 6. 数据契约

### 6.1 可编辑列矩阵（P1 启用，P0 全部只读）

| Sheet | 数据区行 | 可编辑列 | 锁定（公式列） | 对应 DB |
|---|---|---|---|---|
| 参数表 | — | `D3`（项目名称） | 其余全部 | `AgentSession.project_name` |
| 表一 / 表二 / 表二下浮后 / 表五 / 工程投资分析表 / 信息填写表 / 下拉表单 | — | 无 | 全部 | — |
| 表三甲 | 9–26 | `B C D E F G` | `H(=F*E) I(=G*E)` | `BudgetEntry` (construction) |
| 表三乙 | — | 无 | 全部 | — |
| 表三丙 | 10–17 | `B C D E F G H` | `I(=E*G) J(=I*H)` | `BudgetEntry` (instrument) |
| 表四主材 | 10–107 | `B C D E F J K L` | `G(=E*F) H(=G*0.13) I(=G+H)` | `BudgetMaterialEntry` |
| 表四设备 | `TABLE4_EQUIPMENT_ROWS` 各类预留行 | `B C D E F J K L` | `G H I` | `BudgetEquipmentEntry` |
| 集成工作量细表 | 11–63 | `C D E F G H` | `B(公式) I(=G*H)` | `IntegrationWorkloadEntry` |

**规则：数据行内的非公式列可编辑。**

### 6.2 snapshot 映射规则（openpyxl → Univer `IWorkbookData`）

Univer 的 `cellData` / `mergeData` / `columnData` / `rowData` 均使用 **0 基**索引，openpyxl 使用 **1 基**，转换时统一减 1。

| openpyxl | Univer |
|---|---|
| `ws.iter_rows()` 值 | `sheets[id].cellData[row0][col0] = {"v": ...}` |
| 值以 `=` 开头 | `{"f": "=..."}`（交给 Univer 公式引擎计算） |
| `cell.font.bold` / `color` / `size` | `styles[sid] = {"bl": 1, "cl": {...}, "fs": ...}` |
| `cell.fill.fgColor`（rgb / theme / indexed） | `styles[sid]["bg"] = {"rgb": "#RRGGBB"}`；theme/indexed 颜色连同 tint 在后端解析成 rgb（`IColorStyle` 无 tint 字段，且 Excel 的 theme 索引与 Univer `ThemeColorType` 方向相反，不能直接塞 `th`） |
| `cell.border.*.style == "thin"` | `styles[sid]["bd"] = {"t":{"s":1},"b":{"s":1},"l":{"s":1},"r":{"s":1}}` |
| `cell.alignment.horizontal/vertical` | `styles[sid]["ht"]` / `["vt"]` |
| `cell.number_format` | `styles[sid]["n"] = {"pattern": "#,##0.00"}` |
| `ws.merged_cells.ranges` | `sheets[id].mergeData = [{startRow,startColumn,endRow,endColumn}]`（0 基） |
| `ws.column_dimensions[c].width`（**字符数**） | `sheets[id].columnData[c0] = {"w": _excel_col_width_to_px(chars)}`（**像素**：`chars*7+5`） |
| `ws.row_dimensions[r].height`（**磅**） | `sheets[id].rowData[r0] = {"h": _excel_row_height_to_px(points)}`（**像素**：`points*4/3`） |
| `ws.sheet_state == "hidden"` | `sheets[id].hidden = 1` |
| 隐藏行/列（`dim.hidden`） | `rowData[r0]` / `columnData[c0]` 加 `hd = 1`（`BooleanNumber`，**`1 = 隐藏`**；不要用 `CommonHideTypes` 的 ON=0/OFF=1 反语义） |
| `font.color` / `fill.fgColor` 为 **theme/indexed + tint** | 解析为 `rgb`：`{"cl"/"bg": {"rgb": "#RRGGBB"}}`。Univer 的 `IColorStyle` 没有 `tint` 字段，必须在这里吃掉 tint；且 **Excel 的 theme 属性索引与 Univer 的 `ThemeColorType` 方向相反**（Excel `0→lt1`、`1→dk1`，是奇偶交换），直接透传会黑白颠倒。解析失败返回 `None`，按"无颜色"降级 |
| `ws.freeze_panes` | `sheets[id].freeze = {"xSplit", "ySplit", "startRow", "startColumn"}`（0 基；无冻结时为空对象） |
| 有样式无值的单元格 | 也产出 `cellData` entry，但**仅限可见样式**（边框 / 填充 / 非 General 数字格式 / 非默认对齐）；纯空白（只挂默认字体）不产出，以免写入数万个无用格 |
| `rowCount` / `columnCount` | `max(有值范围, ws.max_row/ws.max_column, MIN_ROW_COUNT/MIN_COL_COUNT)`，保住模板预留行；`columnData`/`rowData` 中越界的列/行裁剪掉 |
| sheet 顺序 | `sheetOrder = [...]`（按模板 `sheetnames`） |

> ⚠️ 字段名以**实际安装版本的类型定义**为准。Task 2（spike）与 Task 3 负责锁定 schema，不靠猜测。

### 6.3 接口

```
GET /api/agent/sessions/{session_id}/preview
  → 200 {
      "snapshot": { ...IWorkbookData... },
      "editable": {"表三甲": {"9": ["B","C","D","E","F","G"]}, ...},   // P0 为空对象
      "coord_map": {},                                                 // P0 为空对象，P1 填充
      "generated_at": "2026-09-12T00:00:00+08:00"
    }
  → 404 会话不存在 / 无预算数据
```

P1 追加：

```
POST /api/agent/sessions/{session_id}/preview/save
  ← { "changes": [{"sheet":"表三甲","row":9,"col":4,"value":3.5}] }
  → 白名单校验 → 回写 DB → 重新 build → 返回新的 {snapshot, ...}
  → 400 { "rejected": [...] } 若含越权坐标
```

---

## 7. 关键决策与理由

| 决策 | 理由 |
|---|---|
| **必须共用 `build_budget_workbook()`** | "预览的和下载的不一致"是这类功能最典型的事故。单一真源是架构底线 |
| 独立路由 `/agent/:sessionId/workbook`，不用 Modal | Univer 是 canvas 渲染，Modal/Drawer 的展开动画会触发反复 resize，导致画布拉伸/模糊 |
| 返回 `/agent/:sessionId/budget` 时自动刷新 | 该页重新挂载，5 个 `Editable*Table` 按现有逻辑重新 `load()`，**无需额外写刷新代码** |
| 数据区可编辑 + 坐标回写 DB（P1） | 保持 DB 单真源。替代方案（另存 xlsx / 放弃单真源）会让预算表脱离可追溯性，并废掉 `quota_budget_edit` 那套 agent 工具 |
| P1 禁止插行/删行 | `coord_map` 按行号索引，插删行会让映射失效；P2 再按行内容重匹配 |
| 锁定靠"视觉提示 + 提交校验" | ⚠️ **2026-09-14 更正**：原写"OSS 没有 range protection"**不准确** —— API 实际存在（`f-range.d.ts:1700 getRangePermission()`、`facade/permission/f-range-permission.d.ts` 的 `protect()/isProtected()`）。但仍**不采用**，理由：① 其强制力挂在 authz 链上，而 OSS 唯一实现 `AuthzIoLocalService` 的 docstring 明写 "Do not use the mock implementation in a production environment as it is a minimal version"；② 要保护的是白名单的**补集**（几乎整表），规则查表开销大；③ 若它拦 mutation 会**冻住公式重算**。故仍走「视觉提示 + 双端校验」 |
| 14 张表的切换用 Univer 自带标签栏 | 与 Excel 行为一致，零自研成本；只需隐藏"新建/删除工作表"按钮 |
| 用 pnpm 装依赖 | `node_modules/.pnpm/` 证明项目用 pnpm；用 npm 会造成 lockfile 冲突 |
| 只引入 `preset-sheets-core` | `preset-sheets-advanced` 可能引入 Pro 依赖，需实测裁剪 |

---

## 8. 风险与缓解

| 风险 | 影响 | 缓解 |
|---|---|---|
| **Univer 公式引擎不支持 Excel 定义名称** | 参数表/表二/表五 的跨表引用可能显示错误或 0 | Task 4 用真实模板验证，产出「公式丢失清单」；必要时对特定单元格改渲染计算值 |
| **样式还原度不足** | openpyxl 读不全条件格式/部分 numFmt，Univer 里与 Excel 不一致 | Task 4 产出「样式丢失清单」，作为 P1 是否追加映射的依据 |
| **Univer 在 Vite 8（rolldown）+ React 19 下能否构建** | 方案地基 | **前置为 Task 2 spike**，用手搓 trivial snapshot 验证，成本极低、结论决定性 |
| `preset-sheets-advanced` 引入 Pro 依赖 | 授权风险 | 只用 `preset-sheets-core`；装完 grep 依赖树确认无 `-pro` |
| 首屏体积 | `/agent` 首屏变慢 | Univer 走 `React.lazy` 动态导入，仅在进入 workbook 页时加载 |
| 坐标漂移（P1） | 回写错行 | `coord_map` 与 writer 同源生成（写一行、记一行）；P1 禁插删行 |
| 快照体积 | 14 sheet，参数表 367 行、信息填写表 411 行 | 实测；必要时对空行稀疏化 |
| XSS | — | 用 Univer canvas 渲染，**不使用** `dangerouslySetInnerHTML`，此风险天然规避。改为校验回写值的类型与长度 |

---

## 9. 偏离记录

**偏离 `using-git-worktrees` 技能：不创建 git worktree，改用专用分支 `feat/excel-online-preview`。**

理由：`using-git-worktrees` 假设 git 根目录即项目根目录。实测本仓库：

```
git rev-parse --show-toplevel  →  /home/clawhelper/telechat-latest
git rev-parse --show-prefix    →  quota/
```

`quota/` 只是 `telechat-latest` 的子目录，创建 worktree 会检出整个仓库（含 `docs/contest/`、`.codebuddy/` 及其他无关内容），隔离收益被大幅稀释且多占一份全仓副本。

隔离目标（不污染主线、可独立回滚）通过专用分支达成，等效且成本更低。

---

## 10. 实施阶段

| 阶段 | 内容 | 依赖 |
|---|---|---|
| **P0** | 只读预览：抽 builder + Univer spike + snapshot 转换器 + `/preview` + 新页面 + 按钮 | 无 |
| **P1** | 数据区可编辑：`coord_map` + `/preview/save` + 白名单校验 + 回写 DB | P0 的「样式/公式丢失清单」结果 |
| **P2** | 插行/删行：`coord_map` 动态重算 | P1 稳定运行 |

本 spec 的 plan 覆盖 **P0**。P1/P2 在 P0 验收后另行出 plan。
