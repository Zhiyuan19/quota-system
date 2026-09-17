# 模型提供商模型清单动态化 — 设计

**日期：** 2026-09-17
**状态：** 已确认，待实施
**前置：** `specs/2026-09-16-settings-page-redesign-design.md`（设置页现状）、`plans/2026-09-17-llm-test-stored-key.md`（同页面的上一处改动）
**范围：** 后端新增 1 个纯函数层 + 1 个端点 + 后端测试；前端 1 个控件升级 + e2e。**零 schema 改动、零 DB 改动**

---

## 1. 背景

设置页「模型提供商」的 8 家供应商由 `backend/app/api/settings.py` 的 `LLM_PROVIDERS` **手写硬编码**，每家只有 `default_model` 与 `description` 两个字段承载模型信息。这份清单已严重过时：

| provider | 现 `default_model` | 现状（2026-09-17 核实） |
|---|---|---|
| openai | `gpt-4o-mini`（2024-07） | 当前最新为 `gpt-6-astra`（2026-09-04），跨 5 个大版本 |
| deepseek | `deepseek-chat` | **官方 API 文档已不再列出该标识符**，现为 `deepseek-flash` / `deepseek-v4-pro` |
| minimax | `MiniMax-M3` | 仍是最新（2026-06-01），无需变更 |
| zhipu | `glm-4-plus` | 当前最新为 `glm-5.3`（2026-08-14） |
| moonshot | `moonshot-v1-8k` | 当前为 `kimi-k3`（2026-07-16） |
| dashscope | `qwen-plus` | 百炼已无该别名，现为 `qwen3.8-max` / `qwen3.8-flash` |
| ollama | `llama3.1` | Ollama 库内已 1 年未更新（`qwen3.5` / `gemma4` 为当前热门） |

用户诉求（原话）：

> 到官网去搜，看看官网提供的模型列表最新是什么，都更新列出来，至于选什么模型那是用户自己的选择。

经澄清，用户裁定为三项组合：

1. **展示方式**：「模型」字段改成**可搜索下拉** —— 点开看候选、可搜索、**仍可自由输入**
2. **清单口径**：**仅当前主力**（每家最近 1-2 代）
3. **数据来源**：**动态拉取 models.dev**（复用 hermes 已有集成 + 缓存），从此不再手工维护

---

## 2. 目标 / 非目标

### 目标

- **G1** 「模型」字段可搜索下拉：展示候选、支持搜索、保留自由输入（自定义模型名不被破坏）
- **G2** 候选清单来自 `models.dev` **动态拉取**，不写死在代码里（根治"再次过时"）
- **G3** 每家只列**当前主力**（最近 1 年 + 上限 8 条），清单短、可读、好选
- **G4** 任何失败（网络不可达 / 解析异常 / 未知 provider）都必须**降级为空清单**，前端退化成普通输入框，**绝不阻塞保存**
- **G5** `default_model` 与 `description` 同步刷新到当前主力（静态，见 §4 D10）

### 非目标

- ❌ 不改 `LLMProviderInfo` 结构与 `GET /providers` 端点（新增独立端点，见 §4 D1）
- ❌ 不新增供应商（仍是 8 家），不改 `name` / `default_base_url`
- ❌ 不做后端持久化缓存（复用 hermes 的内存 + 磁盘缓存，见 §4 D2）
- ❌ 不改 `PUT /active`、`POST /test`、`GET /active`
- ❌ 不动 `description` 的"摘要 + 单个 chip"渲染结构（见 §4 D10 理由）

---

## 3. 现状关键事实

