# 设计图纸辅助生成智能体（design-agent）

> 方案见 `../docs/设计图纸辅助生成智能体-开发方案-v1.md`。
> 当前进度：**P0 模板清洗（手修定稿）** → **P1 解析/事实/文件中心** → **P2 ChangeSet + Excel 写回 + 新图纸** → **P3 图纸格式 + 视觉交叉校验** → **P4 校验 / Diff / 溯源 / 在线编辑 / 试点验收** → **P5 性能修复 + Univer 在线编辑** → **P6 智能体编排（自然语言→ops→新图纸）** → **P7 右侧可折叠设计助手对话窗（多轮会话 / 附件上传解析 / @ 引用文件）已完成**。

## 目录

```
design-agent/
├── docs 方案（上级目录 docs/设计图纸辅助生成智能体-开发方案-v1.md）
├── fixtures/
│   ├── source_20261202.xlsx                参考成品图纸（惠州 20261202，7.2MB）
│   └── inputs/                             真实输入样例（四期方案 PPTX、查勘表、工勘登记表）
├── templates/
│   ├── design_template_clean_v2.xlsx       ✅ 当前正式模板（用户 2026-12-21 手修定稿：端口表图例/列宽等）
│   ├── design_template_clean_v2_manual_20261221.xlsx  手修版备份
│   ├── design_template_clean.xlsx          P0 第 1 版旧文件（已被占用锁住，作废可删）
│   └── template_manifest.yaml              模板语义清单（表头/公式列/清洗规则/rack_grid 说明）
├── scripts/                                P0 清洗/校验/黄金回归（见下）
├── tests/test_p0_template.py               P0 门禁（写到 reports/test_out/，不覆盖正式模板）
├── backend/                                ✅ P1 后端（FastAPI + SQLite）
│   ├── app/
│   │   ├── main.py                         入口 create_app()，端口 8010
│   │   ├── config.py / db.py / schemas.py
│   │   ├── api/projects.py, api/files.py   项目/文件/解析/预览/事实 API
│   │   ├── services/parsers.py             xlsx/xls/docx/pptx/pdf → 带定位文本块
│   │   ├── services/facts.py               规则版事实抽取（项目/机房/需求/表格行）
│   │   ├── services/drawing_extract.py     参考图纸 xlsx → 设备规格/清单/机柜/机位/线缆/耗材
│   │   ├── services/ingest.py              入库解析编排
│   │   └── static/index.html               P1 输入文件中心页面（vanilla JS）
│   ├── tests/test_p1.py                    8 条测试
│   ├── requirements.txt
│   └── data/                               默认数据目录（WSL/Linux 用；Windows 访问 UNC 时自动回退到 %LOCALAPPDATA%\design-agent-data）
└── reports/                                审计/清洗/校验/黄金回归报告与测试输出
```

## P1 启动

```bash
cd design-agent/backend
python3 -m pip install -r requirements.txt
python3 -m uvicorn app.main:app --host 127.0.0.1 --port 8010
# 打开 http://127.0.0.1:8010/  （输入文件中心：建项目 → 上传 → 解析 → 预览文本块/事实/证据定位）
```

API：
- `POST /api/projects`、`GET /api/projects`、`GET /api/projects/{id}`、`GET /api/projects/{id}/facts/summary`
- `POST /api/projects/{id}/files`（多文件上传）、`GET /api/projects/{id}/files`、`GET /api/files/{id}`
- `POST /api/files/{id}/parse`、`POST /api/projects/{id}/parse?force=`
- `GET /api/files/{id}/preview`（文本块 + 事实）、`GET /api/files/{id}/download`、`DELETE /api/files/{id}`
- `GET /api/projects/{id}/facts?category=&file_id=`
- `GET /docs` Swagger

P1 实测（真实样例）：
- `四期方案_20261012.pptx`：47 页 → 392 文本块 / 48 条事实（40 条需求、7 机房、1 项目）
- `机房查勘表_惠州_20261118.xlsx`：34 块 / 18 条事实
- `机房工勘登记表_20261110.xlsx`：67 块 / 51 条事实（隐藏 sheet 已跳过）
- 参考图纸 `source_20261202.xlsx`：211 块 / 265 条事实（设备规格 4、设备清单 4、机柜设备 26、设备索引 26、机位 30、线缆 24、耗材 6 …）
- 解析自动跳过隐藏 sheet / 隐藏行 / 隐藏列；vsd/vsdx/dwg/dxf/png 等登记为 `pending_p3`，不报错。

## P0 运行与校验（模板口径）

> 注意：`clean_template.py` 会按规则重新生成模板，**不要直接输出覆盖 `templates/design_template_clean_v2.xlsx`**（它是用户手修定稿版）；重现请输出到其它文件名。

```bash
python3 design-agent/scripts/clean_template.py --src design-agent/fixtures/source_20261202.xlsx \
  --out-xlsx design-agent/reports/test_out/regen.xlsx \
  --out-manifest design-agent/reports/test_out/regen_manifest.yaml \
  --report design-agent/reports/test_out/regen_report.json

python3 design-agent/scripts/verify_template.py --src design-agent/fixtures/source_20261202.xlsx \
  --template design-agent/templates/design_template_clean_v2.xlsx \
  --manifest design-agent/templates/template_manifest.yaml \
  --report design-agent/reports/verify_report.json

python3 design-agent/scripts/golden_roundtrip.py --src design-agent/fixtures/source_20261202.xlsx \
  --template design-agent/templates/design_template_clean_v2.xlsx \
  --out-xlsx design-agent/reports/golden_roundtrip.xlsx \
  --report design-agent/reports/golden_roundtrip_report.json

python3 -m unittest discover -s design-agent/tests -v      # P0
cd design-agent/backend && python3 -m pytest tests/test_p1.py -q   # P1
```

