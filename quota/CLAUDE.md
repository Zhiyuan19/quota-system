# 通信工程概预算定额匹配系统

## 项目概述
装架图(Excel) → AI 解析 → 可编辑表格确认 → 自动匹配定额 → 生成表三甲/表三丙预算表(XLSX)

## 技术栈

### 后端
- **FastAPI** + SQLAlchemy async + aiosqlite
- **DeepSeek v4 flash** via OpenAI-compatible API (api.deepseek.com/v1)
- 支持 DeepSeek thinking 模式 (`reasoning_content` 回传)
- 使用 `openai` Python SDK (AsyncOpenAI)
- 启动: `python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload`
- 端口: 8000

### 前端
- **React 19** + **Ant Design 6** + **Vite 8**
- 启动: `npm run dev` (端口 3000, proxy /api → 8000)
- 入口: `tmp-react/src/pages/AgentChatPage.jsx`

## 数据流
1. 上传装架图 Excel → `POST /api/agent/sessions` → 解析设备+耗材
2. 前端可编辑表格确认设备(机房/等级/采购状态/安装方式/算工程量)
3. `POST /confirm-equipment` → 批量写入 `equipment_confirmed`
4. 前端耗材表格确认(类型/规格/数量/单位/接ODF)
5. `POST /confirm-materials` → 批量写入 `materials_confirmed` (dict格式, key=index)
6. `POST /api/agent/sessions/{id}/generate` → 子进程调 `generate_budget.py` → 生成 `预算表.xlsx`
7. `GET /api/agent/sessions/{id}/download` → 下载

### 预览页自动刷新（2026-11-12）

预算预览页（`BudgetWorkbookPage`）右侧对话改了数据后**自动重拉快照**，不再要求手动点刷新：
- `AgentChatDock` 只在「会改数据」的工具上打标记（`quota_add/update/delete_budget`、
  `quota_generate_budget`、`quota_update_material/equipment`、`quota_set_purchase_status`），
  `done` 时回调 `onTurnDone({budgetTouched:true})`；`quota_list_budget` 这类只读工具不触发。
- `BudgetWorkbook` 通过 `onDirtyChange` 把「有没有未保存的编辑」上报给页面。
- 页面策略：没在编辑 → `reloadToken+1` 自动刷新；**正在编辑（dirty）→ 只亮「预算有更新」标签**，
  避免把用户正在填的格子冲掉。编辑态结束时自动清掉标签。
- `quota_add_budget` / `_add_instrument_row` 的返回 hint、SYSTEM_PROMPT 里「点刷新」的措辞已同步改掉。

### 耗材 ODF 处理（2026-10-20 泛化后）
- `materials_confirmed` 存储为 dict `{"0": {"odf": true, "type": "...", ...}}`
- `AgentSessionOut.materials_confirmed` 类型为 `dict` (Pydantic v2 不接受 list→dict)
- `AgentSession.odf_summary` (JSON) 存布线表分析结果，生成预算时写成 `odf_summary.json`
  由 `generate_budget.py --odf` 读取；CLI 直跑（`--rack`）时现场解析布线表。
- 映射规则 `odf` 字段: "yes"=仅ODF时触发 / "no"=无ODF时触发 / "any"=始终触发
- `process_materials()`: `mat.get("odf")` 为假时过滤掉 `odf="yes"` 的候选；
  若该（类型,规格前缀）已由 `process_odf()` 精确统计，则跳过 TSY2-059 候选，避免重复计列。

### 布线表 ODF 识别（2026-10-20，P3）
用户口径：布线表名与 ODF 位置都不固定；光端对测不能机械 ×0.5；备注作废的行不计。

- **sheet 名泛化**：`SHEET_PATTERNS["cabling"] = 布线表|布线清单|布线明细|线缆表|线缆清单|布放表|布放清单|跳线表`
  → 覆盖「业务布线表（机房01）」「带外布线表-预部署（A1栋4F综合机房12)」「RASW到GPU布线表-SEG2（…）」。
- **列不写死**（`_cab_header`）：名称/规格/数量/距离/所在机房/备注 全部按表头名定位；
  `自 / 至`（或 A端/B端/起点/终点）把列切成两组，**标记列本身算进组内**
  （合并单元格下「至」那格就是机架编号列）。
- **ODF 位置泛化**（`analyze_cabling`）：整行扫描 `_ODF_RE = ODF|光分配架|光纤分配架|光配架`，
  老装架图写在「备注1」列、新图纸写在「至.机架编号/设备」列，都认。
- **对测口径**（`_cab_scope`，三级判定，拿不准就往「出局」靠）：
  1. 表内有「至.所在机房」列 / 「至」那组单元格里写了机房名，且与自端不同 → 跨机房；
  2. 对端机架号在本图纸**唯一**属于另一个机房 → 跨机房。机架→机房索引由 `_rack_rooms()`
     从**任何含「机房列 + 机架号列」的表**建（`网管名称` 的「所属机房/所属机架」是权威映射，
     一张表覆盖多个机房；`功耗表/机架索引表` 用 sheet 名或段标题行兜底）；
  3. 行文字点到本图纸另一个机房（`_rooms_in_text`：楼栋+楼层+机房号三者齐全才算，
     容忍「A2栋四层综合机房06 / A2栋智算中心4层综合机房06」写法差异）→ 跨机房；
  4. 其余 → 出局。
  跨机房 → `test_qty += qty × 0.5`（只测本站端）；出局 → `× 1`（整段都要测）。
  **不要**用「同名 ODF 架出现在多个机房」判互联 —— 每个机房都有自己的 ODF001，会全判错。
- **机房必须逐行判定**：老装架图一张「布线表」里同时画了 A→B 与 B→A 两段，
  整表共用一个机房会把「从 B 侧出发」的那批行全判成出局。`analyze_cabling` 按行取：
  sheet 名 / 「所在机房」列 → 「自」组文字里的机房名 → 自端机架号反查（`_self_room_from_rack`）。
- **备注作废**：`_CAB_SKIP_RE = 无需布放|不需布放|不布放|取消|作废|已放弃|不实施|不敷设|暂缓|删除…`
  命中即跳过该行（图纸里「方案调整，无需布放，0826」这类）。
- **落地产出**：`RackParser.odf_summary()` → `{(类型,规格前缀): {rows, qty_cross, qty_out, test_qty, rooms}}`
  → `MappingGenerator.process_odf()` 生成 TSY2-059「线路段光端对测」（单位 方向·系统，
  数量 = cross×0.5 + out×1，**与耗材表行数量解耦**）。