| # | 事实 | 依据 |
|---|---|---|
| F1 | 8 家 provider 硬编码在 `LLM_PROVIDERS`，字段为 `id/name/default_base_url/default_model/description` | `backend/app/api/settings.py:39-72` |
| F2 | `LLMProviderInfo` 只有 5 个字段，**没有模型清单容器** | `backend/app/agent/llm_config_schemas.py:6-12` |
| F3 | 「模型」字段是纯文本 `Input`，无任何候选 | `frontend/src/pages/SettingsPage.jsx:237-244` |
| F4 | 点选 provider 时 `selectProvider` 把 `default_model` 预填进「模型」 | `frontend/src/pages/SettingsPage.jsx:73-82` |
| F5 | tag 型 chip 是 `white-space: nowrap`，且 `--tag` **没有** `max-width`/`overflow`/`ellipsis` | `frontend/src/settingsPage.css:99-108,138-141` |
| F6 | e2e 明确断言**不出现横向滚动条** | `quota/e2e/test_settings_page.py:196-198` |
| F7 | e2e 用 `get_by_label("模型", exact=True)` 做 `.fill()` / `.input_value()` | `quota/e2e/test_settings_page.py:88,140` |
| F8 | e2e 的期望值全部由 API 返回驱动（`target["default_model"]`）⇒ 改数据本身不会让它变红 | `quota/e2e/test_settings_page.py:87-88,168,174` |
| F9 | hermes 内置 models.dev 集成：`MODELS_DEV_URL`、`fetch_models_dev()`、`PROVIDER_TO_MODELS_DEV` 映射表 | `backend/app/agent/hermes/agent/models_dev.py:34,142-173,207` |
| F10 | **实测**：后端进程内可 `from app.agent.hermes.agent.models_dev import fetch_models_dev`，返回 220 家；新增进程首次调用耗时 **2.07s**（内存缓存为空时直接走网络，不读磁盘缓存） | 本次实测 |
| F11 | **实测**：8 家所需 models.dev key 全部存在（`openai`/`deepseek`/`minimax-cn`/`zhipuai`/`moonshotai-cn`/`alibaba-cn`/`ollama-cloud`） | 本次实测 |
| F12 | **实测**：本机 `127.0.0.1:11434` 无响应（未运行 Ollama）；models.dev 只有 `ollama-cloud`，**没有本地 ollama** | 本次实测 |
| F13 | `fetch_models_dev()` 内部是同步 `requests.get`，在 async 端点里直接调用会阻塞事件循环约 2s | `models_dev.py:224`（`requests.get`） |
| F14 | e2e fixture：`page` / `api` / `token` / `backend_url` / `frontend_url` | `quota/e2e/conftest.py:141-170` |
| F15 | models.dev 的 `release_date` 存在**两种格式**：`"2026-09-04"` 与 `"2025-09"`（月粒度） | 本次实测（如 `qwen3-next-80b-a3b-instruct`） |

---

## 4. 决策

| # | 决策 | 理由 |
|---|---|---|
| **D1** | **新增独立端点** `GET /api/settings/llm/providers/{provider_id}/models`，**不扩展** `GET /providers` | ① models.dev 全量 4.6MB + 首次 2s（F10），塞进首屏会让设置页白屏 2s；② 按需拉取只在用户点开下拉时付出代价；③ 不动 `LLMProviderInfo` ⇒ 零回归面 |
| **D2** | 复用 hermes 的 `fetch_models_dev()`，不自写拉取 | 用户裁定；它已实现内存缓存（1h）+ 磁盘缓存 + 原子写，自写是重复造轮子 |
| **D3** | 端点内用 `asyncio.to_thread(...)` 包裹调用 | F13：同步 `requests` 阻塞事件循环 2s，会把整个后端的其他请求一起卡住 |
| **D4** | 筛选规则（§5.2 精确定义）作用于"最近 1 年 + 上限 8 条" | 用户裁定"仅当前主力"；实测产出见 §5.3 |
| **D5** | **国内站优先**映射：`minimax→minimax-cn`、`zhipu→zhipuai`、`moonshot→moonshotai-cn`、`dashscope→alibaba-cn` | 本项目的 `default_base_url` 全部指向国内站（`api.minimaxi.com` / `open.bigmodel.cn` / `api.moonshot.cn` / `dashscope.aliyuncs.com`）⇒ 清单必须取国内站，否则会出现"列了模型但该站点没有" |
| **D6** | `ollama` **不走 models.dev**（只有 `ollama-cloud`，与本地库不是一回事，F12），改走本地 `GET {base_url去掉/v1}/api/tags`，失败则兜底静态列表 | 设置页要回答的是"**我本地装了什么**"，`ollama-cloud` 答不了 |
| **D7** | `custom` 与未知 provider：`custom` 返回空清单（语义上就没有候选）；**未知 provider 返回 404** | 两者语义不同：`custom` 是合法 provider 但无候选；未知 id 是客户端错误 |
| **D8** | 拉取/解析失败一律返回 **HTTP 200 + 空列表 + `source` 标注**，**不返回 5xx** | G4：候选是"锦上添花"，拿不到候选不该让用户看到红色报错，更不该阻塞保存 |
| **D9** | 前端「模型」用 antd `AutoComplete`（**不是** `Select showSearch`） | 需求同时要求"看候选"与"自由输入"。antd 6 的 `Select` 默认不吃任意输入，要开 `tags` 模式才能自由输入，而 `tags` 会渲染成可删除标签、语义错位；`AutoComplete` 原生就是"输入框 + 建议列表" |
| **D10** | `default_model` / `description` **静态刷新**，且 `description` 只放**短名单**（≤32 字符），不塞完整清单 | F5+F6：完整清单塞进单个 chip 会撑破右栏并触发横向滚动，直接把既有 e2e 打红。完整清单的呈现归「模型」下拉，chip 保留"一句话摘要"职责 |
| **D11** | 前端候选**按 provider 缓存**于组件 state，同一 provider 不重复请求 | 避免反复点开下拉造成重复 2s 等待 |
| **D12** | 后端测试**不依赖网络**：monkeypatch `fetch_models_dev`，筛选逻辑用合成数据 | models.dev 在本机可达但 CI/离线环境不保证；测试必须确定性 |