P0 清洗口径：
- 保留全部原始合并结构；仅机柜正视图设备跨 U 合并拆开并补齐四周边框（U 数大时生成端再合并）；
- 清项目数据 / 黄色绿色高亮底色 / 58 条 duplicateValues 条件格式 / 512 个历史定义名 / 3 张项目图；
- 保留 1,368 条公式（引用表 54 + 布线表 394 + 耗材表 565 + 机柜正视图 26 + 风冷舱功耗表 143 + IPS 30 + EU 56 + 抗D 100），其中 186 条原 `#REF!` 修复为查引用表；
- 用户手修版新增：带内管理端口表图例（H70 `图例：`、I71 `原有端口`、I73 `本期占用`、H73 黄底、周边边框）、机柜正视图 X/Y 列宽 13、裁剪功耗表 K/L 与引用表 G 空列。

## P2 变更集与写回引擎

模块：
- `backend/app/services/design_plan.py`：`DesignPlan`（设备规格/设备清单/功耗/引用/机柜设备/机位/端口/布线/耗材/变更日志）+ `plan_from_facts()`（从 P1 图纸事实重建基线）+ `apply_ops()`（应用变更原语）
- `backend/app/services/workbook_writer.py`：`render_drawing()` 把计划写回正式模板 xlsx，确定性、不调用 LLM 改单元格
- `backend/app/api/changesets.py`：`POST /api/projects/{id}/changesets`、`GET /api/projects/{id}/changesets`、`GET /api/changesets/{id}`、`POST /api/changesets/{id}/apply`、`GET /api/changesets/{id}/download`

ChangeSet op 类型（两种写法都支持：`{"op":"...","device":{...}}` 或 `{"op":"...","name":...}`）：
- `add_device`（设备名/型号/厂家/数量/U 高/机柜/起始 U → 同步设备清单+规格+功耗表+引用表+机柜正视图）
- `update_device`、`remove_device`、`move_device_slot`、`update_power`
- `add_port`（单条 `port` 或 `ports` 数组 → 带内管理端口表按本端设备合并）
- `add_link`（`link` / `links` → 布线表，重建 A/E/F/G/P..Z 公式并统一耗材表 SUMIFS 范围到 5..max(末行,40)）
- `add_material`（追加耗材表尾部）、`annotate`

写回口径：
- 每表保留表头样式/列宽/边框；正文按语义重建；原项目正文合并区按新数据重新合并（功耗表机柜列合并 A、引用表机架列合并 A、机柜正视图设备跨 U 合并、端口表本端设备合并 A、布线表表头合并保留）
- 机柜正视图：引用表补 G 辅助列（机架号），正视图设备名写空白安全数组公式 `INDEX(_xlfn._xlws.FILTER(引用表!$E:$E,引用表!$G:$G=机架),序号)`，按图例填状态底色（新增红/改配黄/搬迁橙/相关斜纹）
- 修改情况（隐藏）自动写变更日志；改动行备注写 `【新增/调整】依据：{引用文件/证据}`；表尾写 `未修改部分沿用输入参考文件：{...}`
- 实测：惠州项目基线 4 设备/26 机柜设备/30 机位/24 线缆 + 新增 2 端口/2 布线、2 新增设备案例均可生成可打开 xlsx（3.6MB）
- 测试：`tests/test_p2.py` 3 passed；P2.1 补：带内管理端口表基线抽取（46 条端口事实）、机位伪记录剔除（rack_slot=26）、端口表底部手工图例保留、产出图纸在线只读预览 API `GET /api/changesets/{cid}/workbook?sheet=` + 页面「预览」按钮（网格/合并/公式/底色）
- P2.1 实测：惠州基线重建输出 4 机架/26 机位/47 端口(2 block)/25 布线（46+1 新增端口、24+1 新增布线），3.6MB xlsx，全部公式列重建，图例保留

## P3 图纸格式与视觉

模块：
- `backend/app/services/visio_extract.py`：`.vsdx/.vsdm` 原生 OPC/XML 解析（pages/shapes/Text/Connects→节点与连线）；`.vsd` 通过本机 Visio COM 无界面另存为 `.vsdm` 包（`OpenEx` flags 隐藏/只读/禁宏）再解析；缓存转换包；提取缩略图
- `backend/app/services/cad_extract.py`：DXF 用 `ezdxf` 抽图层/实体计数/TEXT/MTEXT/INSERT 块与属性；DWG 解析版本头 AC10xx、提取内嵌 PNG 缩略图，若配置 `DESIGN_AGENT_DWG_CONVERTER`（`{in}`/`{out}` 占位或 `<cmd> <in> <out>`）则转 DXF 继续解析，否则状态 `pending_conversion`
- `backend/app/services/vision.py`：OpenAI 兼容 VLM 识图（环境变量 `VISION_API_KEY`/`VISION_BASE_URL`/`VISION_MODEL`，未配置返回 `not_configured` 不报错）+ `cross_validate()` 矢量拓扑 vs 视觉结果逐节点/边交叉比对，输出一致率与冲突清单
- API：`GET /api/files/{id}/thumbnail`、`POST /api/files/{id}/vision`、`PATCH /api/facts/{id}`（confirmed/rejected）；`GET /api/files/{id}/preview` 增加 `topology` / `vision_analysis` / `preview_url`
- 事实新增类别：`topology_node`（置信度 0.9）、`topology_edge`（0.85）、`cad_text`（0.8）、`drawing_meta`
- 页面：文件预览抽屉显示图纸缩略图、Visio 拓扑节点/连线（带 page/shape/connect 定位）、「VLM 识图并交叉校验」按钮、事实「确认/忽略」按钮；状态新增 `pending_conversion`

测试与实测：
- `tests/test_p3.py` 5 passed：合成 vsdx、交叉校验冲突、DXF/DWG、本机 Visio 真实 .vsd 转换、P3 API 全流程
- 全部后端测试 `pytest tests/test_p1.py tests/test_p2.py tests/test_p3.py` → **16 passed**
- 线上实测：`三期网络图_20211130.vsd` → Visio 转 vsdm → 3 页 / 173 节点 / 70 连线，246 blocks / 244 facts（5.9s），缩略图可取；`平面布置图_20190613.dwg` → AC1027、提取缩略图、状态 pending_conversion（待配置转换器）；`平面图_示例.dxf` → 4 blocks / 5 facts