- **工具**：`quota_check_odf`（`app/agent/hermes/tools/quota/quota_odf.py`）改成薄封装，
  调上面的解析器，回写耗材「接ODF」标记 + `session.odf_summary`，并在 notice 里报
  「N 条光纤、其中 x 条跨机房 ×0.5、y 条出局 ×1、折合 z 方向·系统」。
- **实测基线**：设计图纸 16 条 ODF 光纤（机房01，对端南基/客村/云PE 全出局）→ **20** 方向·系统；
  老装架图 16 条（备注列 ODF，A2栋四层机房06 ↔ 二层机房02 往返各画一遍）→ 16 条全跨机房
  → **8** 方向·系统。改这块务必跑 `tests/test_cabling_odf.py`（34 条）。
- **机房表不能依赖功耗表**：`quota_check_odf` 用 `load_power=False` 起解析器（只为省掉几百行
  机架数据），但机房清单原先只在解析功耗表时建立。装架图的机房名写在数据格里
  （`A2栋二层综合机房02\n01-08`）、sheet 名只叫「布线表」，于是机房表为空 →
  `_rooms_in_text` 全不中 → 12 条跨机房被判出局，对测由 8 虚增到 **14**。
  现在 `_discover_rooms_from_content()` 会懒扫描布线表/索引表正文补机房（只在
  `analyze_cabling` / `_rack_rooms` 触发，只取耗材表时不付这个成本）。
- **机架索引的归属**：机架号格子里自带机房名时，该机架只属于格内机房，不再顺延上一行的
  机房（否则同一机架号挂到两个机房，对端反查不唯一）。**布线表不能进 `_RACK_SHEET_RE`**：
  它一行画一对「自↔至」、两格分属不同机房，纳入索引会把老装架图从 16 条打回 8 条。

### 流式回复中断 & 模型侧 5xx（2026-10-20）

**① 静默 EOF。** MiniMax 这类网关在长回复（长上下文 + 多轮工具）时会静默 EOF：
openai SDK 的 `async for chunk` 直接结束、不抛异常、也没有 `finish_reason`。原代码不检查
`finish_reason`，于是把半截话（如只输出到「**步骤2：…**」）当成最终回复落库并 emit
`final`，前端表现就是「说到一半不动了」，且没有任何错误提示。

- `call_llm_streaming` 现在回传 `finish_reason`；主循环发现为 `None` 就抛
  `_StreamTruncated`，走重试。
- 重试前 emit `assistant_reset`，前端 `useStreamingMessage.reset()` 清空半截正文
  （工具卡片是真实发生的，保留）。

**② 500 unknown error (1000)。** MiniMax 会直接返
`500 server_error: unknown error (1000)` + request_id。实测**不是请求体的问题**：
同样的历史、同样带 14 个 quota 工具、`stream=True` 直接调（不走重试）能正常返回。
是它内部抖动。原重试白名单只有 `APIConnectionError / APITimeoutError`，5xx 直接抛给前端。

- 改为 `_is_retryable()` 统一判定：连接错误 / 超时 / 流式中断 / **5xx** / 429 都退避重试，
  2s→4s，共 3 次；4xx 不重试。
- 重试耗尽后 `_friendly_llm_error()` 把原始 JSON 换成
  「模型服务（MiniMax）临时不可用，已自动重试 3 次仍失败，请稍后重试」。
- 测试 `tests/test_llm_retry.py`（7 条）。

## 关键文件

### 后端
| 文件 | 作用 |
|------|------|
| `backend/app/main.py` | FastAPI 入口，注册 router |
| `backend/app/config.py` | 配置(DATABASE_URL/OPENAI_API_KEY等)，自动加载 .env |
| `backend/app/database.py` | SQLAlchemy async engine + session |
| `backend/app/models/__init__.py` | User/QuotaEntry/Project/BudgetEntry 等模型 |
| `backend/app/agent/models.py` | AgentSession/AgentMessage 模型 |
| `backend/app/api/agent.py` | Agent 聊天 API (7个端点) |
| `backend/app/agent/orchestrator.py` | LLM function calling 编排器 |
| `backend/app/agent/schemas.py` | Pydantic 请求/响应模型 |
| `backend/app/scripts/generate_budget.py` | **核心**: 装架图→预算表生成(带定额映射) |
| `backend/app/services/matcher.py` | 三级定额匹配引擎 |
| `backend/app/services/budget.py` | 预算表生成服务 |
| `backend/app/api/mappings.py` | 映射规则管理 API |
| `backend/app/api/auth.py` | JWT 登录注册 |
| `backend/app/api/projects.py` | 项目管理 API |

### 前端
| 文件 | 作用 |
|------|------|
| `tmp-react/src/pages/AgentChatPage.jsx` | Agent 预算助手页面(上传/表格/生成/下载) |
| `tmp-react/src/api.js` | axios 实例，JWT 拦截器 |
| `tmp-react/src/pages/LoginPage.jsx` | 登录页 |
| `tmp-react/src/pages/ProjectsPage.jsx` | 项目列表 |
| `tmp-react/src/pages/ProjectDetailPage.jsx` | 项目详情 |

## 预算生成逻辑 (`generate_budget.py`)

### 解析器泛化（2026-10-19，P0）

`RackParser` 原先对**老装架图模板**硬编码（sheet 名只认 设备清单/耗材表/功耗表，
列位置假定 C=单位、D=数量、E/F=厂家/型号）。换成设计图纸后出现「52 条目 / 0 台 /
0 耗材 / 无机房」，已改为下面三条规则：

1. **表头驱动取列**（`_detect_equipment_layout` / `_detect_material_header`）：
   扫前 12 行找含「设备名称」的表头行，按列名映射 序号/名称/数量/单位/供应商/型号，
   不再假定列顺序。设计图纸数量在 H 列、单位在 K 列也能读对。
2. **sheet 名模糊匹配**（`SHEET_PATTERNS` + `_find_sheets`）：
   包含匹配 `设备清单 / 耗材表 / 功耗表 / 机架索引表 / 布线表`，覆盖
   「设备清单（新增设备）」「本期耗材表-<机房>（一分二）」「机架功耗表（<机房>）」。
   耗材表怎么选见下一节（P1）。