---

## 5. 逻辑设计

### 5.1 新增 `backend/app/services/provider_models.py`（纯函数层）

```python
# 本项目 provider id → models.dev provider key（D5：国内站优先）
PROVIDER_TO_MODELS_DEV_KEY = {
    "openai": "openai",
    "deepseek": "deepseek",
    "minimax": "minimax-cn",
    "zhipu": "zhipuai",
    "moonshot": "moonshotai-cn",
    "dashscope": "alibaba-cn",
    # ollama 走本地 API（D6），custom 无候选（D7）
}

# models.dev 里同一站点混装了第三方模型，需按前缀过滤
NAME_PREFIX = {
    "zhipu": "glm",      # zhipuai 站点含 glm-* 与视觉/图像模型
    "moonshot": "kimi",  # moonshotai-cn 站点含 kimi-*
    "dashscope": "qwen", # alibaba-cn 站点含 deepseek-v4-pro / glm-5.3 / kimi-k3 等第三方托管模型
}

MAX_MODELS = 8
WINDOW_DAYS = 365

@dataclass
class ProviderModels:
    """清单结果。source 让前端/测试能区分"真候选"与"降级"。"""
    models: list[str]
    source: str   # "models_dev" | "ollama_local" | "ollama_fallback" | "none"

def list_provider_models(provider_id: str) -> ProviderModels: ...
```

`list_provider_models` 流程：

1. `ollama` → `_list_ollama_local_models()`（§5.4）
2. `custom` / 不在映射表 → `ProviderModels([], "none")`
3. 其余 → `fetch_models_dev()` 取该 key 下的 `models`，逐条过 §5.2 筛选，排序取前 8 → `ProviderModels(hits, "models_dev")`

**任何异常**（网络、KeyError、结构变化）→ log warning + `ProviderModels([], "none")`（D8）。

⚠️ **命名**：纯函数是 `list_provider_models`，端点函数是 `get_provider_models`（§5.5）—— 两者**不得同名**，否则 import 后互相遮蔽。

### 5.2 筛选规则（精确定义，供实现与测试对齐）

对 `models.dev` 的每个 `(model_id, entry)`，**全部满足**才保留：

| 条件 | 判据 |
|---|---|
| C1 支持工具调用 | `entry["tool_call"] is True` |
| C2 输出含文本 | `"text" in entry["modalities"]["output"]` |
| C3 未退役 | `entry.get("status","").lower()` 不在 `{"deprecated","retired"}` |
| C4 非对话类别 | `model_id` 不匹配 `embed\|rerank\|tts\|whisper\|transcri\|moderation\|image\|video\|audio\|realtime\|ocr\|asr\|speech\|music\|voice\|dall\|sora\|vision\|-vl\|\dv`（大小写不敏感） |
| C5 名字前缀（仅限配置了前缀的三家） | `model_id.lower().startswith(NAME_PREFIX[pid])` |
| C6 名称不含 `preview` | 预览版不作为"主力"候选 |
| C7 时间窗 | `release_date >= today - 365d` |
| C8 上限 | 按 `release_date` 倒序取前 `MAX_MODELS` |

**⚠️ C7 的实现陷阱（F15）**：`release_date` 同时存在 `"2026-09-04"` 与 `"2025-09"` 两种粒度。字典序比较是**逐字符**的，所以精确条件是：

- **年份不同**时，差异在更靠前的字符上就已分出，长度根本不参与 ⇒ `"2026-09"` vs `"2025-09-17"` **本来就没问题**
- **年份与月份都相同、且 cutoff 恰好是某月 01 日**时，才会出现 `"2025-10" < "2025-10-01"` 为真（短串更小）⇒ 本应保留的记录被误判为过期

实现必须先把 `"YYYY-MM"` 规范化为 `"YYYY-MM-01"` 再比较。

