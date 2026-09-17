# 前端 E2E（Playwright + pytest）

## 怎么跑

```bash
cd quota/e2e && ./run_e2e.sh              # 全部
cd quota/e2e && ./run_e2e.sh -k delete    # 单条
cd quota/e2e && ./run_e2e.sh -x           # 遇到第一条失败就停
```

首次运行会自动拉起**隔离的**前后端（端口随机），整套约 1–3 分钟。

## 为什么是隔离的

行操作会**真的写库**（插入 / 删除 / 重排）。直接连日常的 8000/5173 会让用例在
**真实数据**上增删行。所以：

1. `data/quota.db` 被**复制**到 pytest 临时目录，隔离后端通过 `DATA_DIR` 指向副本 ——
   **原库全程只读**，跑完 tmp 自动清理。
2. 🔴 隔离**只能靠 `DATA_DIR`**：`app/config.py` 里 `DATABASE_URL` 是由 `DATA_DIR`
   派生的常量，运行时设 `DATABASE_URL` 环境变量**完全无效**。
3. 前端也另起一个 vite，靠 `VITE_API_TARGET` 把 `/api` 代理指到隔离后端。

用例因此可以在副本里"插入 → 断言 → 删除"自由折腾，也允许留下残留（反正在副本里）。

## 🔴 必须是 dev server，不能用 `vite preview`

前端通过 `window.__univerAPI`（`frontend/src/lib/univer/setup.js` 在 DEV 下常驻提供，
spec §8.3 / D11）驱动选区、读单元格。`vite preview` 提供的是**生产构建**，
`import.meta.env.DEV` 为 `false` ⇒ 钩子不存在 ⇒ 用例只会**超时**。
`_wait_univer_api` 对此给了明确的失败文案。

## 依赖

用**系统 python3**（3.10）：它有 `pytest` 与 `playwright`。
`backend/.venv` 里**没有** playwright，不要用它跑 E2E。
本项目刻意**不引入任何新的 Node 依赖**，也没有 pytest-playwright，
所以 `conftest.py` 里自己写了 `pw` / `browser` fixture。

## 登录态是怎么来的

`conftest.py` 用 PyJWT 按后端同构的 payload 签一个 token（`username` 声明即可，
`get_current_user` 按 username 查用户），再由 `add_init_script` 在页面脚本执行前写进
`localStorage`。这样不依赖密码，也不需要 `/auth/login`。

## 与"临时 /tmp 脚本"的区别

以前的验收靠 `/tmp/*.py` 临时脚本，改一次行为就要重写一遍，而且**不留回归保护**
（离开拦截已改四轮、缺陷全是漏测产物）。本目录把它们固化成可重复执行的用例。

## 已知断言口径（Task 4/5 实测，写用例前先读）

- 脏数据时四个行操作按钮**全部 disabled**，且 **antd 的 disabled 按钮吞掉 click**
  （真实鼠标点击派发 0 个 click 事件）⇒ **不要断言 warning toast**，
  断言 `data-testid="row-op-reason"` 的文案 + 按钮禁用。
- 行操作成功后工作簿整体重建 ⇒ **选区被清空**、`record_id` 全部重新生成
  ⇒ 用例要在重新插入/刷新后重新定位行，不能复用旧 id。
- 用 API 造完数据**必须 `reload_workbook`**，否则按旧 coord_map 定位会删错行。
- 删 TEMP 钩子判净时不要用 `grep -c "__wb"`（源码里有既存的 `__wbSentinel`）。

## 设置页（`/settings`）的断言口径（写用例前先读）

- 🔴 **antd 6 单选 Select 的 DOM 类名是 `.ant-select-content`**。旧版的
  `.ant-select-selection-item` 在 antd 6 **只由多选生成** ⇒ 拿它做 locator 会命中
  0 个节点，表现为**超时失败**而不是断言失败（很难看出根因）。
- 🔴 **但设置页上有 2 个 `.ant-select-content`**（「提供商」是 `Select`、「模型」是
  `AutoComplete`）⇒ **不能用全局 locator**（会 `strict mode violation: resolved to 2
  elements`）。要断言提供商触发器用 `test_settings_page.py` 里的 `provider_trigger(page)`。
  同理断言「模型」的候选项必须限定到**可见** dropdown 的 `model_options(page)` ——
  antd 的 Popup 关闭后**仍留在 DOM**（`*-hidden`），全局 `.ant-select-item-option`
  会把上一下拉的隐藏残留项一并计入 `count()`。
- 🔴 **`form.setFieldsValue` 不触发 `Form.onValuesChange`**（rc-field-form 里它是
  `source:'external'`，只有用户操作控件才走 `updateValue`）。所以"程序化改值也要清某个
  UI 状态"的地方，组件必须自己显式做；用例要**分别覆盖**两条路径（用户改字段 / 右栏点击）。
- 🔴 **`inline-flex` 容器上写 `text-overflow: ellipsis` 不生效**（文本成了匿名 flex 项，
  只会在容器边界**硬裁切**）。省略号必须由**子元素**承担 ⇒ 断言要打在子元素的计算值上
  （`textOverflow` / `overflowX` / `minWidth` 三项），不要断言容器。
- ⚠️ **`:hover` 特异性 (0,2,0) 压过 `--selected` (0,1,0)**：要断言"选中态高亮"必须
  **先 hover 再读背景色**，否则这个回归测不出来。
- ⚠️ 保存配置的用例请切到 **`ollama`**：后端允许它没有 API Key（其他 provider 会因
  「新 provider 且无 key ⇒ 400」而失败）。
- T5 会把全页截图写到 `/tmp/settings-page.png`，供与设计稿人工比对（不进仓库）。