已知边界：
- DWG 实体/文字解析依赖外部 DWG→DXF 转换器（本机未装 ODA；ZWCAD 存在但未强行驱动 GUI）；当前可提版本+缩略图
- VLM 识图需配置视觉模型环境变量，未配置时只走矢量解析；交叉校验接口已就绪
- Visio `.vsd` 转换仅 Windows + 本机 Visio 可用，首次转换约 5s，之后走缓存


## P4 校验 / 差异 / 溯源 / 在线编辑 / 试点

模块：
- `backend/app/services/validator.py`：计划级 11 项（1-47U 边界、同柜机位重叠、4 块正视图限制、机位↔功耗表设备、设备汇总重复、端口重复、端口对端完整性、布线字段/数量、布线端点可追溯、耗材、机柜设备） + 图纸级 9 项（16 表齐全、`#REF!` 扫描、引用表 E/F/G、布线表公式列、耗材表 565 公式与 SUMIFS 范围、机柜正视图机架号/数组公式、端口表行数与分块合并、修改情况日志与沿用声明）；统一 `{ok, summary, errors, warnings, checks}`
- `backend/app/services/diff.py`：基线计划 vs 当前计划语义 Diff（device_summary / rack_device / rack_slot / port / link / material / change_log；新增/删除/修改字段明细与依据 citations；日志不混入语义新增数）
- `backend/app/services/provenance.py`：写回报告行级 provenance → 单元格溯源（`entries_for_cell`）、改动标记（`build_marks`，新增/改配/搬迁/已编辑）、按表溯源汇总（`summarize_provenance`）
- `backend/app/services/workbook_writer.py`：写回时同步记录行级溯源 `write_report["provenance"]`（设备规格/清单、功耗表、引用表、机柜正视图机位、端口表、布线表、耗材表）；`apply` 自动跑全量校验并把 `validation_summary`/`diff_summary` 写入报告
- `backend/app/api/changesets.py` 新增接口：
  - `GET /api/changesets/{id}/diff`、`GET /api/changesets/{id}/validation`、`GET /api/changesets/{id}/provenance?sheet=`
  - `GET /api/changesets/{id}/cell?sheet=&coord=`（当前值/公式/合并区/行溯源/该格编辑历史/标记）
  - `POST /api/changesets/{id}/cells`（在线编辑：值/公式/清空；公式默认保护需 `allow_formula=true`；合并从属格拒绝；保存前自动备份到 `outputs/.../revisions/`；保存后写 `cell_edits` 并校验）
  - `GET /api/changesets/{id}/edits`、`POST /api/changesets/{id}/edits/{edit_id}/revert`（撤销，当前值已被后续修改时返回 409）
  - `GET /api/changesets/{id}/workbook` 增加 `marks`（变更/编辑单元格标记）与 `edits_count`
- DB：新增 `cell_edits` 表（old/new value/formula、is_array、note、editor、revision_file、created_at）；`change_sets` 补 `include_baseline` / `updated_at`（`Database._init` 自动 `ALTER TABLE` 迁移老库）
- 前端 `static/index.html` 升级：项目页「输入文件 / 图纸工作台」双标签；变更集卡片（在线编辑/预览、差异、校验、下载、草稿生成）；全屏在线编辑器（表签切换、合并渲染、改动描边、单元格溯源/编辑/公式解锁/历史/撤销、变更差异面板、校验面板、溯源总览、下载、跳回输入文件）

测试与试点：
- `backend/tests/test_p4.py` 4 passed（校验/Diff/溯源单测、试点方案计划校验、API 全流程、LibreOffice 重算服务最小用例）
- 回归：`pytest tests/test_p1.py tests/test_p2.py tests/test_p3.py` → 16 passed（安装 LibreOffice 之前）；`pytest tests/test_p2.py tests/test_p4.py` → **7 passed**（新版写回样式 + 重算服务测试）
- 浏览器冒烟（Playwright + 本机 Edge）：工作台 → 差异面板（新增 14）→ 校验面板（整体通过）→ 在线编辑 → 点击新增机位看溯源/公式保护 → 溯源总览 → 旧演示项目在线保存并撤销成功；截图 `reports/pilot/ui_editor.png`
- **试点脚本** `scripts/pilot_run.py`（真实输入 6 份：方案 PPTX / 查勘表 / 工勘表 / Visio 网络图 vsd / DWG / 参考图纸 xlsx）：
  - 解析 19.0 秒，项目事实 671 条（PPTX 48、查勘表 18、工勘表 51、Visio 244 含 3 页/173 节点/70 连线、DWG 3 待转换、参考图纸 307）
  - 试点变更 8 项 ops（2 台存储节点 4-15 U31/U37 + 1 台管理交换机 5-2 U3 + 2 端口 + 2 布线 + 耗材标签 ×6），写回 15.4 秒产出 3.6MB 新图纸
  - **校验 20/20 通过**；语义 Diff **新增 14 项**（设备汇总 3 / 机柜设备 3 / 机位 3 / 端口 2 / 布线 2 / 耗材 1，另 8 条变更日志）
  - 在线编辑 `设备清单!G6` 补充扩容配置要求（备份版本 + 校验通过）；对 `引用表!E3` 未解锁公式写入返回 400；编辑后校验仍通过，Diff/溯源/历史计数一致
  - 产出：`reports/pilot/pilot_output.xlsx`、`reports/pilot/pilot_recalc.xlsx`（LibreOffice 重算副本）、`reports/pilot/试点验收报告.md`、`reports/pilot/pilot_report.json`、`reports/pilot/ui_editor.png`
  - 线上试点项目：`惠州四期扩容试点（P4验收）`（ID `c1a26ce1c67c4932`，变更集 `3a69b45b5a504581`）


## LibreOffice headless 重算（2026-12-21 补装并接入）

