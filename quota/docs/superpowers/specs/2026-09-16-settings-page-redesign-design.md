# 模型提供商设置页重构 — 设计

**日期：** 2026-09-16
**状态：** 已确认，待实施
**范围：** 纯前端。只改设置页内容区；`AppLayout` 一行不动
**参考：** 用户提供设计图《模型提供商配置界面_v2》
**影响端点：** 只消费既有端点 `GET /settings/llm/providers`、`GET /settings/llm/active`、`PUT /settings/llm/active`、`POST /settings/llm/test`，**零后端改动**

---

## 1. 背景与目标

### 1.1 背景

`/settings`（`frontend/src/pages/SettingsPage.jsx`）现在是单列 antd `Card`（`maxWidth: 800` 居中），问题是：

- 信息平铺，**看不到"当前到底生效的是哪套配置"** —— 只有一个贴在按钮旁的 `Tag`
- 提供商的能力差异（哪个支持 `reasoning_content`、哪个支持流式）藏在 `description` 里，下拉展开前完全不可见
- 提供商的 `default_model` 没有任何展示位
- 底部 `Alert` 里塞着三条产品说明，视觉重量与主流程不匹配

### 1.2 目标

- **G1** 落地参考图的双列布局：左栏配置表单 + 右栏信息栏
- **G2** 右栏「可用提供商」可点击切换，与左栏下拉**双向联动**
- **G3** 提供商元信息（名称 / 摘要 / 能力标签）由 `description` **纯前端派生**，不依赖后端新字段
- **G4** 测试连接结果**内联反馈**，表单一旦变更即自动清除
- **G5** 全部新样式**作用域化**在 `.settings-page` 下，不污染其它页面

### 1.3 非目标

- ❌ **不动 `AppLayout`**。参考图里还有「工作台」分组标题、侧栏底部「Agent 服务运行中」、顶栏面包屑「系统设置 › 模型提供商」、右上角头像 —— 这些属于**全局外壳**，会同时影响「Agent 预算助手」「设备映射规则」「耗材映射规则」三个页面，本轮明确不做
- ❌ 不改任何后端端点 / schema / provider 列表
- ❌ 不改 masked key 的**传输语义**（未改动则传空串保留原值）
- ❌ 不引入 UI 组件库 / CSS 框架 / 图标库
- ❌ 不新增前端测试框架，不跑 `vite build`

---

## 2. 现状关键事实（本设计的地基）

| # | 事实 | 依据 |
|---|---|---|
| F1 | antd **6.3.7**，全库**没有** `ConfigProvider`，使用默认主题 | `frontend/package.json:16`；全库搜索 `ConfigProvider` 无结果 |
| F2 | `agentPage.css` 在 `main.jsx` 全局引入，规则以 `.ant-layout` 为前缀 ⇒ **对设置页同样生效** | `main.jsx:5`；`agentPage.css:8-236` |
| F3 | 其中 `.ant-layout .ant-card` 给卡片加了 **半透明玻璃拟态 + 入场位移动画** | `agentPage.css:16-28` |
| F4 | 主按钮被全局定为渐变 `#3b7ac0 → #2f6fb2`，圆角 8，hover 上浮 1px | `agentPage.css:41-68` |
| F5 | 输入框/下拉圆角 8、focus 蓝光 `0 0 0 3px rgba(47,111,178,.12)` 由全局提供 | `agentPage.css:217-231` |
| F6 | 后端 provider 共 **8 个**，字段 `id / name / default_base_url / default_model / description` | `backend/app/api/settings.py:38-71`；`app/agent/llm_config_schemas.py` 的 `LLMProviderInfo` |
| F7 | 用户从未配置时，`GET /active` 返回**全空对象**（`provider=""`，非 404） | `settings.py:112-113` |
| F8 | `api_key_masked` 由后端生成：`plain[:6] + "***" + plain[-6:]`；长度 ≤8 时返回 `"***"` | `settings.py:76-82` |
| F9 | `PUT /active` 语义：同 provider 复用旧记录；`api_key` 为空串则**保留旧 key**；新 provider 且无 key ⇒ 400「请填写 API Key」（`ollama` 除外） | `settings.py:190-213` |
| F10 | 页面级 CSS 的引入方式是组件顶部 `import '../xxx.css'` | `BudgetEditorPage.jsx:10` |
| F11 | 纯 `div` + 类名做卡片已有先例，样式与本次目标视觉一致 | `budgetEditor.css:37-44` 的 `.budget-section` |

**F3 是本设计最关键的约束**：它直接把"用不用 antd `Card`"这个选择定了下来（见 D2）。

---

## 3. 决策记录