🔴 **这个精度条件直接决定守护用例怎么取值 —— 实测踩过**：最初把用例写成 `release_date="2026-09"` + `cutoff=2025-09-17`（跨年），反证时**没有变红** ⇒ 那是一条**恒真**用例、护栏形同虚设。正确取法是让 cutoff 落在月初：`today=2026-10-01` ⇒ `cutoff=2025-10-01`，配 `release_date="2025-10"`。

### 5.3 规则实测产出（2026-09-17，供审阅）

| provider | 命中数 | 清单 |
|---|---|---|
| openai | 8 | `gpt-6-astra`, `gpt-5.6-terra`, `gpt-5.6-sol`, `gpt-5.6-luna`, `gpt-5.6`, `gpt-5.5-pro`, `gpt-5.5`, `gpt-5.4-nano` |
| deepseek | 3 | `deepseek-v4-flash`, `deepseek-flash`, `deepseek-v4-pro` |
| minimax | 7 | `MiniMax-M3`, `M2.7-highspeed`, `M2.7`, `M2.5-highspeed`, `M2.5`, `M2.1`, `M2` |
| zhipu | 8 | `glm-5.3-flash`, `glm-5.3`, `glm-5.2`, `glm-5.1`, `glm-5`, `glm-4.7-flashx`, `glm-4.7-flash`, `glm-4.7` |
| moonshot | 4 | `kimi-k3`, `kimi-k2.7-code-highspeed`, `kimi-k2.7-code`, `kimi-k2.6` |
| dashscope | 8 | `qwen3.8-flash`, `qwen3.8-max`, `qwen3.7-flash`, `qwen3.7-plus`, `qwen3.7-max`, `qwen3.6-flash`, `qwen3.6-plus`, `qwen3.5-flash` |

已知冗余（可接受，见 §9）：`deepseek-flash` 与 `deepseek-v4-flash` 是同一底模的新旧名；`gpt-5.6` 与 `gpt-5.6-sol` 同族。

### 5.4 Ollama 特例（D6）

```
base_url 默认 "http://localhost:11434/v1"
  → 去掉结尾 "/"，再去掉结尾 "/v1"
  → 拼 "/api/tags"
  → GET，读 data["models"][*]["name"]
```
- 超时 3s；任何异常 → 兜底静态列表 `["qwen3.5", "gemma4", "gpt-oss:20b"]`
- ⚠️ **本机无 Ollama（F12）⇒ 该路径无法端到端验证**，只能靠 mock 单测 + 反证覆盖（§6.1），如实标注见 §9
- 🔴 **实测修正（2026-09-17 代码审查）**：`base_url` **端到端从未被传递** —— 端点的形参只有 `provider_id`，前端也不传，所以恒走 `OLLAMA_DEFAULT_BASE_URL`；`list_provider_models(provider_id, base_url=...)` 的这个参数只有纯函数单测在用。**结论：远程 Ollama 场景本轮未实现** —— 用户把 Ollama 装在内网另一台机器（或非默认端口）时，下拉拿到的是 `localhost:11434` 的探测结果（失败即静态兜底）。
  - 若将来要支持：**不能只加 `?base_url=`**。该端点**无鉴权**，一旦接受调用方传入的 URL 就变成 SSRF 面（可被指向内网任意地址），必须同时加 `get_current_user` 依赖 + 协议/白名单校验
- 📌 另一处实测修正：本地路径**不套用** `MAX_MODELS`（C8 的"上限 8"是为 models.dev 的"当前主力"启发式定义的，而这里要回答的是"我本地装了什么"，截断会丢信息）

### 5.5 端点

```python
@router.get("/providers/{provider_id}/models", response_model=ProviderModelsOut)
async def get_provider_models(provider_id: str) -> ProviderModelsOut:
    """按需返回该 provider 的候选模型清单。无需登录（与 GET /providers 一致）。"""
    if provider_id not in _PROVIDERS_BY_ID:
        raise HTTPException(404, f"未知的 provider: {provider_id}")
    # D3：fetch_models_dev() 内部是同步 requests，必须挪出事件循环
    result = await asyncio.to_thread(list_provider_models, provider_id)
    return ProviderModelsOut(models=result.models, source=result.source)
```

新增 schema（`llm_config_schemas.py`）：

```python
class ProviderModelsOut(BaseModel):
    models: list[str] = []
    source: str = ""   # "models_dev" | "ollama_local" | "ollama_fallback" | "none"
```

**无需登录**（与 `GET /providers` 一致，它是纯静态元信息）。

### 5.6 前端