- 安装：官方 MSI **LibreOffice 26.8.3.1**（SHA256 `0e6918c2…5bf94` 与 winget 清单一致），当前会话无管理员权限，使用 `msiexec /a` 在用户目录部署到 `C:\Users\linzy\AppData\Local\Programs\LibreOffice`（已加入用户级 PATH；用户环境变量 `DESIGN_AGENT_SOFFICE` 指向 `program\soffice.com`）。未注册系统级程序关联；命令行/后端均可直接调用。
- 服务 `backend/app/services/lo_recalc.py`：
  - `find_soffice()`：环境变量 `DESIGN_AGENT_SOFFICE` / `LIBREOFFICE_PATH` → PATH → 用户目录 → Program Files
  - `recalc_workbook(src, out_path)`：复制到临时目录，`soffice.com --headless --convert-to xlsx` + 独立临时 `UserInstallation`，生成重算副本（**不改原始产出**）
  - `summarize_recalc(path)`：扫描公式数/已算出/空值 + 关键单元格样例 + 分表统计
- API：
  - `GET /api/system/libreoffice` → `{available, soffice, version, role}`
  - `POST /api/changesets/{cid}/recalc` → 生成 `outputs/.../recalc/<name>.recalc.xlsx`，返回耗时、公式统计、样例、`download_url`
  - `GET /api/changesets/{cid}/recalc/download` → 下载重算副本
- 前端：在线编辑器顶部新增「LibreOffice 重算」按钮，面板展示耗时/公式/已算出值/样例/各表统计并可直接下载重算副本。
- 顺带修复的隐蔽问题：模板继承自源文件的 **Normal（常规）命名样式绑定了日期数字格式**（`[$-F800]dddd…`），导致未显式设置格式的单元格在 Excel/WPS/LibreOffice 中可能显示成 1900 年日期。`workbook_writer.py` 现在加载模板后把 `_named_styles[0]` 改回 `General`，并把布线表每个数据行 A..Z 数字格式显式设为 `General`。
- 实测（最终试点 `pilot_output.xlsx` → `pilot_recalc.xlsx`）：耗时 14.3 秒，扫描公式 **1370** 个，已算出非空值 **1187** 个，空值 183 个；重算副本 156 KB。数值核对：布线表 V5=10.2、W5=8、X5=2.3、Y5=20.5、Z5=25；耗材表 E141=26（管理网线）、E142=58（线缆标签）、E145=115（扎带）、E147=57.2（水晶头）、E149=6（新增标签）；机柜正视图 K19=分布式存储节点服务器-17 / 华为 C36E。


## P5 性能修复 + Univer 在线编辑（2026-12-21）

### 根因（实测）
- **后端每次请求都重新打开 3.6MB 工作簿**：`/workbook` 5.3~5.5s、`/cell` 5.27s、`/validation` 5.5s。`openpyxl.load_workbook` 每次都要解析模板隐藏表 `EU`（16,157 列 ×84 行 = **1,291,840 个实例单元格**），旧版切表/点格/校验/保存后刷新都各自读盘一次 → 表现为"点个工作表半天没响应"。
- **前端旧版是手写 `<table>`**：每次切表/改格都全量重建 150×26 个 DOM 节点并把公式当文本显示；quota 是 React + Univer 0.25.1 canvas 渲染 + 服务端快照，选择/编辑/按钮全部本地先行，所以版式与流畅度差别明显。

### 修复
- `backend/app/services/workbook_store.py`（新增）：进程内 LRU 缓存「已打开的 openpyxl Workbook + 预览网格 + 校验结果 + Univer 快照」；所有读写走同一把可重入锁；编辑保存复用同一个 Workbook 写盘（`commit_saved` 刷新指纹并只清派生缓存），外部改文件时按 mtime/size 自动重载。
- `api/changesets.py`：`apply` 渲染后预热缓存并校验；`/workbook`、`/cell`、`/validation`、编辑/撤销全部走缓存，不再 `load_workbook`；`validator.py` 支持传入缓存 wb。
- **实测对比**（8010 真实试点数据）：

| 接口 | 修复前 | 修复后（冷首次） | 修复后（热命中） |
|---|---:|---:|---:|
| `GET /workbook?sheet=设备清单` | 5.46s | 6.39s（含加载） | **8~15ms** |
| `GET /workbook?sheet=机柜正视图` 等 | 5.3s | - | **8~15ms** |
| `GET /cell?sheet=设备清单&coord=G6` | 5.27s | 4.7ms（已缓存） | **4~5ms** |
| `GET /validation` | 5.51s | 63ms | **6.7ms** |
| `GET /univer-snapshot` | - | 5.47s（含加载） | **0.04s**（313KB） |