| # | 决策 | 理由 |
|---|---|---|
| **D1** | 只改设置页内容区，`AppLayout` 一行不动 | 用户裁定；外壳改动会波及另 3 个页面 |
| **D2** | 卡片用**纯 `div` + CSS 类**，**不用 antd `Card`** | ① 规避 F3 的玻璃拟态与入场动画（参考图卡片是实心白、无动画）；② 参考图卡片没有 `Card` 的 head 分隔线结构；③ 与 F11 的既有做法一致 |
| **D3** | 抽纯函数 `frontend/src/lib/providerMeta.js` | 括号拆标签是本次唯一的新逻辑，抽出来可脱离 React 单独验证；符合项目「纯函数层」惯例（`services/preview_rows.py`、`lib/rowOps.js`） |
| **D4** | 全量渲染后端返回的 8 个 provider，**零后端改动** | 用户裁定 |
| **D5** | 标签从 `description` 括号内派生；**副标用去掉括号后的剩余文本** | 若副标直接用 `description` 原文，标签会成为它的子串 ⇒ 同一句话渲染两遍 |
| **D6** | 右栏列表可点击切换；`当前` chip 标「已保存」项，高亮标「表单在编」项 | 用户裁定；两个状态来源不同，必须能同时表达 |
| **D7** | 测试结果用操作条内联 chip，表单变更时清除 | 用户裁定 |
| **D8** | 主按钮沿用项目蓝灰渐变，本页**不覆盖** | 用户裁定；与其它页面视觉统一 |
| **D9** | 右栏为**三张独立白卡片** | 用户裁定 |
| **D10** | 把「key 是否改动过」的判据从 `includes('***')` 改为 `值 === activeConfig.api_key_masked && activeConfig.api_key_set` | 现存判据会误伤"真含 `***` 的 key"；这段代码本次本来就要重写，属于"顺手修掉正在改的代码里的缺陷"。**若认为超出范围可在 spec review 时否决** |

---

## 4. 页面结构与组件边界

### 4.1 结构

```
div.settings-page                                    ← CSS 作用域根；max-width 1120px 居中
├─ header.settings-page__header
│   ├─ h1「模型提供商配置」
│   └─ p 「为 Agent 选择推理服务商，并配置访问凭据与默认模型。」
├─ div.settings-page__notice                          ← 蓝色提示条
│   切换模型提供商后，下次 Agent 请求立即生效，无需重启服务
└─ div.settings-page__grid                            ← 双列：main 1fr / side 340px
    ├─ section.settings-page__card（左栏，表单）
    │   ├─ Form：
    │   │   ├─ 提供商      Select（下拉项富渲染：名称 + summary + tags）
    │   │   ├─ API Key     Input.Password（仅 antd 自带眼睛）
    │   │   ├─ Base URL(14) │ 模型(10)
    │   │   └─ 操作条：测试连接 · 保存配置 · [测试结果 chip]  ┊（右）[当前激活 chip]
    └─ aside.settings-page__side
        ├─ 卡片一「当前激活」  [已生效 chip] + 提供商 / 模型 / Base URL 三行
        ├─ 卡片二「可用提供商」8 项可点击列表
        └─ 卡片三「配置说明」  3 条编号说明
```

### 4.2 文件与职责

| 文件 | 职责 | 动作 |
|---|---|---|
| `frontend/src/pages/SettingsPage.jsx` | 数据加载 / 保存 / 测试 + 布局编排 | **重写** |
| `frontend/src/lib/providerMeta.js` | `parseProvider(provider)` → `{ summary, tags }`，纯函数、无 React 依赖 | **新建** |
| `frontend/src/settingsPage.css` | 全部新样式，**每条规则以 `.settings-page` 为前缀** | **新建** |

不拆 `ProviderForm` / `ActiveConfigPanel` 等子组件：这两个块的职责就是"渲染"，没有独立状态或可测逻辑，拆了只是为了拆。`SettingsPage.jsx` 重写后预计 380 行上下，与 `BudgetWorkbook.jsx` 量级相当，可接受。

### 4.3 `parseProvider` 契约

```js
/**
 * 把 provider 的 description 拆成「摘要 + 能力标签」。
 * @param {{ name?: string, description?: string, default_model?: string }} provider
 * @returns {{ summary: string, tags: string[] }}
 */
export function parseProvider(provider)
```

规则：

1. 用 `/[（(]([^）)]*)[）)]/g` 抽取**所有**括号内容（半角 `()` 与全角 `（）` 都吃）→ `tags`；逐项 `trim`，丢弃空串
2. `summary` = `description` 去掉上述匹配段后，把连续空白归一，**再去掉首尾残留的分隔符**，最后 `trim`
   - 首尾残留是必须处理的一步：`"A (甲) · (乙)"` 只做空白归一会得到 `"A ·"`，悬空分隔符在界面上可见
   - **权威分隔符集合**（实现里的字符类以此为准）：空白、`·`、`、`、`,`、`，`、`/`、`|`、`-`
   - 不做括号配对解析：`"A (B (C))"` 会得到 `tags: ["B (C"]`，且**摘要尾部会留下一个悬空的 `)`**（`"A )"`）。**嵌套括号属非目标**，不要当 bug 修（真实 8 条数据均为单层括号）