3. **机房归属走机架功耗表**（`_parse_power_table` / `_split_equipment_by_room`）：
   机房名从 sheet 名/标题行提取，用 `_room_key`（楼栋+楼层+机房号）跨写法对齐
   （"A3栋3F数据机房01" ↔ "知识城A3栋3楼综合机房01"）；设备名用 `_norm_device`
   归一（"GPU 服务器" ↔ "GPU服务器-1"），一个型号跨多个机房时按台数比例拆行，
   拆分后总量与清单一致（不重不漏）。

其他：`_get_hidden_rows` 改走 xlsx 内部 XML（19MB 图纸从 13s → 0.3s）；
机房为空时表三丙段落标题回落「未指定机房」。回归测试见
`backend/tests/test_rack_parser_generalized.py`。

### 表三甲：跨机房合并 + 计算说明（2026-11-10）

表三甲是**平表**（没有机房段落标题）：`merge_flat_3a()` 把 `_aggregate_per_room()`
产出的分机房条目按 (定额编号, 项目名称, 单位, 技工工日, 普工工日) 合并，
数量相加，机房不再分行。合并键含项目名称是必须的：「拆除安装…(拆除按照*30%)」
与「安装…」是两条不同定额，只按编号合并会把拆除和安装并成一条。

机房信息改由 **K 列「计算说明」**承载，格式 `四层综合机房06 10 + 二层综合机房02 1`
（机房名去掉楼栋前缀，`_short_room()`；单机房条目也写机房名，因为平表没有段落标题了）。
计算说明落库在 `BudgetEntry.calc_note`（迁移自动加列），模板填充写 K 列，
`TABLE_3A_COLS["K"] = "calc_note"` 让预览里改它也能存回去。

排序：`_quota_no_sort_key()` 自然排序（TSY1 → TSY2 → TSY3 → TXL，编号按数值），
只在**自动生成**链路生效（`merge_flat_3a` + `_xlsx_to_budget_entries` 落库时赋
`sort_order=1..N`）；用户后续手动添加的定额走 `create_entry` 追加段尾，不参与重排。

回归：`backend/tests/test_table3a_merge_note.py`（合并/拆除不误并/未指定机房/写 K/导入读 K）。

### 临时部署 / 预部署（2026-11-12）

有些图纸里设备**先临时装在 A1、正式再装到 A3**（万卡智算池设计图纸就是这样：
`临时部署设备（A1栋4F综合机房12）` + 一整套 `…-预部署（A1栋…）` 的端口表/布线表）。

- **识别**：`RackParser._detect_temp_rooms()` 从 sheet 名（临时部署/预部署/过渡部署/临时机房）
  括号里取临时机房；`get_temp_deployment()` 解析「临时部署设备（…）」逐行清单
  （设备类型/厂家型号/单位/数量/备注）。
- **正式机房优先**：`_lookup_device_room()` 与 `_split_equipment_by_room()` 都先剔掉临时机房，
  设备 `room` 落正式机房；临时信息另存 `deploy_phase="temporary"` / `room_temp` / `temp_quantity`。
- **不猜口径**：`quota_parse_diagram` 返回 `temp_deployment` + `pending_questions`，
  SYSTEM_PROMPT 要求**先问用户**三件事（临时段是否计入 / 是否计拆除与二次搬运 / 正式机房对不对）。
  临时清单里对不上设备清单的条目（如「通算服务器 67 台」）单列 `unmatched_items` 一并问。
- 匹配只按**设备名**（`_plain_name` 归一后全等 → 包含）：**不能用厂家型号** ——
  设备清单的「阿里已适配厂家品牌型号」是替代型号，GPU/存储/ECS 全写 R4930 G7，按型号会串成一批。
### 临时部署计列口径（2026-11-12 用户确认）

口径（用户原话归纳）：
1. **计入本次预算** —— 表三甲里多出临时机房那一段，是对的；
2. 临时装完要拆走，**按正常搬迁处理**：多一次安装（与正式安装同口径）+ 一次拆除
   （按安装工日 30%）；
3. 临时数量**以「临时部署设备」清单为准**（不用管清单条目与设备清单对不对得上，
   清单里每一项都算一次安装 + 拆除；正式部署另按设备清单走）。

实现：
- `AgentSession.temp_policy`（`include` / `exclude` / 空=未确认），启动迁移自动加列；
- 工具 `quota_set_temp_policy(policy, note)`：用户答复后由 agent 调用，落库；
- **两条生成入口都要传** `--temp-policy` 和 `--rack`：
  `POST /sessions/{id}/generate` 与 **`quota_generate_budget` 工具**。
  临时清单只能从原图纸读，缺 `--rack` 时 `include` 会静默失效（踩过两次：
  2026-11-12 接口漏 `--rack`，2026-11-13 工具漏 `--temp-policy` —— 用户在对话里
  确认了「计入」、`temp_policy` 也落库了，但生成出来没有 A1 段，只有脚本路径才生效）。
  工具回包同时返回 `temp_policy` 与 `temp_deployment`（脚本 stdout 的 `[临时部署]` 行），
  让模型直接核对，不要跑去查映射表猜「有没有算临时段」；
- `generate_budget.py` 在 `--confirmed` 分支**遍历 `get_temp_deployment()` 全量条目**
  构造临时段（不再筛 `deploy_phase=temporary` 的设备）：`room = 临时机房`、
  `quantity = 清单台数`、`purchase_status=new`、`_temp_segment=True`，
  同时把同数量塞进 `demolition_items`（走拆除链 ×30%）。
- `process_equipment` 对 `_temp_segment` **跳过调测步骤**（调测属于正式投运）。
- 临时条目没写设备类型，由 `_guess_temp_type(name, pool)` 补：
  ① 归一化同名 → ② 英文缩写 token 完全相同（`DSW` ↔ `核心交换机(DSW)`）→
  ③ token 交集（`25GE接入交换机(ASW)` ↔ `25GE接入交换机(25GE-ASW)`）→
  ④ 中文包含 → ⑤ `initial_classify`。**等级必须沿用设备清单的**，猜错就是整档套错。
- `process_equipment` / `process_demolition` 会把分类得到的 **grade 回填到条目**：
  工序链条件是 `{"grade": ...}`，从 dict 里读，不回填则「只给名称」的条目永远匹配不上
  （临时段踩过：16 项全部无工序链）。
- 临时段的工序链兜底：type 有但等级没匹配上时退到该 type 首条链并打印提示（宁按近似档算，不漏）。
- 分光器/分路器新增 `equipment_type=optical_splitter`（`equipment_mappings` 两条：
  安装 TXL7-028，拆除 TXL7-028 ×0.3），`classifier` 关键词
  `分光器/分路器/光分路器/Splitter`；此前这类设备两类都识别不出、整批漏算。