- **Univer 在线编辑页**（与 quota 同版本、同套 OSS 包，无 pro 包）：
  - `design-agent/frontend/`：React 19 + Vite 8 + `@univerjs/core@0.25.1` + `@univerjs/preset-sheets-core@0.25.1`；`src/univer.js` 移植 quota 的 `setup.js` 手写 createUniver；`src/App.jsx` 为 Univer 表格 + 右侧溯源面板（顶部返回/标题/引擎标记、工具栏保存/放弃/下载/差异/校验/溯源/LibreOffice重算）。
  - 构建产物：`backend/app/static/editor/`（Vite `base=/static/editor/`），页面 `GET /editor?cid=<changeset>&project=<project>`；工作台按钮「在线编辑 (Univer)」跳转，编辑页「← 返回图纸工作台」回 `/?project=...&view=workbench`。
  - 后端 `services/xlsx_to_univer.py`（移植 quota 转换器并适配）：数组公式取 `.text`；跳过 1,291,840 格的隐藏表 `EU`（其余 15 张表进入快照，数据仍在 xlsx 原表）；去掉 openpyxl 的 `_xlfn.` / `_xlfn._xlws.` 前缀，使 Univer 能正确计算 `XLOOKUP` / `FILTER`（否则布线表/机柜正视图/耗材表会显示 `#NAME?` 或 0）。
  - `GET /api/changesets/{id}/univer-snapshot` 返回 Univer `IWorkbookData` + `skipped_sheets`；缓存失效后重建 0.13s。
  - `POST /api/changesets/{id}/cells/batch`：Univer 本地编辑的脏格一次提交，后端一次备份、一次保存、一次校验；公式单元格默认只读（`BeforeCommandExecute` 前端拦截 + 后端整批拒绝 `allow_formula=false`）。
  - 右侧面板：点击/选中单元格调用 `/cell`（缓存 5ms）显示当前值、写回溯源（依据/kind/行号）、在线编辑历史与「撤销此编辑」；变更差异/校验/溯源总览/LibreOffice 重算沿用原接口，弹层展示。
  - 实测：工作台 → Univer 页面就绪约 1.1s；默认打开「设备清单」；`机柜正视图` 红底新增设备与 `FILTER` 设备名正常、`布线表` `XLOOKUP`/距离长度正常、`耗材表` `SUMIFS` 数量正常；Playwright 实测公式拦截 toast、修改 `设备清单!G4` → 保存成功落盘 → 右侧撤销恢复，全程无 console 错误。
  - 截图：`reports/pilot/ui_univer_editor.png`（设备清单 G6 溯源+历史）、`reports/pilot/ui_univer_rack.png`（机柜正视图）。
  - 构建注意：Git Bash 在 UNC cwd 下运行 npm 会挂起，需把 `design-agent/frontend/` 复制到 Windows 本地临时目录后 `npm install && npm run build`，再把 `dist/` 同步回 `backend/app/static/editor/`。`?debug=1` 可暴露 `window.__univerAPI` 供本地自动化冒烟（仅调试用）。


## P6 智能体编排：自然语言 → 结构化变更 → 新图纸（2026-12-21）

### 模型与配置
- 复用 quota 根目录 `.env` 的 `OPENAI_API_KEY` / `OPENAI_BASE_URL`（无需重复配置）；模型用最新的 **MiniMax-M4**（`DESIGN_AGENT_LLM_MODEL` 可覆盖，默认 `MiniMax-M4`）。
- 注意：shell 里可能注入占位 `OPENAI_BASE_URL=http://localhost:4446/v1`，`services/llm.py` 的优先级为「quota/.env ← design-agent/.env ← 只有 `DESIGN_AGENT_*` 才以进程环境为准」，避免被环境占位值劫持。
- MiniMax-M4 默认把大量 token 花在思考上（首测 9000 token 全耗在推理、112s 无正文）；已默认带 `reasoning_effort=low`（`DESIGN_AGENT_LLM_REASONING_EFFORT` 可调 medium/high），规划稳定在 **11-20 秒**。
- 视觉复用同一配置（默认 `MiniMax-M4` 支持 `image_url`）。

### 模块
- `backend/app/services/llm.py`：OpenAI 兼容客户端 `chat/chat_json/vision_chat`、`extract_json_object`（去 `<think>`、剥代码块、括号配平）、`llm_info()`。
- `backend/app/services/project_context.py`：多源事实归一 → 项目事实模型（输入文件、需求/查勘要点、机柜占用与**空闲 U 段**、设备目录（含从机柜设备反推的高度）、端口表本端设备与已用端口、布线/耗材命名习惯、Visio 拓扑摘要、DWG 视觉摘要、基线冲突）+ 精简中文上下文（约 8.5k 字符）。
- `backend/app/services/planner.py`：系统提示约束输出 `{reply, assumptions, questions, ops}`；解析/规范化；`normalize_ops` 把模型给出的设备名对齐基线（端口本端名 → 端口表本端设备全名；链路起止设备 → 引用表设备名，避免端口表拆块与 `XLOOKUP` 取不到机架号）；`evaluate_ops` 预演应用 + 校验器 + 紧凑 Diff + citation 校验；JSON 不合法或 ops 应用/校验出错时**自动修复 1 轮**。
- `backend/app/api/assistant.py`：
  - `GET /api/system/llm`、`GET /api/projects/{id}/assistant/context`（调试上下文/事实模型，不调模型）
  - `POST /api/projects/{id}/assistant/plan`：只出建议 + 预演校验，**不创建变更集、不写文件**
  - `POST /api/projects/{id}/assistant/run`：可传入用户确认过的 `ops`（直接复用、不再调模型，保证所见即所得），否则重新规划；`auto_apply=true` 时创建变更集并确定性写回模板
- `backend/app/services/provenance.py` `group_by_citation()` + `/api/changesets/{id}/provenance` 返回 `by_file`：按输入文件反查影响的工作表/行数/变更行（修复了写回引擎 `add_prov` 只截取首个「；」前引用的 bug，多文件引用现在都能分组）。
- `backend/app/services/ingest.py`：**DWG 自动视觉摘要**——不装 ODA、不驱动 CAD COM，直接取 DWG 内嵌 PNG 缩略图 + MiniMax-M4 识图（约 4-6 秒），写入 `vision_summary` 事实；高清/实体级解析仍可配置 `DESIGN_AGENT_DWG_CONVERTER`（关自动可设 `DESIGN_AGENT_AUTO_VISION=0`）。
- 前端（P7 起已升级为右侧可折叠对话窗，见下节 P7）：
  - 图纸工作台原「**AI 设计助手**」卡片：输入自然语言 → 生成建议（回复/假设/待确认问题/将影响的变更分组/预演校验/结构化 ops JSON）→「确认并生成图纸」→ 自动创建变更集并跳转 Univer 编辑器。
  - Univer 编辑器工具栏新增「**AI 助手**」：弹层内同样可规划、预演、确认（生成新变更集后跳转到新编辑器）；「溯源总览」增加「按输入文件反查」表。