3. `summary` 为空 ⇒ 回退 `default_model || name || ''`
4. `description` 为空 / 非字符串 ⇒ `{ summary: default_model || name || '', tags: [] }`
5. 纯函数：不修改入参，无副作用
6. `BRACKET_RE` 是模块级带 `g` 的共享实例，**只允许**用 `matchAll` / `replace`。**不得**对它调 `.test()` / `.exec()` —— 那会留下非零 `lastIndex`，而 `matchAll` 会读取它，导致后续匹配静默漏掉前面的标签

示例（用真实数据）：

| 输入 `description` | `summary` | `tags` |
|---|---|---|
| `OpenAI 官方 (GPT-4o / 4o-mini / o1)` | `OpenAI 官方` | `["GPT-4o / 4o-mini / o1"]` |
| `深度求索 DeepSeek (支持 reasoning_content)` | `深度求索 DeepSeek` | `["支持 reasoning_content"]` |
| `MiniMax M3 (支持 reasoning_content + 流式)` | `MiniMax M3` | `["支持 reasoning_content + 流式"]` |
| `智谱 GLM-4 系列` | `智谱 GLM-4 系列` | `[]` |
| `Moonshot Kimi` | `Moonshot Kimi` | `[]` |
| `阿里通义千问（OpenAI 兼容模式）` | `阿里通义千问` | `["OpenAI 兼容模式"]` |
| `本地 Ollama，无需 API key` | `本地 Ollama，无需 API key` | `[]` |
| `任意 OpenAI 兼容协议端点` | `任意 OpenAI 兼容协议端点` | `[]` |
| `""`（`default_model = "gpt-4o-mini"`） | `gpt-4o-mini` | `[]` |
| `"  (A)  (B)  "`（`default_model = "m"`） | `m`（回退） | `["A", "B"]` |

### 4.4 元信息的三处渲染口径

| 位置 | 主标 | 副标 | 标签 |
|---|---|---|---|
| 左栏下拉**选项** | `name` | `summary` | `tags` |
| 左栏下拉**选中态显示** | `name` | — | — |
| 右栏**列表项** | `name` | `summary` | `tags` |

> 下拉选中态必须保持简洁：`Select` 的 `label` 传纯文本（`name`），富内容用 `optionRender` 渲染选项行。若把 ReactNode 传给 `label`，选中后会把整行富内容回显到触发器里。

---

## 5. 数据流与状态

### 5.1 组件状态

| 状态 | 类型 | 说明 |
|---|---|---|
| `providers` | `LLMProviderInfo[]` | `GET /settings/llm/providers` |
| `activeConfig` | `LLMConfigOut \| null` | `GET /settings/llm/active`；**已保存**的配置，右栏「当前激活」与「当前」chip 的唯一来源 |
| `loading` | bool | 首屏加载 |
| `saving` / `testing` | bool | 按钮 loading |
| `testResult` | `{ok, message} \| null` | 「测试连接」结果 |
| `form` | antd `FormInstance` | `provider` 字段同时驱动左栏下拉与右栏高亮 |

### 5.2 流程

1. **挂载**：`Promise.all([GET /providers, GET /active])`
   - `/active` 有 `provider` ⇒ `setFieldsValue({ provider, base_url, model, api_key: api_key_masked })`
   - `/active` 的 `provider` 为空串 ⇒ **不回填表单**，右栏走空态
2. **选提供商**（左栏 `Select.onChange` **或** 右栏列表 `onClick`）→ 统一走同一个 `selectProvider(id)`：
   ```
   form.setFieldsValue({ provider: id, base_url: p.default_base_url, model: p.default_model })
   ```
   语义：无条件置为该项默认值（沿用现状 `handleProviderChange` 的行为，不做"用户改过就保留"的智能判断）
3. **表单变更**：`Form.onValuesChange` → `setTestResult(null)`（D7）
4. **测试连接**：`validateFields()` → `POST /settings/llm/test`
   - D10 判据命中「key 未改动」⇒ 按现状传 `api_key: ''`。`/test` 端点**没有**「保留旧值」逻辑，会把空 key 判为「缺少 API Key」并返回 `ok:false` ⇒ 失败 chip 如实展示这条信息。**这是既有缺陷，本次不修**，理由与缓解手段见 §10 第 3 条
5. **保存配置**：`validateFields()` → `PUT /settings/llm/active`
   - D10 判据命中 ⇒ 传 `api_key: ''`（后端保留旧 key）
   - 成功 ⇒ toast + 重新 `GET /active` 刷新右栏 + 把 `api_key` 重新填为新的 masked + 清 `testResult`
   - 失败 ⇒ toast 显示后端 `detail`（保持现状）