- 结果形态：临时段的安装量并入同一定额行（计算说明里多一段「4F综合机房12 N」），
  拆除单独成行（名称带「拆除…(拆除按照*30%)」），表三甲机房数 +1。

实测（万卡智算池图纸，临时清单 16 项 / 101 台）：
`--temp-policy include` → 表三甲 **30 项 / 11 机房 / 10 条拆除行**（A1 段出现 18 处）；
`--temp-policy exclude` → **19 项 / 9 机房 / 0 条拆除行**。
临时段核对：低端服务器 +73（通算 67 + OASW 3 + ACS 2 + 分流器 1）、高端服务器 +2（GPU）、
低端交换机 +14、高端交换机 +6（DSW 4 + OMR 2）、接口板 +24、分光器 +4。

回归：`backend/tests/test_generate_temp_policy.py` 3 条（include 必须传到子进程、未确认时
走 exclude、回包带临时段明细）；`backend/tests/test_temp_deployment.py` 10 条（清单解析、正式机房优先、无临时表不打标、
未匹配条目仍记录、缩写匹配类型/等级、分光器分类、识别不了时返回空）。
注：安全设备 mid 在库里同时挂 TSY3-063（低端）与 TSY3-064（中端），所以中端设备会出两条安装行 ——
既有数据口径，正式段与临时段表现一致，不是重复计列。

### 表三甲按机房分段 + 拆除口径（2026-11-13 用户反馈）

三件事一起改的，都别回退：

1. **表三甲分段**：**暂时只分「正式部署 / 临时部署」两类**（2026-11-13 下午用户口径：
   A1 临时的分一类、A3 正式的分一类），不再一机房一段。
   `build_3a_sections(room_data)` → `[(段名, 行)]`：有临时段时返回
   `[("正式部署", rows), ("临时部署", rows)]`；只有一类时返回 `[("", rows)]`（不写段标题，
   老项目保持平表）。**段内跨机房按定额编号合并**（合并键 `quota_no` + 是否拆除 + 厂家直装系数），
   机房构成写进 K 列（`A1栋 14.25；A3栋 446.7`），避免同一定额在段里重复成好几行。
   临时段判定看行的 `_temp_segment` 标记 —— 不能看机房名里有没有「临时」二字
   （实际叫「A1栋4F综合机房12」）。
   `write_table_3a_template` 支持 `{"_section": name}` 行（C 列写段名、加粗、
   不占序号、coord_map 里 record_id=None → 前端只读）；下载用的平表
   `generate_table_3a` 同口径。预览 `budget_workbook.py` 按
   **`BudgetEntry.deploy_phase`**（formal/temporary）变化插段标题；`room` 与
   `deploy_phase` 都是新增列（启动迁移）。xlsx → DB 导入时把「正式部署/临时部署」
   段标题解析成 `deploy_phase`、`room` 留空（老格式「机房名段标题」仍兼容）。
2. **拆除口径**：数量**不变**，只把技工/普工工日 ×30%（`process_demolition` 本来
   就是这么写的，但之前被 agent 手工加的 `quota_add_budget` 行毁了 —— 手工行把
   数量乘了 0.3）。另外拆除回退到安装链时要**跳过 commission 步骤**，否则会多出
   「拆除配合调测服务器」这类无意义行。
3. **软件/服务类的口径**（用户 2026-11-13 明确）：**设备费照算，但没有工程量**，
   所以没有定额、没有台班；解析识别设备时**什么设备类型都不算**。
   - `RackParser._mark_non_hardware()`：命中 `_NON_HARDWARE_RE`
     （软件/软集/授权/许可/运维运营/服务费/订阅/维保）的条目 →
     `equipment_type=""`、`grade=""`、`category="软件/服务"`、`include_in_budget=False`、`non_hardware=True`。
     **条目不删**，表四设备清单照常列（设备费），只是 `needs_installation=False`。
   - `process_equipment` 里再兜一道（防有人手工把类型填回来）：命中就跳过，不产生安装/拆除 mapping。
   - `_seed_equipment_entries` 对已存在的表四行做幂等自愈：软件行若被标了「需安装」→ 改回 False。
   - 不改的话「云平台及智算集群软件(含软集、云平台运维运营)」会被分类成 server/high，
     高端服务器凭空多 1 台（479 → 480）。

⚠️ 迁移踩坑：`ALTER TABLE ... ADD COLUMN room` 必须用 **budget_entries 自己的
`PRAGMA table_info`** 判断。放到 `agent_sessions` 的 cols 判断里会永远成立，
第二次启动就 `duplicate column name: room`，测试成片报 sqlalchemy OperationalError。

### 表三甲数据行被加粗（2026-11-13 下午）

现象：预览里 C 列「项目名称」整列加粗，看起来像标题。根因在
`write_table_3a_template` 的插行逻辑：`insert_rows` 不复制样式，代码从
**`DATA_LAST`(26) 行**复制字体 —— 但分段标题行可能正好写在第 26 行，于是
「加粗 + 字体名 None」被复制给了之后所有插出来的数据行。

修法：进入函数时**先拍模板行样式快照**（`_tpl_font` / `_tpl_align` / `_tpl_height`，
取第 26 行在写入前的样式），插行只从快照复制。段标题仍加粗（那是标题，应该加粗）。

另外 `_short_room("A1栋")` 截完前缀会剩空串，K 列以空格开头（如「 14.25； 446.7」），
已改为「截完为空就原样返回」。

回归：`backend/tests/test_table3a_font.py` 2 条（段标题落在第 26 行时插行数据不加粗、
段标题只占 C 列）；`backend/tests/test_table3a_by_room.py` 9 条（拆除数量不变+工日×30%、
拆除跳过调测、软件不算硬件、硬件不误伤、正式/临时两段且临时排最后、
段内跨机房合并+K 列分机房、单段不写标题）。

### 上传后的解析链路（2026-11-11：保持串行，只优化读表）

上传后仍是**一个 LLM 回合按 6 步串行**：parse → 采购状态 → infer_rooms →
count_boards → check_odf → get_session_state。用户要看到**每一步的顺序和进展**，
所以不要把它改成后端并行/无 LLM 编排（2026-11-11 上午试过 `/analyze` 并行版本，
当天按用户要求回滚；结论留档：真要改，必须先确认可接受不再逐步显示）。

依赖关系（供以后优化参考）：**parse 必须最先**；infer_rooms 与 count_boards
同写 `equipment_confirmed`，必须串行；check_odf 只写 `materials_confirmed`/`odf_summary`，
理论上可与它们并行。