`SettingsPage.jsx`：

- 「模型」`<Input>` → `<AutoComplete>`
- 新增 state：`modelOptions`（当前 provider 的候选）、`modelsLoading`
- 触发时机：`selectProvider` 时拉取；聚焦时若未拉过则拉取
- `filterOption`：按输入子串过滤（大小写不敏感）；**空输入展示全部**
- `notFoundContent`：加载中显示 loading，拉取失败显示"未获取到候选，可直接输入模型名"
- 拉取失败 / `models == []` ⇒ 不报错、不阻塞，行为等同普通输入框
- **必须保持** `id="model"` 可被 `get_by_label("模型")` 命中（F7，§7 风险 R1）

### 5.7 `default_model` / `description` 刷新（D10）

| id | 新 `default_model` | 新 `description` | 摘要 ｜ 标签 |
|---|---|---|---|
| openai | `gpt-6-astra` | `OpenAI 官方（GPT-6 Astra / 5.6 系列 / 5.5）` | OpenAI 官方 ｜ GPT-6 Astra / 5.6 系列 / 5.5 |
| deepseek | `deepseek-flash` | `深度求索 DeepSeek V4（Flash / V4 Pro）` | 深度求索 DeepSeek V4 ｜ Flash / V4 Pro |
| minimax | `MiniMax-M3`（不变） | `MiniMax M3（1M 上下文 / M2.7 可选）` | MiniMax M3 ｜ 1M 上下文 / M2.7 可选 |
| zhipu | `glm-5.3` | `智谱 GLM-5.3（1M 上下文 / Flash 版可选）` | 智谱 GLM-5.3 ｜ 1M 上下文 / Flash 版可选 |
| moonshot | `kimi-k3` | `月之暗面 Kimi K3（1M 上下文 / K2.7 Code 可选）` | 月之暗面 Kimi K3 ｜ 1M 上下文 / K2.7 Code 可选 |
| dashscope | `qwen3.8-flash` | `阿里云百炼 通义千问（Qwen3.8 Max·Flash）` | 阿里云百炼 通义千问 ｜ Qwen3.8 Max·Flash |
| ollama | `qwen3.5` | `本地 Ollama（Qwen3.5 / Gemma 4）` | 本地 Ollama ｜ Qwen3.5 / Gemma 4 |
| custom | 不变 | 不变 | — |

约束核验：每条的**括号外文本都不含括号内文本**（满足 e2e `test_provider_meta_invariants` 的 D5 断言），每个 `description` 仅 1 个括号段（1 个 chip），标签长度均 ≤ 32 字符。

**不动的**：`config.py:30` 的回退值 `deepseek-v4-flash`（官方已声明它是旧名但持续可用并路由到 V4.1）—— 属另一处配置，超本设计范围。

---

## 6. 测试设计（分层）

### 6.1 后端 pytest：`backend/tests/test_provider_models.py`（新建）

**全部离线**（D12）：monkeypatch `provider_models.fetch_models_dev`。

| 用例 | 断言 |
|---|---|
| **T1** 筛选规则：合成数据覆盖 C1–C8 每条 | 逐条构造"只违反该条"的样本 ⇒ 该样本被剔除，且**只**被该条剔除 |
| **T2** C7 月粒度（F15） | `release_date="2026-09"` 的样本**必须保留**（若实现用裸字符串比较，本用例 FAILED —— 这是本设计要防的真实 bug） |
| **T3** 上限与排序 | 给 12 条合格样本 ⇒ 只返回 8 条，且严格按 `release_date` 倒序 |
| **T4** 三家前缀过滤（C5） | `alibaba-cn` 下的 `deepseek-v4-pro` / `glm-5.3` / `kimi-k3` **不得**出现在 dashscope 清单里 |
| **T5** 降级：`fetch_models_dev` 抛异常 | 返回 `[]`，**不抛异常** |
| **T6** 降级：返回结构异常（key 缺失 / models 非 dict） | 返回 `[]` |
| **T7** `custom` | 返回 `[]`，且**从不调用** `fetch_models_dev` |
| **T8** Ollama 本地成功 | monkeypatch `httpx.get` 返回 `{"models":[{"name":"a"},{"name":"b"}]}` ⇒ 得 `["a","b"]` |
| **T9** Ollama base_url 推导 | `http://localhost:11434/v1` → 请求 URL 为 `http://localhost:11434/api/tags`（**断言真实请求 URL**） |
| **T10** Ollama 失败兜底 | `httpx.get` 抛异常 ⇒ 返回兜底静态列表（非空） |
| **T11** 端点：正常 | `httpx.ASGITransport` 打真端点 ⇒ 200 + `models` + `source` |
| **T12** 端点：未知 provider | 404 |
| **T13** 端点：降级 | monkeypatch 抛异常 ⇒ **200** + 空列表（不是 500，D8） |