### 5.3 两个必须区分的状态（易错点）

右栏列表项同时承载两个**来源不同**的状态：

| 视觉 | 来源 | 含义 |
|---|---|---|
| 「当前」chip | `activeConfig.provider` | **已保存生效**的 provider |
| 列表项高亮底色 | `form` 里的 `provider` 值 | **正在编辑**的 provider |

改了但没保存时二者不同：**chip 留在旧项，高亮跟到新项**。这是有意的，不是 bug。

---

## 6. 视觉规格

### 6.1 Token（全部对齐项目已有值，不引入新色系）

| 元素 | 规格 |
|---|---|
| 页面底色 | 沿用 `agentPage.css` 的 `.ant-layout` 渐变（`#f7f9fc → #fcfdff`），本页**不自设**背景 |
| 卡片 | `#fff`、圆角 `10px`、`1px solid #e4e8ef`、`box-shadow: 0 1px 2px rgba(30,41,59,.04), 0 1px 4px rgba(30,41,59,.05)`、padding `20px 22px` |
| 文字 | 主 `#1f2d3d` / 次 `#8a94a6` |
| 标题 | h1 `18px / 600`；副标题 `13px / #8a94a6` |
| 提示条 | 底 `#f0f7ff`、边框 `1px solid #d6e7fb`、文字 `#2f6fb2`、圆角 `8`、`InfoCircleOutlined` |
| 「当前」chip | 底 `#f0f5ff` / 字 `#2f6fb2` / 圆角 `999` / `11px` |
| 「已生效」chip | 底 `#f6ffed` / 字 `#52c41a` |
| 测试成功 chip | 底 `#f6ffed` / 字 `#389e0d` |
| 测试失败 chip | 底 `#fff2f0` / 字 `#cf1322`；文案 `max-width 280px` + 省略号，`Tooltip` 给完整错误 |
| 右栏列表项 | padding `10px 12px`、圆角 `8`、hover `#f7fafd`；表单选中态 `#f0f7ff` + `1px solid #cfe3f7`；已保存项左侧 `3px` 蓝色竖条 |
| 「当前激活」三行 | 左标签 `12px #8a94a6`，右值 `13px #1f2d3d`（`base_url` 用等宽字体 `var(--mono)` 并允许换行） |
| 「配置说明」 | 有序列表，序号为圆形数字徽标，`13px`，行高 `1.7` |
| 响应式 | 视口 `< 1100px` ⇒ `.settings-page__grid` 降为单列，右栏折到主卡下方 |

**不重复定义**的部分：按钮圆角/hover/主按钮渐变（F4）、输入框圆角与 focus 蓝光（F5）—— 均由 `agentPage.css` 全局提供。

### 6.2 类名约定

页面内所有类名以 `settings-page` 开头（BEM 风格的 `settings-page__x`）。选择器的**最左侧复合选择器**必须是 `.settings-page*` —— 允许 `.settings-page__notice .anticon` 这类作用域化的 antd 后代写法，但**不允许**以 antd 类名打头的选择器，以此保证样式不外泄。

### 6.3 「配置说明」文案

承接原底部 warning `Alert` 的三条，措辞产品化（信息不丢）：

1. API Key 会被加密存储在本地，不会上传到任何第三方服务
2. 未配置时，系统会回退到环境变量中的默认模型
3. 配置仅对当前登录账号生效，不影响其他用户

---

## 7. 边界与错误处理

| 场景 | 处理 |
|---|---|
| 从未配置过（F7，`provider === ""`） | 右栏「当前激活」显示一句空态文案「尚未配置，保存一次配置后在此显示。」，**不渲染**那三行、也**不显示**「已生效」chip；表单不回填 |
| `GET /providers` 失败 | `message.error`；左栏下拉空、右栏列表走空态文案 |
| `GET /active` 失败 | `message.error`；右栏空态 |
| 加载中 | 左栏卡片内 `Skeleton`（不用整卡 `loading` 遮罩，避免布局跳动） |
| `custom` 提供商 | `default_base_url` / `default_model` 均为空串 ⇒ 切换后两个输入框为空，提交时被既有 `required` 校验拦住（保持现状） |
| `ollama` | 不需要 API Key，`api_key` 维持非必填（保持现状） |
| 保存 400（新 provider 且无 key） | toast 显示后端 `detail`（保持现状） |
| `providers` 返回空数组 | 右栏「可用提供商」显示空态文案，不崩 |

---

## 8. 行为变更清单（相对现状）