真正保留的加速点（纯性能、不改变顺序与结果）：
- 原先每步各自 `pd.read_excel(path, sheet_name=sn)` 逐张打开，pandas 每次都会重开整个
  工作簿 —— 115 张表的图纸读一遍 24 s，机房推断读 2 遍、接口板 1 遍、ODF 1 遍。
  改用 `pd.read_excel(path, sheet_name=None)` 一次读全部（24.4 s → 3.9 s），抽到
  `app/services/sheet_cache.py`（按 路径+mtime 缓存 + 单飞），`RackParser._read_sheet`
  也走它，机房/接口板两个工具改为接收已读好的 `dfs`。
- 实测串行合计：老装架图 36 张 20.4 s → **2.7 s**；设计图纸 115 张 46.9 s → **8.9 s**。
- 回归：`backend/tests/test_sheet_cache.py` 3 条（读全部+复用、mtime 变更失效、
  `RackParser._read_sheet` 与缓存同一份 DataFrame）。

### 解析期间的表格锁定（2026-11-12）

用户反馈（南方基地这种大图纸尤其明显）：耗材几步跑得快，右侧表格在解析还没收尾时
就能编辑，改到一半数据又变了；有时左边明明还在跑工具、右边已经能点「确认」。
根因是解锁条件太局部 —— 原来只看「上传那轮 SSE 是否 done」，还漏了刷新/切走再回来的场景。

现在的规则：**右侧所有表格（含确认/重选按钮、折叠展开）在解析整体完成前一律只读。**

- 后端 `run_agent_turn` 收尾时判定：**整段历史**里
  `quota_parse_diagram / quota_infer_rooms / quota_count_boards / quota_check_odf`
  四步都跑过 → `status` 由 `parsing` 置为 `questioning`；否则保持 `parsing`。
  判定抽成 `analysis_complete(ran_tools)`，便于单测（它看整段历史，不看本轮，因为
  LLM 可能把步骤拆到两轮）。采购状态 `quota_set_purchase_status` 是语义判断，允许跳过，不进必需集。
- 前端 `AgentChatPage`：
  `parsingNow = sessionStatus === 'parsing'`、`tableLocked = sending || analyzing || parsingNow`；
  表格控件、确认/重选/重新编辑按钮、`Collapse` 的 `collapsible` 全部受 `tableLocked` 约束；
  加载会话时 `tableEditable = !alreadyConfirmed && !stillParsing`，且解析中**不自动展开**折叠面板。
- 中途刷新会让 SSE 断开、`status` 停在 `parsing`，此时右侧显示「继续解析」按钮
  （`handleSend(ANALYSIS_PROMPT)`），别再靠 `analyzing` 表达解析状态 —— 那会把输入框一起锁死。
- `meta` 事件新增 `session_status` / `analysis_tools`，前端拿到后立刻同步标签与锁状态。
- 回归：`backend/tests/test_analysis_gate.py` 7 条（只跑 parse 不算完成、缺步骤不算、
  四步齐才完成、采购状态非必需、无关工具不算、空集）。

### 图纸整体理解：结构画像 + 语义查询（2026-11-11）

需求：能回答「某类线缆的走线方式」「某机房某走线方式的线缆有多少」这类**任意版式**图纸的问题，
而不是每问一种就写一段专用解析。

三层实现：
1. `app/services/workbook_profile.py` —— 把整本工作簿抽象成
   `sheet → 列 → 语义(concept)`：
   - 表头识别：`_header_score` 用「语义列命中 +2、纯数字格 −1.2、超长格 −1.0、行号 −0.25」打分，
     **纯数字格是数据行最强的反信号**（数据行里也有「上走线」「A2栋…机房02」，只数命中会误判）；
   - 两行表头：若上一行同样是「表头样」（≥3 个短标签、≥2 个语义列、无纯数字格）就以它为父行，
     子行(机架编号/设备)合并成 `自/机架编号`；
   - 列语义：`CONCEPTS` 别名表 + 最长别名匹配；`_QTY_GUARD`（距离/长度/线长/数量/编号/号/方向…）
     拦住「跨机房距离」「本机房线长」「走线架号」这类误判，机房列还必须满足 `机房\d*$`；
   - **取值反推**：表头缺失/错位时（例：装架图布线表那列标题写「是否同机柜」、值却是上走线），
     一列 ≥50% 的值能归一成上走线/下走线/桥架 → 判为走线方式；用**实际值**而非去重样例判（一列
     只有一种取值时去重后只剩 1 条）；
   - 按 (路径, mtime) 缓存：115 张表首次画像 ~5s，之后 0。
2. `app/services/concept_query.py` —— 按语义过滤/分组/汇总：
   - `_pick_column` 支持字段写语义名或真实列名；
   - 机房比较走 `room_match`（去「知识城」「粤港澳…A2栋」前缀，容错两种写法）；
   - 表里没有机房列时（机房写在「至/机架编号」格里）**退化为整行文本找机房名**，不再跳过整表；
   - 走线方式在读取时归一（`走线架上走线 → 上走线`），分组自然合并。
3. 工具（`tools/quota/quota_workbook.py`，SYSTEM_PROMPT 已写入使用顺序）：
   `quota_index_workbook` 看表与语义列 → `quota_describe_sheet` 看列明细/样例 →
   `quota_query_sheet` 过滤+分组+汇总（返回命中行数、分组、带 sheet 名和 Excel 行号的样例）。

真实图纸验证：设计图纸「业务布线表*」尾纤按走线方式分组 = 上走线 2779 / 跨机房 1268 / 同机架 156；
A3栋3F数据机房01 上走线合计 4155 条；老装架图 布线表 上走线 823 条、A2栋二层综合机房02 上走线 16 条
（该表走线方式列标题错写成「是否同机柜」，靠取值反推才认出来）。

回归：`backend/tests/test_workbook_understanding.py` 8 条（语义守卫/走线归一/机房前缀匹配/
单行与两行表头/错位表头反推/分组求和/机房写在机架格里/索引接口）。

顺带修的两个稳定性问题（都会让会话直接 400 / 卡死）：
- `_sanitize_tool_pairs()`：历史里「有 tool_calls 的 assistant 却没有配对 tool 结果」
  （上一轮崩溃/被取消留下）会让 MiniMax 报 `400 (2013) tool call result does not follow
  tool call`，整个会话再也发不出去。现在发请求前统一清理：配对不完整就把该 assistant 和
  孤儿 tool 一起丢掉。回归 `tests/test_tool_pair_sanitize.py` 5 条。