### 测试与验收
- `backend/tests/test_p6.py` **8 passed**：事实模型/上下文、假模型规划（合法 JSON / 越界机位与坏 JSON 修复 / 引用告警 / 纯问答）、`extract_json_object`、助手 plan/run API 全链路（真实解析参考图纸 → plan 不落库 → run 复用 ops → 生成 20/20 通过 → by_file 溯源）、`group_by_citation`、视觉摘要解析。
- 真实试点脚本 `scripts/p6_pilot.py`（新建项目 `惠州四期扩容AI助手试点（P6）`，ID `3b1dc28ce3584485`，7 份真实输入）：
  - 解析 21.4 秒 / 677 条事实（含 Visio 244、参考图纸 307、DWG 视觉 `vision_summary` 1）；上下文 8.5k 字符
  - 自然语言指令 → MiniMax-M4 **11.6 秒**产出 4 项 ops（add_device/add_port/add_link/add_material），预演校验 11/11，全部引用命中真实文件
  - 确认后复用 ops，写回 **15.0 秒**，产出 `reports/pilot6/pilot6_output.xlsx`（3.6MB）；图纸校验 **20/20 通过**；语义 Diff **+6**（设备/机柜设备/机位/端口/布线/耗材各 +1，另 4 条日志）
  - 溯源按文件：`source_20261202.xlsx` 164 行（其中变更 8）、`机房查勘表_惠州_20261118.xlsx` 6 行（变更 6）
  - LibreOffice 重算 11.7 秒：新增布线行 `E=25/G=5-2/I=4-15/V=10.2/Y=20.5/Z=25`；正视图 `K21=分布式存储节点服务器-17\n华为 C36E`；引用表 `E25` 拼装正常
  - 纯问答：ops=0、给出正确的 4-15 空闲 U 段，并主动追问“这台管理交换机指 5-2 还是 5-3”
  - 产出：`reports/pilot6/P6试点验收报告.md`、`pilot6_report.json`、`pilot6_output.xlsx`、`pilot6_recalc.xlsx`、`ui_p6_plan.png`、`ui_p6_editor_ai.png`
- 浏览器冒烟 `reports/test_out/ui_p6_check.py`（Playwright + Edge）：工作台 AI 面板规划（16.7s）→ 确认生成 → 跳 Univer（14.1s）→ 溯源总览按文件反查 → 编辑器内 AI 弹层问答（3.9s）；无 console/page 错误。


## P7 右侧可折叠设计助手对话窗（2026-12-21）

### 交互（主页与 Univer 编辑器两侧都接入，同一项目级会话）
- **可折叠伸缩**：主页 `.layout` 与 Univer 编辑器工作区右侧各有一个「设计助手」侧栏；展开 380px，收起为 46px 竖条（带竖排文字与展开按钮），折叠状态分别记到 `localStorage`（`design_agent_chat_open` / `da_editor_chat_open`），编辑器工具栏「AI 助手」按钮用于切换展开/收起。版式与 quota 预算表右侧对话 Dock 对齐。
- **📎 附件按钮**：聊天窗底部选择文件（xlsx/xls/csv/docx/pdf/pptx/vsd/vsdx/vsdm/dwg/dxf/图片/txt）→ 上传后**同步解析**（`POST /api/projects/{pid}/chat/upload`）→ 抽取事实并写入一条「📎 附件已解析」回执消息；新文件立刻出现在 @ 候选与事实模型里。若上传的是参考图纸（drawing_mode），自动成为最新基线（`assistant._prepare` 按最新解析的参考图纸取基线）。
- **@ 引用已上传文件**：输入框键入 `@` 弹出当前项目文件候选（文件名、类型、解析状态、事实数），选中插入 `@文件名 `；输入框上方 chips 展示已引用文件并可 `×` 移除；发送时前端传 `referenced_file_ids`，后端同时解析文本里的 `@文件名`（全名 / 去扩展名 / 唯一前缀）。被引用文件的内容会抽成「【用户本轮 @ 引用的输入文件】」补充上下文（需求/调查/视觉/拓扑/设备/耗材/CAD 文字，最多 3.6k 字）优先给模型参考，并在助手卡片显示「本轮引用」。
- **多轮对话**：`chat_sessions` / `chat_messages` 落库；发送时带最近 8 条历史（跳过附件回执；上一轮未确认的 ops 以摘要带入，帮助“它/再加一条”等指代）；助手回复渲染回复正文、模型假设、待确认问题、新增/修改统计、预演校验、结构化 ops 折叠查看。
- **确认生成**：建议卡片按钮「确认并生成图纸」→ `POST /api/chat/messages/{mid}/apply`（复用该条 ops、不再调模型，写回模板 + 校验 + 追加回执 + 幂等）；也可直接发「确认 / 生成 / 应用 / 好的」触发快捷路径（不调模型，复用上一条未应用建议的 ops）；生成后卡片与回执提供「打开编辑器 / 下载 xlsx」。
- **状态同步**：确认生成后主页刷新变更集列表与项目统计；编辑器内辅助面板新增「打开新图纸」链接（除当前正在编辑的 changeset）。

### 后端
- DB 新增 `chat_sessions(id, project_id, title, created_at, updated_at)`、`chat_messages(id, session_id, project_id, role, content, meta_json, created_at)`（`db._init` 自动建表，老库无损）。
- 新增 `backend/app/api/chat.py`：
  - `GET /api/projects/{pid}/chat?session_id=` → 会话 id + 全部消息 + 项目文件（@ 候选用）
  - `POST /api/projects/{pid}/chat/upload?session_id=` → 多文件保存 + 逐个 `parse_file_record`（含 DWG 缩略图视觉摘要）+ 追加 `kind=upload` 回执消息
  - `POST /api/projects/{pid}/chat/messages` → 保存用户消息（含解析出的引用文件）→ 20 字摘要作会话标题 → 历史 + @引用上下文 → `planner.plan_changes` → 保存助手消息 `meta={ops, assumptions, questions, diff, plan_validation, preflight_issues, referenced_files, model, elapsed, history_turns, applied:false…}`；模型失败落地 `kind=error` 消息仍返回 200；「确认/生成/…」快捷路径复用上一条 ops
  - `POST /api/chat/messages/{mid}/apply` → 复用 ops 创建并应用变更集，回写消息 `applied/applied_changeset_id/output_name` 并追加 `kind=applied` 回执；重复调用幂等