| # | 变更 | 类型 |
|---|---|---|
| B1 | 右栏「可用提供商」变为**可点击切换** | 新增交互 |
| B2 | 表单任意字段变化 ⇒ 测试结果 chip **自动清除** | 新增行为 |
| B3 | 原底部 warning `Alert` 三条内容**迁移**到右栏「配置说明」（措辞产品化） | 位置 + 文案 |
| B4 | 去掉冗余的 `<a>显示</a>` 链接，只保留 antd 自带眼睛图标 | 简化 |
| B5 | 页面宽度 `maxWidth: 800` → `1120px` 双列 | 布局 |
| B6 | 「key 是否改动」判据改为与 `api_key_masked` 严格比对（D10） | 健壮性 |

**保持不变**：masked key 传输语义、切换提供商自动填默认 URL/模型、保存成功/失败 toast、字段必填校验、`/test` 的现有行为。

---

## 9. 验收方式

遵循项目惯例（前端零自动化测试框架，且不跑 `vite build`）：

1. **静态检查**：`npx eslint frontend/src/pages/SettingsPage.jsx frontend/src/lib/providerMeta.js` → 0 error（含 `react-hooks` 规则）
2. **纯函数验证**：一次性 node 断言脚本，覆盖 §4.3 示例表的 10 个用例 + 反证（改坏 `parseProvider` 必须让用例失败）→ 验完**删除**脚本
3. **交互验证：入库 e2e 用例** `quota/e2e/test_settings_page.py`，复用既有隔离基建（`quota/e2e/conftest.py`）
   - 隔离后端跑在**副本库**上（`conftest.py:80-110`）⇒「保存配置」只写副本，**真实库零写入**。这消除了本方案唯一的写数据风险，也让用例可以入库而不必"跑完即删"
   - 登录态由 `token` fixture 直接签 JWT（`username=GPDI`）经 `add_init_script` 注入 localStorage，**不需要密码**（`conftest.py:67-77,148-166`）
4. **视觉比对**：e2e 用例产出 `/tmp/settings-page.png` 全页截图，与参考图并排人工比对

| 用例 | 断言重点 |
|---|---|
| T1 加载与当前激活 | 右栏「当前激活」三行值 == `GET /api/settings/llm/active` 真值 |
| T2 右栏点击切换 | 左栏 Select 显示该 provider 名；Base URL / 模型 == 其默认值；「当前」chip 仍在原 provider；被点项带选中类（§5.3） |
| T3 失败结果被编辑清除 | 制造失败 chip（无效 base_url + 掩码 key）⇒ 改 `model` ⇒ chip 消失 |
| T4 保存 + 刷新持久化 | 切 `ollama`（无需 key ⇒ 避开 §7 的 400）保存 ⇒「当前」chip 迁移；reload 后仍生效 |
| T5 视觉回归 | 卡片 `background-color` 为不透明白 + `backdrop-filter: none`（证明 D2 生效）、无横向滚动条、1000px 视口下折为单列 |
| T6 元信息不变式 | **D5 的持久保护**：每个 provider 的标签集合 == `description` 括号内容，且摘要文本**不含**任何标签（防同一句话渲染两遍）。`parseProvider` 的临时 node 用例按 §1.3 不入库，因此 T6 是该纯函数**唯一**的长期回归网——反证时必须能看到它变红 |
| T7 下拉富渲染 | §4.4 三处渲染口径的持久断言：下拉项渲染 name + summary + 标签（证明 antd `optionRender` 真的被调用），且**触发器只显示名称**（证明 `label` 传的是纯文本、没回显富内容） |

---

## 10. 未决 / 已知取舍

1. **全局外壳不做**。参考图里的面包屑、侧栏「工作台」分组、底部「Agent 服务运行中」、右上角头像均属 `AppLayout`，本轮明确排除。若后续要做，需另开一轮 spec（会波及另 3 个页面）。
2. **右栏副标写法与参考图不同**。参考图写的是 `MiniMax-M3 · 流式 + reasoning` 这类"模型名 + 能力"的合成串，但后端没有对应字段，纯前端合成属于编造数据。本设计改用 `description` 去括号后的文本（真实数据）。
3. **「key 未改动」时点测试连接必然失败** —— ✅ **已于 2026-09-17 修复**，见 `specs/2026-09-17-llm-test-stored-key-design.md`（`/test` 现在会回退取该 provider 的已存 key）。以下保留当时的诊断记录供追溯：
   - 现状链路：加载后 `api_key` 字段是 masked 值（F8）⇒ 用户不改它直接点「测试连接」⇒ D10 判据命中 ⇒ 前端传 `api_key: ''` ⇒ `/test` 没有「保留旧值」逻辑 ⇒ 返回 `ok:false`「缺少 API Key」
   - **影响面**：这是**既有缺陷**（现版本行为完全相同），但重构会让它更显眼——反馈从"按钮旁的 Tag"升级成独立 chip 后，用户更容易去点测试按钮
   - **正确修法是后端改动**（`/test` 支持 `api_key` 为空时取该用户已存 key），违反本轮「零后端改动」约束，**不做**
   - **本轮可选的低成本缓解**：失败文案为「缺少 API Key」时追加一句「未修改 Key 时需重新输入完整 Key 才能测试」。纯前端、零风险；不做也可以