- 流式响应里 tool_call.id 可能为空/分批下发，补稳定合成 id（`call_{iteration}_{i}`），
  否则下一轮 tool 消息对不上。

### 耗材表选择（2026-10-20，P1）

一份图纸常有 10 张耗材表：`本期耗材表总表（一分二除外）` / `本期耗材表总表（一分二）` /
`本期耗材表-<机房>（一分二除外）` / `本期耗材表-<机房>（一分二）`。
「总表」是分表的汇总，全读会重复计列；「一分二」是 ODF 部分单独成表。

- **分类** `material_sheet_candidates()`：按 sheet 名判 `kind=total|room|other`
  与 `odf`（`_MATERIAL_TOTAL_RE` / `_MATERIAL_ODF_RE`；注意 **「一分二除外」不是 ODF 表**），
  同时给出每张表的 `rows / quantity / skipped`（`skipped` = 数量列整行空白被跳过的行数）。
- **选择规则** `resolve_material_sheets(cands, selected)`：用户勾选 > 总表 > 全部。
  用户勾了但名字已失效（图纸换版）时回落默认，不返回空清单。
- **落地链路**：`quota_parse_diagram` 写 `session.material_sheets`（候选）与
  `material_sheet_choice`（多张时留空）；前端 SSE 收到该工具结果就弹窗，用户勾选后
  调 `POST /api/agent/sessions/{id}/material-sheets` 重新汇总 `materials_raw`
  （行序变了，旧的 `materials_confirmed` 一并清空）。
- **数量列回退**：主数量列（总数量/数量）整行为空时，回退累加「数量N / 机房列」
  （`cols["alt_qty_cols"]`）。图纸里 `线缆标签/设备标签/扎带` 常只填在「数量1」或
  「301机房」列，不回退会整批丢（实测漏掉 6.9 万条标签/扎带）。
- 已知取舍：勾分机房表时耗材行 `room` 是精确机房；用总表时按机楼归集（见下节）。

### 总表按机楼拆行（2026-10-20，P2）

用户口径：「总表就按机楼来，不要机房名」。总表跨机房、无法精确到机房，但表内本身有分机房的数量列。

**列名识别（`_material_room_col_key`）不预设某一种写法**，逐级覆盖各家院的习惯：

| 写法 | 例子 | 结果 |
|---|---|---|
| 完整机房名 | `A3栋3F数据机房01` | 走 `_room_key` |
| 楼栋+纯号码 | `A3栋301机房`、`A3-301` | `('A3','3','01')` |
| 纯号码 | `301机房`、`机房301`、`3F-01`、`301机房-SEG1` | 楼层 3 + 机房 01 |
| 只有序号 | `01机房`、`机房01` | 楼层待补 |
| 列名就是机楼 | `A3栋` | 直接归该栋 |

号码规则：3 位 = 楼层(1 位)+机房号(2 位)，2 位 = 只有机房号。

**机楼归属（`_building_for`）也是逐级回退**，每级只在唯一时采用，拿不准就留空：
1. 列名自带楼栋 → 直接用；
2. (楼层, 机房号) 反查图纸里已知机房（分表/机架功耗表/布线表提供）→ 唯一楼栋；
3. (楼层) 查标题里的 `A3栋3F_4F` 结构（`_title_building_floors`）→ 唯一楼栋；
4. 整表标题只涉及一个机楼 → 用它。

**列分类（`_material_split_columns`）**：`_MATERIAL_SUMMARY_COL_RE` 先排掉
`正式机房部分 / 正式和预部分总数量` 这类汇总列（不排会重复计列）；`_MATERIAL_NON_QTY_RE`
排掉长度/单价/多10% 这类非数量列；`_MATERIAL_PENDING_COL_RE`（预部署/待部署/预留/其他）
的列不含机房信息，用「标题提到但机房列没覆盖到」的机楼兜底，只剩一个才归它，
多个就 room 留空但**数量照收**。全空时打印提示。

其他：
- 只对总表生效；分机房表 `room` 仍是 `_room_from_sheet` 的精确机房。
- 总表判定 `_is_total_material_sheet`：sheet 名含 `总表/汇总/合计表/总清单`，或
  **标题行**含 `总表/总清单/合计表`（标题里的「汇总」不算，免得把分机房表误升级）。
- 机房列全为 0 的行回落到整行取值，不丢数；另用「总数量」列做交叉校验，偏差 >1% 打印告警。
- `material_sheet_candidates()` 给出 `rooms`（该表最终落在哪些机房/机楼），前端显示「按机楼：A3栋 + A1栋」。
- 耗材表 sheet 名兜底：没有「耗材表」时才试 `主材表/辅材表/材料表/材料清单`（`_MATERIAL_ALIAS_RE`）。
- 回归基线：真实图纸 `A3栋 58450.8 + A1栋 306 + 一分二 20278.08 = 79034.88`；
  老模板（sheet 名「耗材表」，无总表）**34 项 / 5721.58**（2026-10-20 起排除折叠隐藏的第二张表；
  原 35 项 / 5769.58，多出的那项是折叠段里的「理线器 48」）。
- **折叠隐藏的表段不计**：一张「耗材表」sheet 里可以叠多张表（不同机房，或作者留档的旧版并折叠）。
  `_parse_material_sheet` 用 `_is_material_header_row` 切段，**表头那一行被折叠**即整段跳过
  （普通打印分组只折叠明细、表头仍可见，不受影响）。老装架图靠这条把理线器从 59 拉回 11。
  `tests/test_material_folded_section.py` 3 条锁住判据。
  测试见 `tests/test_rack_parser_generalized.py::TestTotalSheetByBuilding`
  （9 种列名形态的参数化 + 歧义不猜 + 同楼两房冲突 + 标题识别 + 别名兜底）。

### 核心流程
1. `RackParser` 解析装架图 Excel → 提取设备清单 + 耗材表
2. `BudgetGenerator` 将设备映射到定额(按机房分组)
3. `process_equipment()`: 设备→定额映射，支持`include_in_budget=false`(跳过)/`厂家直装`(工日×30%)
4. `process_demolition()`: 搬迁设备→拆除定额映射(安装工日×30%)，用户搬迁数据覆盖装架图数据
5. `generate_table_3a()` → 表三甲(建筑安装工程预算表)
6. `generate_table_3c()` → 表三丙(仪器仪表使用费预算表，共用 wb)
7. 输出 `预算表.xlsx`(两个 sheet)