- `services/planner.plan_changes` 增加 `history`（最近 10 条 user/assistant 作为消息插入 system 之后）与 `extra_context`（@ 引用文件摘要）；系统提示补充「结合历史理解指代 / @文件名 优先参考该文件」。
- `services/project_context.referenced_files_context()`：按 @ 引用的 file_ids 抽取结构化摘要（最多 3600 字符）。
- **坑**：`POST .../chat/messages` 的「确认」快捷路径最初在 `with db.session()` 写事务内直接调用 `_apply_ops()`（内部另开 SQLite 连接写 change_sets）→ `database is locked`；已改为先提交本次事务（记录 pending_confirm）再在事务外执行应用并回写消息。

### 前端
- `backend/app/static/index.html`：原有工作台「AI 设计助手」大卡片移除，改为 `.layout` 内右侧常驻 `<aside id="chatDock">`（三栏：项目列表 / 主区 / 设计助手）；消息渲染、@ 候选、引用 chips、附件上传、折叠、确认按钮、空态建议问题；引用文件名在消息里高亮。
- `frontend/src/AgentChatDock.jsx` + `App.jsx` 改造：Univer 编辑器移除旧 AI 弹层，改为 `.app-body` 右侧 `<AgentChatDock>`（折叠竖条、共享项目会话、附件上传、@ 候选、确认生成、打开新图纸）；重新构建同步 `backend/app/static/editor/`（index-BP6pZOKe.js）。

### 测试与验收
- `backend/tests/test_p7.py` **3 passed**：会话/附件上传解析/@ 引用解析（校验模型消息里含引用文件摘要）/两轮历史/确认生成+幂等/快捷「确认」不调模型/模型失败优雅回执/静态与编辑器产物关键元素。
- 浏览器冒烟 `reports/test_out/ui_p7_check.py`（Playwright + Edge，真实 MiniMax-M4）：
  - 主页右侧对话窗：折叠/展开、`@查勘` 候选列表（表格 · 已解析 · 18 条事实）、选中生成引用 chip、上传 `补充说明_P7.xlsx` 0.2 秒解析并出现在 @ 候选、@ 引用查勘表 + 自然语言需求 → **25.9 秒**返回回复与 3 项 ops 卡片 → 点「确认并生成图纸」**15.6 秒**生成并出现回执 → 点「打开编辑器」进入新图纸
  - Univer 编辑器右侧对话窗：同一会话历史自动加载（含刚才的已生成记录）、折叠/展开、`@方案` 候选与插入正常；加载 3 秒后表格数据正常、无 console/page 错误
- 截图：`reports/pilot7/ui_p7_chat_plan.png`、`ui_p7_chat_applied.png`、`ui_p7_collapsed.png`、`ui_p7_editor_dock.png`、`ui_p7_editor_dock_loaded.png`

## P9 规则内核嵌入（2026-12-24）

- **分类型端口表**：一种网络设备一张表（出口交换机 / 防火墙 / 业务交换机 / 存储交换机 / 带内管理交换机 / 带外管理交换机端口表），旧「带内管理端口表」改名为「带内管理交换机端口表」并保留别名兼容；模板升 v3（`templates/design_template_clean_v3.xlsx`、`template_manifest_v3.yaml`），`services/port_sheets.py` 做类型→表映射，新类型写回时自动克隆。
- **动态机柜正视图**：每行最多 4 块（`B/C/D/E` 等 4 列块），超出自动换行到下一组 49 行行区（标题 + 机架号 + 47U 行），图例固定右上 U/W 列；移除「仅 4 机柜」上限（`workbook_writer` / `validator` / `drawing_extract` 同步）。
- **规则内核**：迁移包 `cad/` + `rulepack/` vendored 到 `backend/app/services/cad_tool/`；`services/rule_engine.py` 把 DesignPlan → 设备清单 xlsx → `cad.pipeline.run()` → `RunResult` → ChangeSet ops（add_device / add_port 分类型表 / add_link，长度由模板 `CEILING(Y,5)` 计算）；复核清单含阻断/告警/待确认/未定位链路/未收录规格。
- **主流程（2026-12-24 定稿）**：用户只上传「设备清单 + 机柜正视图 + 组网文字描述」（如 `运行demo.xlsx`：设备清单 / 机架正视 / 组网描述 / 隐藏机柜测算）→ 系统解析为事实（12 类设备 / 27 机柜设备 / 27 机位 / 组网描述）→ 工作台点「生成设计图纸（自动补齐端口/布线/耗材）」→ 自动按嵌入规则生成分类型端口表（543 行：出口 112 / 防火墙 42 / 业务 112 / 存储 112 / 带内管理 110 / 带外 55）、布线表（124 条）、耗材表（SUMIFS 自动汇总），校验 0 error 并打开在线编辑。`POST /api/projects/{pid}/generate` 为对应一键接口（复用 rulegen + changeset apply）；旧手工 ops 折叠到「高级：手工 ops 变更」。
- **接口**：`POST /api/projects/{pid}/rulegen`（`dry_run` 只预览 / `dry_run=false` 建变更集写回）、`POST /api/projects/{pid}/generate`（自动规则补齐并生成）、`GET /api/changesets/{cid}/rule-trace`、`GET /api/rulepack/*`（summary / libraries / rules / forms / specs / port-profile / modules / media / version）。
- **规则库前端**：`/rules` 只读可视化页（总览 / 规则条文 / 数据模板 / 版本与签字），主页顶栏「规则库」入口。
- **公式链保障**：校验器新增 `wb.link_located`（机架号缺失链路单列，不编值）与 `wb.material_closure`（布线表 → 耗材表 SUMIFS 闭合断言：类型×规格×5m档）；规格名需与耗材表 I 列目录逐字一致。
- **用户特殊要求覆盖层（2026-12-24 补）**：`services/rule_overrides.py` + `rule_overrides` 表 + `GET/POST/DELETE /api/projects/{pid}/rule-overrides`；自然语言（LLM 优先，不可用时确定性句式兜底）→ `override_link / remove_link / add_link / override_port / remove_port` → 预览不落库、确认后项目级生效；rulegen 每次先跑规则默认值再应用覆盖，返回 `overrides_applied`（`rule_value` / `user_value` / `reason`），布线备注写「【规则生成·用户覆盖】…」；删除覆盖即回退规则默认值（覆盖配置走 API / 后续对话窗入口，工作台不再放验证型按钮）。
- **在线编辑器已重新构建**（2026-12-24）：`frontend/` 重新 `npm install && npm run build` 并同步到 `backend/app/static/editor/`（`index-l12pIvFs.js`），标签更新为「分类型端口表」。
- **运行demo 最小输入验证**：`backend/tests/test_p10_ruledemo.py` 1 passed（上传 `fixtures/inputs/运行demo_输入.xlsx` → 解析 fact 12/27/27/1 → `/generate` → 27 台 / 11 网络设备 / 159 链路 / 124 布线 / 543 端口分 6 表 / 0 阻断 / 0 未定位 / 校验 0 error / 产物 543 端口 + 124 布线 + 4 机柜）。
- **测试**：`backend/tests/test_p9_rules.py` 6 passed（模板/别名、规则生成→9 机柜动态正视图→校验闭合、未定位链路清单、规则库接口+端口画像 56、rulegen API 干运行+落库、用户特殊要求覆盖+回退）；LibreOffice 实算验证见 `reports/test_out/rulegen_recalc.xlsx`（XLOOKUP 机架号、CEILING 长度、SUMIFS 耗材均有值）。
- **金标准样例验证脚本** `scripts/verify_rulepack_golden.py`：用迁移包自带 `完整设计表.xlsx + 组网.txt` 跑「内置规则内核 → 桥接 rulegen → ops → v3 模板写回 → 校验 → LibreOffice 重算」，24/24 项通过（29 台 / 13 网络设备 / 164 链路 / 128 布线 / 655 端口分 6 表 112/42/112/224/110/55 / 阻断 2 / 未定位链路 4=已知冲突 存储交换机-3/-4 无机柜号 / 重算 0 错误值），报告 `reports/test_out/golden_verify/验证报告.md`。
- **公式容错**：布线表 G/I 改为 `IFERROR(XLOOKUP(…),"")`、F/E 对空机架号返回空串（避免 #N/A→#VALUE! 级联），未定位链路长度留空并进复核清单，不编值、不报错。