4. **右栏会变长**。8 个 provider（参考图只画了 4 个）会让右栏明显高于左栏。首版不做限高滚动，先看实际观感。
5. **`optionRender` 在 antd 6 的可用性需在实施时核实**（若不可用，退化为把 `name` 与 `summary` 拼成纯文本 `label`）。

---

## 11. 执行记录

### Task 1 — `parseProvider` 纯函数

- 临时 node 用例 **20 条全过**（计划初版写"14 条"是数错了：8 条参数化 + 9 条独立 = 17，本版又补 3 条 = 20）
- ⚠️ 反证：**计划原本指定的反证方式咬不住** —— 把 `.replace(BRACKET_RE, ' ')` 的 `' '` 改成 `''`，在用例集上与正确实现**语义等价**（`trim()` 会吃掉边缘空格），跑出 0 FAILED。换成"`summary = description`（原文当摘要）"后 **11 条 FAILED**，反证才成立
- eslint 0 error；`\p{L}` 未触发解析问题，**未降级实现**
- 规格审查抓到 1 处 **design ↔ plan 不一致**：设计 §4.3 要求"残留的 `·、,/` 归一"，而计划代码只做了空白归一（`'A (甲) · (乙)'` → `"A ·"`，悬空分隔符在 UI 上可见）⇒ 补首尾清理
- 质量审查又抓到**尾部字符类漏了半角 `,`**（`"支持流式, (实验)"` → 残留尾逗号）⇒ 收敛为具名常量 `EDGE_LEADING_RE` / `EDGE_TRAILING_RE`，并在注释里写明"改一处必须改两处"
- 🔴 该模块的临时用例按 §1.3 **不入库**；它的长期回归保护是 Task 4 的 **T6**

### Task 2 — `settingsPage.css`

- 纯样式，**无独立验证**（eslint 不解析 `.css` —— 实测对本文件是"零覆盖"，不是"通过"）。与计划逐字一致；**47 条规则全部以 `.settings-page` 作用域化**；postcss 解析通过；与 `agentPage.css` 的选择器集合互斥（不会互相压过）；与 `budgetEditor.css` 的 `.budget-section` 逐值一致（4 项，padding 不在声称范围）
- 质量审查用**真实 Chromium 对照实验**（A/B/C/D 四个变体）抓到 2 处真实失效：
  1. `.chip--fail` 的 `text-overflow: ellipsis` 在 `inline-flex` 下**不生效**（只硬裁切，把错误信息截成半词）⇒ 改为由子元素 `.settings-page__chip-text` 承担三段式
  2. `.provider-item:hover` 特异性 (0,2,0) 压过 `--selected` (0,1,0) ⇒ **鼠标悬停时"正在编辑"的高亮消失**，直接破坏 D6/§5.3 的语义 ⇒ 补 `--selected:hover`
  - 另补 `:focus-visible` 焦点环（与 `agentPage.css` / `budgetEditor.css` 的既有做法一致）
  - 这两条都写进了 T2/T3 的持久断言

### Task 3 — `SettingsPage.jsx` 重写

- eslint 0 error。**必须偏离计划一处**：计划代码首行 `import React, { ... } from 'react'` 中 `React` 未被引用 ⇒ `no-unused-vars` error（本仓库用 vite 的 automatic JSX runtime）⇒ 删掉默认导入。全仓另有 15 条同类存量错误，**未顺手清**
- `optionRender` 核实结论：**存在且真的被调用**。但计划给的那条 grep 路径是错的 —— antd 6 已把 `rc-select` 换成 `@rc-component/select`，且 **`grep` 一个不存在的文件会静默返回空 + exit 0**，极易被误读成"该 API 不存在"而错误地走退路。**实装 antd 版本是 6.4.3**（`package.json` 写 `^6.3.7`，caret 漂移）
- Step 3 的目视 7 项用一次性 Playwright 脚本提取客观指标：**22/22 通过**（双列栅格、当前激活与 API 逐字一致、8 个 provider + 「当前」chip + 左蓝竖条、点击联动含 chip 不迁移、卡片实心白且 `backdrop-filter: none`、无横滚、1000px 视口折单列、`pageerror` 为 0）
- 质量审查抓到 **1 处真实路径缺口**：`selectProvider` 走 `form.setFieldsValue`，而它是 `source:'external'`、**不触发 `onValuesChange`** ⇒ "从右栏点击切 provider"这条路径上测试结果会残留（B2 的语义在右侧路径失效）⇒ 显式补 `setTestResult(null)`
- 顺带修：保存成功后二次 `GET /active` 失败时**不再误报"保存失败"**（保存其实已生效，误报会让用户重复操作）
- 审查还查出**计划里的 e2e 选择器已过期**：`.ant-select-selection-item` 在 antd 6 单选态**不存在** ⇒ T2 会超时失败 ⇒ 改为 `.ant-select-content`