### 关键数据结构
- `EQUIPMENT_PROCESS_CHAINS`: 设备类型→[工序链] 映射字典
- `DEMOLITION_PROCESS_CHAINS`: 拆除类型→[工序链] 映射字典
- `_aggregate_per_room()`: 按 (quota_no, is_demo) 聚合去重

### 设备确认字段
- `room`: 机房位置(如 "A2栋四层综合机房06")
- `grade`: 设备等级(high/mid/low)
- `purchase_status`: 采购状态(new/existing/relocation)
- `include_in_budget`: 是否算工程量(bool)
- `install_method`: 安装方式("厂家直装" / "工程队安装")

## quota 工具集泛化（`backend/app/agent/hermes/tools/quota/`）

原则：**工具只描述「我要什么」，不描述「在第几列 / 叫什么名字」**。
共用底座 `_sheet_utils.py`：

| 能力 | 说明 |
|---|---|
| `SHEET_ALIASES` / `find_sheets` | sheet 名按别名正则包含匹配（功耗/功率/用电、布线/线缆/布放、搬迁/割接/调整…），一张图纸可 0..N 张同类表 |
| `find_header_row` + `col_of` | 表头文本定位列：`col_of` 的**别名顺序即优先级**（「设备名称」压过泛词「设备」），先精确后包含 |
| `floor_no` / `building_of` / `room_key` | 楼层楼栋从文本解析（3F/三层/地下1层/B1、A3栋/B2座），机房归一成 `(楼栋,楼层,机房号)`；3 位号码 = 楼层+机房号 |
| `similarity` / `core_name` | 名称比对用 bigram Jaccard + 去序号主干；`core_name` **只去数字序号**，不去单字母（否则 服务器A/B 会混） |

各工具：
- `quota_rooms`（机房推断）：功耗表不再要求 sheet 名正好叫「功耗表」，兼容「一机房一张表」与「一张表按机房分段」；
  列按表头定位（表头识别失败才退回 0/1/2）；功耗统计/汇总类 sheet 排除；
  另扫「含机房列+设备列」的表（网管名称/索引表/对照表），但排除端口表/布线表/耗材表/图纸；
  候选匹配走 bigram 倒排索引（115 张表的图纸从 75s → 8s）；机房展示名按「功耗表优先 + 同写法计数最多」归一。
- `quota_rooms` 的**判据**：分数 = 名字匹配分 × 状态权重（新增 3.0/搬迁 2.5/利旧 2.2）× **来源权重**
  × (0.5+相似度)。来源权重 `SOURCE_WEIGHTS`：网管名称 1.8 > 索引表 1.4 > 功耗表 1.0 > 其他 0.9。
  两份表写同一个设备、机房不一致时按这张表定权威 —— 老装架图的带外交换机 -8/9/10/11
  功耗表记二层02、网管名称表记四层06，没有来源权重就会串到二层02（TSY3-031 被拆成 10+1）。
  **不要**加「同名设备统一机房」这种规则 —— 同名设备确实可能分布在不同机房，分开与否只看证据。

  #### 三条必须守住的分支（2026-11-12，设计图纸 85/97 台判错事故）
  1. **同一机房只取最强的一条证据，不累加条数**（`_match_records` 用 `max`）。
     网管名称表里「GPU服务器-1…479」几百条同名记录，累加会让一个机房凭空拿到 6 万分，
     把设备清单里写明的机房全冲掉。**条数 ≠ 证据强度**。
  2. **机房列里是机架号 → 这条记录不算数**（`_is_rack_only_room`）。
     机架索引表的「机房」列常填 `A1栋404`、`08-02` —— `room_key` 能把它解析成
     (A1,4,04) 当合法机房，几百条这样的记录会把设备拽进假机房。
     规则：不含 机房/布线间/楼/层/局站 等字、且形如 `栋号+3~4 位数字` → 丢弃该记录。
  3. **设备清单自己写了机房就以它为准**（`_infer_rooms` 里 `kept_from_drawing`）。
     解析阶段已把「安装机房」列读进 `equipment_raw.room`，推断只填空值/脏值，不再无条件覆盖。
     老装架图的「重新推断会覆盖旧机房」结论仍然成立 —— 那里 raw 的机房是空/「通用」，
     走的还是推断分支。

  回归：`tests/test_room_declaration_priority.py` 13 条（条数不堆叠、同来源同名优先、
  机架号拒收、真机房放行、声明不被覆盖）。

- `quota_boards`（接口板）：槽位/插槽/slot、板卡/单板/子卡 别名；并排多组列自动全统计；
  表头扫描 40 行；设备标题行向上最多找 5 行；空槽标记（空/无/-/N/A…）配置化。
  **设备 → 端口表匹配**（2026-11-13 修，原来 76/83 项 board_total 是 0）：
  1. 端口表里「设备标题」位置常写机架号（`03-09`），`_title_is_placement()` 判出来后
     **不做名称过滤** —— 否则 `_device_matches` 必然不匹配、整表清零；
  2. 匹配加两个强信号（字面相似度很低也能配上）：**型号 token 交集**
     （`核心交换机(DSW)` ↔ `DSW端口表（301机房）`、`25GE接入交换机(25GE-ASW)` ↔
     `ASW.25GE端口表`）、**中文主干包含**（`硬件防火墙` → 去修饰词后 `防火墙` ↔ `防火墙端口表`）；
  3. 主型号取**括号里的**（`(CSW)`），括号是中文描述时回退到名字里第一个英文串
     （`RMSW(计算网与DSW并网交换机)` → `rmsw`，不会被 DSW 抢走）；
  4. 候选表排除 `设备清单|规格表|耗材|布线|搬迁|网管名称|统计|预算`（它们也带槽位表头）；
  5. 同名设备多行（不同机房）按顺序分配端口表，**不同设备之间不互相消耗**。
  实测：会话 40 有板卡 13 → **53** 项；TSY3-033 接口板 3楼01 从 104 → 114。
  回归 `tests/test_boards_sheet_match.py` 8 条。