隔离约定：本文件不建 `User` / 不碰 DB（纯函数 + 只读端点），因此不受 `conftest.py` 共享 `DATA_DIR` 影响。

### 6.2 e2e：`quota/e2e/test_settings_page.py` 增补

| 用例 | 断言 | 目的 |
|---|---|---|
| **T-M1** 控件兼容性 | `get_by_label("模型")` 仍能 `.fill()` / `.input_value()` | 守住 F7。**2026-09-17 已实测可用**（见 §7 R1） |
| **T-M2** 下拉可搜索并选中 | 点开「模型」→ 出现候选 → 输入子串过滤 → 选中后 input 值 == 该项 | 守住 G1 正面能力 |
| **T-M3** 自由输入不被破坏 | 手输一个不在候选里的模型名 ⇒ 保存后 `/active` 里就是该值 | 守住"仍可自由输入" |
| **T-M4** 候选拉取失败不阻塞 | `page.route` 把 `/models` 打成 500 ⇒ 仍能手输 + 保存成功 | 守住 G4 |

**回归**：既有 **8 条** settings e2e 必须全绿（F8：期望值由 API 驱动，改 `default_model` 本身不会让它们变红）。⚠️ 换控件**已经**打红过其中的 2 条，但原因不是 R1，而是 `.ant-select-content` 作用域冲突 —— 见 §7 R4。

### 6.3 反证（项目约定：每 Task 收尾必做）

| 反证操作 | 必须变红的用例 |
|---|---|
| 注释掉 C7 的月份规范化 | T2 |
| 去掉 `asyncio.to_thread` 之外的三家前缀过滤 | T4 |
| 把 `list_provider_models` 的 `except` 改成 `raise` | T5 / T13 |
| Ollama URL 推导改成 base_url 直接拼 `/api/tags` | T9 |
| 把 e2e 的 `provider_trigger` 换回全局 `page.locator(".ant-select-content")` | 既有 T2（`test_clicking_side_provider_syncs_form`）与 T7（`test_select_dropdown_rich_render`）—— strict violation |

---

## 7. 边界与错误处理

| 场景 | 处理 |
|---|---|
| models.dev 网络不可达 / 超时 | 返回 `[]`，`source="none"`，前端退化为普通输入框（G4） |
| models.dev 结构改版（key 消失） | 返回 `[]`（同上），不 500 |
| 慢：首次 2.07s（F10） | `asyncio.to_thread`（D3）；前端显示 loading，**不阻塞表单其他操作** |
| 未运行 Ollama（本机现状 F12） | 兜底静态列表，用户仍可手输 |
| 用户把 ollama base_url 指向远程 | ⚠️ **本轮未实现**（见 §5.4 实测修正）：端到端恒走默认 `localhost:11434`，探测失败即静态兜底 |
| `custom` | 空清单，纯手输（语义如此） |
| 未知 provider id | 404 |
| 用户输入任意自定义模型名 | 原样保存（`PUT /active` 不做白名单校验，本设计不改这个行为） |

### 风险

- **R1 —— 已实测排除（2026-09-17）**：antd `AutoComplete` **确实**把 `id` 透传到了内部 `input`，`get_by_label("模型", exact=True)` **仍可用**。证据：`test_failed_test_result_cleared_by_edit` 换控件后**通过** —— 它第 140 行的 `.fill()` 在 strict 模式下必须恰好命中 1 个 input 才会成功。原先担心的"命中 0 个节点 ⇒ 超时"没有发生。
- **R4 —— 换控件引入的新回归面（实测发现，非预期）**：antd 6 的 `Select` 与 `AutoComplete` **都会**渲染 `.ant-select-content`。既有 e2e 有两处用**全局** `page.locator(".ant-select-content")`（`test_settings_page.py:84`、`:298`）⇒ 「模型」一旦从 `Input` 换成 `AutoComplete`，页面上就有 2 个同类元素 ⇒ strict mode violation。实测 `2 failed, 6 passed`。
  - 已实测排除的替代方案：`AutoComplete options={[]} id="model"`（无改善）、改 `Select showSearch`（**更差**：`fill()` 不触发 `onValuesChange`，额外打红 `test_failed_test_result_cleared_by_edit`）
  - 解法：把这两处 locator 收窄到「提供商」表单项作用域（`.ant-select:has(#provider)`）。**断言强度不变** —— 仍然要求触发器只显示名称