### Task 4 — e2e 入库 + 视觉比对

- `quota/e2e/test_settings_page.py`：**7 用例全过**（约 9 秒，含隔离前后端启动）
- 两条反证都真跑过、都成立，且都已还原（还原后全量 **7 passed**）：
  - **A**（禁用 `onValuesChange`）⇒ `test_failed_test_result_cleared_by_edit` **FAILED**：`assert 1 == 0`（失败 chip 残留）
  - **B**（把摘要改成 `description` 原文，即 D5 回归）⇒ `test_provider_meta_invariants` **FAILED**：`openai: 摘要 "OpenAI 官方 (GPT-4o / 4o-mini / o1)" 含标签 "GPT-4o / 4o-mini / o1"`
- **真实库零写入**：`data/quota.db` 的 mtime 停在 `18:29:54`，而 e2e 在 `18:38` 之后跑了两轮 ⇒ 隔离生效（8000 上的常驻后端进程年龄 5h32m，与本次无关）
- 视觉：`/tmp/settings-page.png`（full_page，1700×1000 视口）与 §6 逐块一致 —— 页头 / 蓝色提示条 / 双列 / 右栏三卡（当前激活 + 「已生效」chip、8 个可用提供商含摘要与标签 chip 及「当前」标记与蓝竖条、配置说明带圆形序号）/ 操作条右侧「当前激活 · ollama / llama3.1」
- **与参考图的已知差异**：① 主按钮沿用项目蓝灰渐变（用户已拍板；参考图是亮蓝）；② 参考图的"可用提供商"只画了 4 项，实际渲染 8 项 ⇒ 右栏明显高于左栏
- `quota/e2e/README.md` 无"用例文件清单"，但新增了一节「设置页（`/settings`）的断言口径」，把本轮踩到的 3 个硬坑（antd 6 类名、`setFieldsValue` 不触发 `onValuesChange`、`inline-flex` 省略号）记进去供后续写用例参考

### 最终审查后的断言加强（同批交付，非新功能）

最终整体审查（spec 目标逐条核对 + 跨文件类名/testid 闭环 + "写了不生效"同类扫描 + 逐提交查夹带）结论为**可交付、无 Critical、无阻塞**，但指出 3 处**断言强度**缺陷（同族：断言看起来做了其实咬不住 —— 与本批已抓到的 3 处失效代码是同一类病），已当场补强：

1. **T1** 原来只断言「提供商」行**非空**（而 provider id 同样非空）⇒ 改为与该 provider 的 `name` 真值比对
2. **T6** 原来用 `if summary_el.count():` 包住摘要断言 ⇒ 摘要行若因拼写/条件写错而不再渲染，用例会**静默跳过、照样全绿** ⇒ 改为无条件 `assert count() == 1`；并在**下拉项上补同款 D5 断言**（原来 T7 只断言标签**个数**，若在 `optionRender` 里渲染 `description` 原文不会变红）
3. **T3** 的省略号断言补 `white-space: nowrap` —— 少了它文本会折行、省略号消失，而原来那三项**依然成立**
4. 新增 **T8**：守护 §1.3「不改 masked key 传输语义」+ B6/D10。
   **关键洞察**：掩码对自己是**幂等**的（`_mask_key` 对掩码再算一次结果相同）⇒ "保存后掩码没变"这类朴素断言，在"把掩码当明文提交"的回归下**照样通过**；唯一确定的证据是后端的空 key 分支（`/test` 收到空 key 直接返回「缺少 API Key」）。
   反证已做：把 `isKeyUnchanged` 改成恒 `false` ⇒ **T8 FAILED**（30s 超时 —— 掩码被当真 key 发去了真实 OpenAI 端点而未返回）
5. 补 `autouse` fixture：每条用例跑完断言 `page.page_errors == []`（沿用本目录既有约定；此前只在 Task 3 的一次性目视里查过）
6. T7 docstring 显式声明"依赖副本库存在 active 配置"（消除单跑时的隐性顺序耦合）

加强后全量 **8 passed**。另修正一处我自己的笔误：下拉项摘要是 `.settings-page__option-summary`，与右栏的 `.settings-page__provider-summary` 是**两个类名** —— 写错的断言先失败了一次，恰好反证它真的在检查东西。

审查提到的其余 Minor **有意不修**并记录在此：M2（下拉行在极窄宽度下可能被 antd 的 `textEllipsis` 静默裁切，当前 8 条文案放得下）、M7（首屏加载后的初始高亮未被直接断言，可由 T7+T2 传递推出）、M8（列表项缺 `aria-pressed`/`aria-current`，设计未要求）。