- `quota_equipment`（设备/采购状态）：搬迁设备名单不再写死第 5/9 列，按表头找「搬迁前/搬迁后设备名称」列，
  认不出表头就不猜；「机柜正视图」这类图纸 sheet 排除；安装方式→调测方式按语义派生（厂家→厂家调测）。

  **利旧被误判成搬迁（2026-10-21）**，三个来源都要堵：
  1. `SHEET_PATTERNS["relocation"]` 原来含 `利旧|退网|替换|调整` —— 「二楼利旧B-leaf」
     「二楼B-leaf交换机替换光模块」这些**利旧设备的端口表**被当成搬迁表，表里的
     「对端设备」列（千兆带外管理交换机-11…）整批进名单。现在只保留 `搬迁|割接|移机|搬移`，
     另加 `_RELOC_EXCLUDE_SHEET_RE`（利旧|保留|退网|拆除|新增|扩容|替换）二次排除。
  2. 列：有「搬迁前/后设备名称」列就只用它们；没有时退回「设备名称」但**排除「对端设备」**。
  3. 行：行内写着「本期利旧 / 原位保留 / 不搬迁」→ 跳过。
  4. `_is_relocation` 只认**归一后完全相等**（额外去掉结尾括号「（4楼）」）：
     不做「互相包含」，也不做「去序号后相等」——`GPU服务器` 撞 `GPU服务器-1`、
     `业务Spine交换机` 撞 `Spine交换机-1（4楼）` 都会把同系列整批拖下水。
  5. **名称体系不一致时由 LLM 兜底**（`_llm_relocation_map`）：当对照表存在、但严格名单
     一条都命不中清单时，把 `_relocation_records()` 提取的「搬迁前/后机房+设备名+备注」
     连同清单（index/名称/数量/机房）交给 LLM 判断，只采信它列出的条目（prompt 明确
     「没把握不要列」）。结果按「图纸+清单规模」缓存，调用失败静默跳过、不阻塞主流程。
     实测老装架图：LLM 把 `业务Spine交换机` 正确对到 `Spine交换机-1（4楼）`
     （理由：数量 2、原机房二层02、备注「拆走搬迁至 4 楼」），其余设备不动。
  回归：`tests/test_purchase_status_relocation.py` 9 条；老装架图严格名单 100+ → 4（只剩对照表那 4 台 Spine）。
- `quota_budget`（预算）：主材类型判定改为 `MATERIAL_CATEGORY_RULES` 规则表（理线架不再被「线」抢成电路）。
- `quota_query_mapping`（映射查询）：`where` 原来拼的是 `" AND " + ...`，生成
  `FROM equipment_mappings AND equipment_type = ?` → `OperationalError: near "AND": syntax error`，
  LLM 只能退化成逐条编号扫描（一次问询发了 300+ 次调用），结论也跑偏
  （把「有 TXL7 光分路器定额」说成「库里没有」）。已改 `" WHERE "`。
- `quota_search_quota`（新增）：按关键词搜 `quota_entries`（编号或名称 LIKE，可限定 book、
  可带台班），等价于界面「添加表三甲定额」弹窗的搜索。**「库里有哪些 XX 定额」必须走它**，
  映射规则查不到 ≠ 库里没有。SYSTEM_PROMPT 里已写明这条与「换更短关键词再搜」。
- `quota_state`（状态）：`confirmed` 与 `raw` 顺序不一致时按名称兜底（infer_rooms 按名称回写）。
- `quota_add_budget` / `quota_update_budget` / `quota_list_budget`（预算表增改查）：
  在线预览是从 `BudgetEntry` 渲染的，这三个工具改库 = 改左侧表格。
  `quota_add_budget` 只需 `quota_no` + `quantity`，名称/单位/技工普工工日由
  `_lookup_quota()` 从 `quota_entries` 自动补齐（原来要求调用方给全，LLM 通常只给编号 →
  工日 0、合计全空）；`sort_order` 取该表当前最大值 +1 追加到表尾（原来默认 0 会跳到最前）；
  同编号同名称默认**累加数量**（`merge=false` 可强制新增）；`calc_note` 默认写「手动添加」。
  表三丙（`budget_type=instrument`）**可以加**：一行 = 「定额 × 仪表」，
  按 `quota_machines` 展开（一条定额挂几个仪表就出几行），
  台班定额取 `quantity`、单价取 `unit_price`、台班合计 = 台班定额 × 数量、合价 = 台班合计 × 单价；
  顺序按 `fee_type, machine_no`（与 `generate_table_3c` 一致）。没挂仪表的定额会明确报错，
  提示改用表三甲 —— 这是目前唯一会被拒的情况。
  `quota_list_budget` 改按 `sort_order` 排序（与表格显示一致）。
  SYSTEM_PROMPT 里已写明：用户说「把 XX 定额加到预算表 / 再加 5 条 XX / 把这条改成 8」
  必须先搜编号再调工具，不许只回文字让用户自己填。
  回归：`tests/test_budget_add_tool.py` 5 条（自动补字段+追加表尾、默认合并、未知编号要名称、列表顺序、改计算说明）。
- `app/agent/classifier.py`：设备分类以**命中关键词最长**为准，不再依赖规则表顺序（修掉「服务器板卡」被判成交换机板卡）。
  在此之上有三条**先于关键词**的硬规则（2026-11-13 用户口径）：
  1. **「XX节点」默认服务器**（server/mid）—— 云盾-Web应用防火墙节点、云盾-堡垒机节点、
     PaaS 管控节点、天基底座服务节点、LVS节点/Proxy节点 都是通用服务器 + 软件能力，
     按安全设备套定额会算错；
  2. **「物理机 / 裸金属」= 服务器**（server/mid）—— 负载均衡SLB物理机、高速通道 on 物理机；
  3. **例外**：`硬件防火墙/防火墙设备/物理防火墙/抗DDoS设备/IPS设备` 这类「硬件本体就是安全设备」
     仍归 security；`磁盘阵列/存储/磁盘` 仍归 storage（有专门的磁盘阵列定额）。
  存储节点（对象存储节点/日志存储节点）**不**并入通用服务器。

回归：`tests/test_quota_tools_generalized.py`（45 条：表名别名、机房写法归一、乱序列头、并排列组、
搬迁表列定位、端到端推断、主材类型、分类器）。真实图纸基线：
老装架图 7/10 项定位到 2 个机房；设计图纸 47/52 项定位到 6 个机房。

## 开发命令
```bash
# 后端
cd backend && python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

# 前端
cd tmp-react && npm run dev

# 直接运行预算生成脚本测试
python3 -m app.scripts.generate_budget --rack <装架图.xlsx> --output-dir ./output --project-name "测试"
```

## 环境变量 (.env)
```
OPENAI_API_KEY=sk-...
OPENAI_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-v4-flash
```

## 部署
- Docker Compose: `docker-compose.yml`
- 后端 Dockerfile: `Dockerfile.backend`
- nginx 前端代理: `nginx.conf`