- **R2**：models.dev 是社区维护库，国内站的模型可能滞后或缺漏（D5 已按站点取数缓解，但不能消除）。降级路径保证"最坏情况退回手输"。
- **R3**：模型 ID 大小写敏感（如 `MiniMax-M3`）。清单原样透传，不做大小写变换。

---

## 8. 验收

1. 后端新增用例：`cd backend && ./.venv/bin/python -m pytest tests/test_provider_models.py -q` 全过
2. 后端全量不回归：`./.venv/bin/python -m pytest tests/ -q`
3. e2e：`cd quota/e2e && python3 -m pytest test_settings_page.py -q` 既有 8 条 + 新增 4 条全过
4. 每条反证（§6.3）都亲眼看到对应用例 **FAILED**，还原后 `git diff` 干净
5. 真机验证：设置页点开「模型」，能看到当前主力清单并可选中；把 `/models` 打成 500 后仍能手输保存
6. **重启 8000 的常驻 uvicorn**（它不带 `--reload`，不重启则新端点 404 —— 本项目已踩过）
7. 核实一次线上真实响应：`curl /api/settings/llm/providers/deepseek/models` 应含 `deepseek-flash`

---

## 9. 未决 / 已知取舍

1. **Ollama 本地路径无法端到端验证**（F12：本机未运行 Ollama）。只用 mock 单测 + 反证覆盖，**不是**真实验证。如实记录，不得在验收里写成"已验证"。
2. **清单冗余未去重**：`deepseek-flash` / `deepseek-v4-flash` 是同一底模新旧名；`gpt-5.6` / `gpt-5.6-sol` 同族。去重需要额外的别名知识表，收益低，本轮不做。
3. **"最近 1 年 + 上限 8"是启发式**，不是官方口径。OpenAI 产出里含 `gpt-5.4-nano`（低端款）这类噪音；百炼产出里含 `qwen3.6-flash` 等上一代。可接受 —— 目标只是"短且新"。
4. **复用 hermes 内部模块**（`app.agent.hermes.agent.models_dev`）构成耦合：hermes 升级若改其公开函数签名，本设计会失效。属用户裁定的方案（D2）固有代价。
5. **`fetch_models_dev()` 会写 `~/.hermes/models_dev_cache.json`**（跨项目共享缓存文件）。副作用可接受（该文件本就是 hermes 自己维护的）。
6. **models.dev 覆盖不到「自定义」端点**：语义上无候选，本轮就是手输。
7. 不做后端侧结果缓存：`fetch_models_dev()` 自身有 1h 内存缓存，过滤计算成本可忽略；仅在实测发现下拉响应明显偏慢时再补。

---

## 10. 执行记录

**结果：8 个 Task 全部交付。** 后端 **281 passed** / e2e **13 passed**（既有 8 + 新增 5）/ `npx eslint` 0 problems。

### 10.1 Task 逐一

| Task | 提交 | 结果 | 反证（必须变红，全部实测） |
|---|---|---|---|
| 1 控件验证 | `0ad7cfa` `eb5f03a` | e2e 8 passed | 换回全局 locator ⇒ **2 failed** ✅ |
| 2 纯函数层 | `9f3c815` `ea516de` `7a71c24` | 17 passed | 月份规范化 / C5 前缀 / 降级 **三条全 FAILED**（`3 failed, 14 passed`）✅ |
| 3 Ollama | `0527699` | 21 passed | 删 `/v1` 剥离 ⇒ **1 failed** ✅ |
| 4 端点 | `4ec5922` | 24 passed（全量 **281**） | 删 404 分支 ⇒ **1 failed** ✅ |
| 5 前端懒加载 | `be98a24` `482b8d1` | eslint 0；真机 curl 实测 | —（视觉部分见 10.4） |
| 6 静态数据 | `a5b75fa` | 全量 281；e2e 8 passed | 约束核对 + e2e `no_h_scroll` / `meta_invariants` 守住 ✅ |
| 7 e2e 补充 | `9497c16` | 12 passed（4 新增） | `loadModelOptions` 恒 return ⇒ **1 failed** ✅ |
| 审查后修复 | `62fd790` | 后端 281 / e2e **13** | 去掉「命中时还原候选」⇒ 新回归用例 **1 failed** ✅ |

### 10.2 计划有 4 处预测不准（都以实测为准修正，**没有改断言去迁就**）