### 未验证 / 已知取舍

- 触屏返回手势、`replaceState` / `navigate(x, {replace:true})` 的离开拦截不在本次范围（属既有 P1 边界）
- §10.3 的既有缺陷（未改 API Key 时点「测试连接」必然 `ok:false`）**未修**；本轮也**未加**"需重新输入完整 Key"的文案缓解（spec 标为可选）
- 已知 Minor 未修：M2（首屏加载期间右栏会先闪一下空态）、M3（`Promise.all` 把两个请求绑成一体，任一失败两边都空）、M5（切 provider 不重置 `api_key` 字段，既有取舍）
- 视觉比对是**基于截图与设计逐块人工核对**，未做像素级 diff
- `quota/data/quota.db` 在工作区仍为 `M`（常驻后端进程所写），**未提交、未 stash**

### 独立复核（并行复跑）

本节是 e2e 用例入库之后的一次**独立复跑**记录（同一 Task 由另一实施者并行实施、并先提交了用例文件与其断言加强，故不重复上文叙述）。它补齐上文未覆盖的两项计划要求，并对已提交的产物做交叉印证。

- **最终产物**（`596409e`，即断言加强后的 8 条用例）：全量 **8 passed in 11.98s**。
- **加严前的 7 条版本**（按计划逐字入库的那版）：全量 **7 passed in 9.03s**，与上文一致。
- **反证 A 复核**（删掉 `Form` 的 `onValuesChange={() => setTestResult(null)}`）：
  `test_failed_test_result_cleared_by_edit` **FAILED**，报在**路径一**（`test_settings_page.py:123`：`assert 1 == 0`）。
- **反证 B 复核**（`providerMeta` 的 summary 改成 `const summary = description;`）：
  `test_provider_meta_invariants` **FAILED**：
  `openai: 摘要 "OpenAI 官方 (GPT-4o / 4o-mini / o1)" 含标签 "GPT-4o / 4o-mini / o1"`。
- **反证 C（本次补做）**（删掉 `selectProvider` 里显式的 `setTestResult(null)`）：同一用例 **FAILED**，
  报在**路径二**（`test_settings_page.py:130`：「右栏点击切 provider 后测试结果应被清除」→ `assert 1 == 0`）
  ⇒ **T3 的两条路径各有独立保护**，不是一条断言顺带覆盖另一条。
  三条反证均已还原；还原后 `git diff` 对 `SettingsPage.jsx` / `providerMeta.js` 为空，且全量复跑通过。
- **Task 1 反证时 FAILED 的 11 条用例名**（上文只给了条数）：`description: OpenAI 官方 (GPT-4o / 4o-mini / o1)`、
  `description: 深度求索 DeepSeek (支持 reasoning_content)`、
  `description: MiniMax M3 (支持 reasoning_content + 流式)`、
  `description: 阿里通义千问（OpenAI 兼容模式）`、`多个括号都抽成标签`、`全角括号`、
  `摘要被括号吃光 -> 回退 default_model`、`括号内为空 -> 忽略该标签`、
  `括号摘除后残留的分隔符要去掉`、`整句只剩分隔符 -> 回退`、
  `括号紧贴非空白字符时不应把两侧文本粘起来`。
  （计划 Task 1 Step 5 的 "Expected: **8 条 FAILED**" 与实测的 11 条不符，以实测为准。）
- **`react-hooks/set-state-in-effect`**（计划 Step 8 第 3 项要求写明的结论）：**未出现**。
  `npx eslint src/pages/SettingsPage.jsx src/lib/providerMeta.js` 无输出（0 error）；effect 体内没有同步
  setState（刻意省掉 `setLoading(true)`，改由 state 初值表达），全文件无 `eslint-disable`。
- **真实库零写入的交叉判据**：`md5sum quota/data/quota.db` = `b82f6aae1d8f51a3f38a66c91af9d153`，
  与跑用例前逐字符一致；同时 8000 上的真实后端（pid 58288）全程在跑，而该文件的 mtime 从 `18:29:54` 起
  跨越多次 e2e 运行都未被写过 ⇒ 可以排除"这次变化其实是后端自己写的"，隔离确实生效。
- **仍未验证**：与参考图《模型提供商配置界面_v2》的**像素级**比对 —— 该图**不在仓库内**
  （全仓 png/jpg/jpeg/webp 已搜过）。本轮做的是「`/tmp/settings-page.png` 截图 + DOM 计算样式 ↔ §6 视觉规格」
  的逐条比对：§6 的 9 组规格（卡片 / 页头 / 提示条 / 三种 chip / 列表项与选中态与蓝竖条 / 三行键值 /
  圆形序号 / 窄屏折列 / 不覆盖全局按钮与输入框）**全部相符**。