## P10 厂商建模资料并入（2026-12-25）

- **H3C 型号命名与模板归并 v0.2**：136 主机中 85 个有完整端口事实 → 55 个共享端口模板；`scripts/import_modeling_v02.py` 按模板展开并入 `device_spec_library.yaml`（84 个新增，`S6825-54HF` 与既有金标准型号重复跳过）；51 个纯机箱/纯插卡待板卡映射，不入静态库。
- **锐捷交换机硬件建模 v0.2**：30 个固定盒式候选并入 `device_spec_library.yaml`；59 块单板（LPU 34 / MPU 7 / SFU 18，33 块 LPU 含端口组）写入新增 `rulepack/device_board_library.yaml`；22 个机箱/插卡主机需按实配板卡展开，暂留中间模型（151 条机箱↔单板适配边）。
- **型号库现状**：200 个型号（华为 83 / 新华三 87 / 锐捷 30）+ 59 块锐捷单板；规则库页 `/rules` 厂家筛选自动出现「锐捷」，端口画像可直接查看 H3C/Ruijie 型号（如 S6800-54HF = 57 口、RG-S9510-128OC2VS = 132 口）。
- **归档**：原始交付 JSON/YAML 存 `rulepack/modeling/`，汇总 `rulepack/modeling_summary.yaml`；`rulepack/rulepack.yaml` 哈希同步更新，`python -m app.services.cad_tool.cad.rulepack verify --no-source` 通过。

## 已知边界 / 下一步

- 原始产出 xlsx 仍由 openpyxl 写出（保持模板样式/合并口径）；LibreOffice 重算生成独立重算副本；新版 Univer 预览由 Univer 公式引擎实时计算（XLOOKUP/FILTER/SUMIFS 已验证），旧 `/workbook` JSON 接口保留作兼容；保存修改单次写盘仍需 openpyxl 序列化整本 3.6MB 工作簿（约数秒），这是显式保存动作，不影响切表/点击/校验的毫秒级响应。
- 在线编辑是「单格值/公式」在线修改 + 备份 + 撤销 + 校验，未接入 Univer 多人协同/富编辑器；自然语言 → ops 已由 P6 打通（plan 只出建议并预演，确认后复用 ops 走确定性写回）；P7 已有项目级会话持久化与最近 8 条历史的多轮对话，但每轮建议仍独立基于基线生成（未确认 ops 不跨轮累积合并）。
- LibreOffice 为用户级解包部署（非系统级安装/文件关联）；重算副本经 LibreOffice 重写会显著压缩文件体积（3.6MB → 约 157KB），样式可能被归一化，因此仅作为计算副本/校验，不替换原始交付 xlsx。
- DWG 实体转 DXF 仍依赖 `DESIGN_AGENT_DWG_CONVERTER`；P6 起解析时自动用内嵌缩略图 + MiniMax-M4 视觉给出粗粒度描述（实测缩略图分辨率低，文字/机柜号看不清，只作补充上下文）；VLM 配置已复用 quota/.env。
- 机柜正视图按模板 4 个机柜块设计；若新项目超过 4 个机柜，需要扩展模板布局。
- 试点的输入解析中，参考图纸基线为 4 设备汇总/26 机柜设备/26 机位/46 端口/24 布线；新项目新增设备作为独立设备汇总条目列出，不会自动并入「存储服务器」型号大类。