| # | 计划预测 | 实测 | 处置 |
|---|---|---|---|
| 1 | R1：`get_by_label("模型")` 可能失效（最高风险） | **仍可用**（`id` 透传成功）；真回归是页面上**两个** `.ant-select-content` | 改 Task 1 为 e2e 作用域收窄；spec §7 新增 R4 |
| 2 | C7 用例：裸字符串比较会误杀月粒度 | 该用例**恒真**（跨年取值，长度不参与比较） | 改用 cutoff 落在月初的边界值 |
| 3 | Task 3 Step 2：`2 failed, 2 passed` | **`4 failed`**（兜底用例也依赖 `pm.httpx` 存在） | 更正计划 |
| 4 | Task 4 Step 2：`3 failed` | **`2 failed, 1 passed`**（路由不存在时 FastAPI 也返 404 ⇒ 该用例实现前恒真） | 更正计划 |

另：spec 与 plan 里原先写的"e2e 既有 10 条"是错的，**实际 8 条**（以 `pytest --collect-only` 为准），已全部更正。

### 10.3 代码审查发现并修复的问题

**C1（Critical，实测复现）**：候选缓存只记"拉过"、不存结果，而每次切 provider 都清空候选 ⇒ **切走再切回同一 provider，候选永久为空**。触发路径极普通（点 DeepSeek → OpenAI → DeepSeek）。修法：缓存改为 `Map<providerId, options[]>` **存结果**，并用请求序号 `reqSeqRef` 判定过期响应（同时解决 loading 态错乱与降级 200 被当成成功缓存两个问题）。已补 e2e 回归用例。

| 编号 | 问题 | 处置 |
|---|---|---|
| C1 | 切走再切回候选丢失（缓存语义错） | 缓存存结果 + 请求序号；补回归用例 |
| I1 | `finally` 无条件关 loading ⇒ 后发请求的 loading 被旧请求提前关掉 | 加序号守卫 |
| I2 | 降级 200（`source="none"`）被当成功缓存 ⇒ 整个会话无法重试 | 按 `source` + 非空判定是否入缓存 |
| I3 | T-M4 **恒真**（前端不请求也绿） | 加"端点确实被请求过"断言 + 保存结果校验 |
| I4 | 远程 Ollama 实际未实现（`base_url` 端到端从未传递） | 改文档（§5.4 / §7 已如实标注） |
| S1 | Ollama 本地清单被 `MAX_MODELS` 截断（C8 不该管本地路径） | 不截断 |
| S2 | 兜底列表断言拿常量自比（清空常量仍绿） | 补 `assert result.models` |
| S3 | 模块 docstring 未登记新端点 | 补一行 |
| S4 | `placeholder` / `test_config` 回退值仍是 `gpt-4o-mini` | 同步为 `gpt-6-astra` |

### 10.4 如实记录的未验证项（**不要误读成"已验证"**）

1. **Ollama 本地 HTTP 路径**：本机没有运行 Ollama（`127.0.0.1:11434` 无响应），`ollama_local` 分支**只有 monkeypatch 单测覆盖**，没有真实端到端验证。实测到的只是**降级路径**（`source=ollama_fallback`）。
2. **视觉确认**：候选是否真的弹出、过滤、选中回填已由 e2e 覆盖；但「模型」字段（`.ant-select`）与 Base URL（`.ant-input`）**并排高度是否一致**只有人工目视能发现，**e2e 不覆盖** —— 本轮未做。
3. **远程 Ollama**：本轮未实现（见 §5.4）。
4. `asyncio.to_thread`：加不加它对任何断言结果都无影响（只影响是否阻塞事件循环 2s），**只能靠代码审查守护**，不是测试守护。

### 10.5 真机验证证据

- `GET /api/settings/llm/providers/deepseek/models` ⇒ `{"models":["deepseek-v4-flash","deepseek-flash","deepseek-v4-pro"],"source":"models_dev"}`
- `GET .../providers/__nope__/models` ⇒ **404**；`GET .../providers/custom/models` ⇒ 200 + 空列表（D7/D8 一致）
- `GET /api/settings/llm/providers` ⇒ 8 家的 `default_model` / `description` 均为刷新后的值（约束核对：每条恰 1 个括号段、标签 ≤26 字符、摘要不含标签）

### 10.6 遗留（非阻塞）

- `ProviderModelsOut.source` 现已真正被前端使用（I2 修复时启用），不再是死字段
- 审查还记录了 5 处「子行为无护栏」（C3/C5 的 `.lower()`、C7 空 `release_date` 的隐含行为等），经评估**未补**，留档于此
