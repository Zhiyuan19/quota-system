# 模型提供商模型清单动态化 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把设置页「模型」字段从纯文本输入框升级为**可搜索下拉**，候选清单由后端**动态从 models.dev 拉取**（仅列当前主力），同时把 8 家 provider 的 `default_model` / `description` 刷新到 2026-09 的当前值。

**Architecture:** 后端新增一个纯函数层 `app/services/provider_models.py`（provider 映射 → 拉取 → 筛选 C1–C8 → 降级），再由 `app/api/settings.py` 暴露一个**无鉴权、按需调用**的端点 `GET /api/settings/llm/providers/{id}/models`。由于 hermes 的 `fetch_models_dev()` 内部是同步 `requests`（首次约 2s），端点用 `asyncio.to_thread` 挪出事件循环。前端把「模型」换成 antd `AutoComplete`，按 provider 懒加载候选并缓存，失败时退化为普通输入框。

**Tech Stack:** FastAPI + Pydantic + httpx（后端测试）、React + antd 6 + axios、Playwright（e2e）、models.dev 注册表（经 vendored hermes 集成）。

**设计依据：** `quota/docs/superpowers/specs/2026-09-17-provider-model-list-design.md`

---

## 文件结构

| 文件 | 动作 | 职责 |
|---|---|---|
| `backend/app/services/provider_models.py` | **新建** | 唯一真源：provider→models.dev 映射、筛选规则 C1–C8、Ollama 本地探测、降级。纯函数，无 FastAPI 依赖 |
| `backend/app/agent/llm_config_schemas.py` | 修改 | 追加 `ProviderModelsOut` |
| `backend/app/api/settings.py` | 修改 | 追加 `GET /providers/{provider_id}/models`；刷新 `LLM_PROVIDERS` 的 `default_model` / `description` |
| `backend/tests/test_provider_models.py` | **新建** | 纯函数层 + 端点的离线用例 |
| `frontend/src/pages/SettingsPage.jsx` | 修改 | 「模型」Input → AutoComplete；候选懒加载 + 缓存 + 失败退化 |
| `quota/e2e/test_settings_page.py` | 修改 | 追加 3 条用例（下拉可用 / 自由输入不被破坏 / 候选拉取失败不阻塞） |

**执行顺序说明：** Task 1 是**风险前置验证**（spec §7 R1）——「模型」换控件后 `get_by_label` 是否仍可用。若 Task 1 失败，Task 5 的方案要改，因此必须先做。

**执行注意（2026-09-17 实测补充，后来的执行者请先读这一段）：**

1. **跑反证时务必加 `PYTHONDONTWRITEBYTECODE=1`**。CPython 的 `.pyc` 用「源文件 mtime（秒级）+ size」判新鲜度，**同尺寸改动 + 同一秒内写回**会被判定为"缓存仍有效"⇒ pytest 加载旧字节码，现象看起来像"用例恒真"或"用例变红"，实为缓存假象。已被咬过一次：把 `MAX_MODELS = 8` 改成 `3`（尺寸不变），restore 后仍报 `assert 3 == 8`。
2. **本计划对 Task 1 / Task 2 有两处预测不准，执行时以实测为准**：
   - Task 1 最初假设「`get_by_label("模型")` 可能失效」—— **实测可用**；真正的回归面是页面上出现**两个** `.ant-select-content`（详见 Task 1 正文）
   - Task 2 的 C7 用例最初是**恒真**的（跨年取值时长度差异根本不参与比较）—— 已修正为 cutoff 落在月初的边界值
3. **已完成进度**（供后续 Task 参考，不要重复做）：
   - Task 1 = `0ad7cfa` + `eb5f03a`
   - Task 2 = `9f3c815` + `ea516de` + `7a71c24`（含代码审查发现的「单条脏 entry 连坐整份清单」修复；测试从 13 条增至 17 条）

---

### Task 1: 验证 AutoComplete 与 `get_by_label("模型")` 的兼容性

**为什么先做这个：** 「模型」换控件会牵动既有 e2e 的定位方式。**已实测（2026-09-17，本 Task 的首轮执行）**：

1. ✅ `page.get_by_label("模型", exact=True)` **仍然可用** —— `AutoComplete` 把 `id` 透传到了内部 `input`。原先担心的"命中 0 个节点 ⇒ 超时"没有发生。
2. ❌ 但出现了**另一个真实回归**：`AutoComplete` 带值时**也会**渲染 `.ant-select-content`，而既有 e2e 有两处用**全局** `page.locator(".ant-select-content")`（`test_settings_page.py:84,298`）⇒ 页面上出现两个同类元素、报 strict mode violation。实测 `2 failed, 6 passed`。

已排除的替代方案（都实测过，别再走）：

| 方案 | 结果 |
|---|---|
| `AutoComplete options={[]} id="model"` | 无效（`1 failed, 1 passed`，与不带 id 相同） |
| 改用 `Select showSearch` | **更差**（`2 failed`）：`fill()` 不触发 `onValuesChange`，`test_failed_test_result_cleared_by_edit` 的"失败 chip 应被清除"也红了 |

⇒ 唯一可行解是**把这两处 locator 的作用域收窄到「提供商」表单项**（Step 3）。这**不是**弱化断言 —— 仍然要求触发器只显示名称。

⚠️ 本文件实际只有 **8 条**用例（不是 10 条），以 `pytest --collect-only` 为准。

**Files:**
- Modify: `frontend/src/pages/SettingsPage.jsx:236-244`
- Modify: `quota/e2e/test_settings_page.py`（新增 `provider_trigger` helper + 两处调用收窄作用域）
- Test: `quota/e2e/test_settings_page.py::test_clicking_side_provider_syncs_form`（既有用例）

- [ ] **Step 1: 把「模型」的 `Input` 换成 `AutoComplete`（暂不带候选）**

先只加 import：

```jsx
import {
  AutoComplete, Button, Col, Form, Input, Row, Select, Skeleton, Tooltip, message,
} from 'antd';
```

（原第 2-4 行的 import 块整体替换为上面的内容。）

再把这段（`frontend/src/pages/SettingsPage.jsx:236-244`）：

```jsx
                <Col xs={24} md={10}>
                  <Form.Item
                    name="model"
                    label="模型"
                    rules={[{ required: true, message: '请填写模型名称' }]}
                  >
                    <Input placeholder="gpt-4o-mini" />
                  </Form.Item>
                </Col>
```

换成：

```jsx
                <Col xs={24} md={10}>
                  <Form.Item
                    name="model"
                    label="模型"
                    rules={[{ required: true, message: '请填写模型名称' }]}
                  >
                    <AutoComplete options={[]}>
                      <Input placeholder="gpt-4o-mini" />
                    </AutoComplete>
                  </Form.Item>
                </Col>
```

- [ ] **Step 2: 起前端（若未起）并跑既有 e2e 的两条相关用例**

先确认服务在跑：

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/docs
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:5173/
```

两条都应输出 `200`。若不是，按 `MEMORY.md`「启动服务」一节拉起。

然后跑：

```bash
cd /home/clawhelper/telechat-latest/quota/e2e && python3 -m pytest test_settings_page.py::test_clicking_side_provider_syncs_form test_settings_page.py::test_failed_test_result_cleared_by_edit -q
```

Expected: **`1 failed, 1 passed`**

- `test_failed_test_result_cleared_by_edit` **通过** ⇒ 它恰好证明了 `get_by_label("模型", exact=True)` 仍可用（第 140 行的 `.fill()` 在 strict 模式下必须恰好命中 1 个 input 才会成功）
- `test_clicking_side_provider_syncs_form` **失败**，报 `strict mode violation: locator(".ant-select-content") resolved to 2 elements` ⇒ 正是 Step 3 要修的回归

- [ ] **Step 3: 把两处 `.ant-select-content` 的作用域收窄到「提供商」表单项**

**3.1 先加 helper** —— 在 `quota/e2e/test_settings_page.py` 的 `open_settings` 函数之后插入：

```python
def provider_trigger(page):
    """「提供商」下拉触发器里的内容元素。

    ⚠️ 为什么不能直接用全局 `page.locator(".ant-select-content")`：
    antd 6 的 `Select`（提供商）与 `AutoComplete`（模型）**都会**渲染这个类名 ⇒
    全局 locator 命中 2 个节点、报 strict mode violation（实测：「模型」字段一旦从
    Input 换成 AutoComplete，test_clicking_side_provider_syncs_form 与
    test_select_dropdown_rich_render 立刻变红）。
    用 `:has(#provider)` 收窄到 provider 那个 Select —— 断言强度不变。
    """
    return page.locator(".ant-select:has(#provider) .ant-select-content")
```

**3.2 改第一处调用** —— `test_clicking_side_provider_syncs_form` 内，紧跟在 `.settings-page__provider-item` 计数断言之后的这一行：

```python
    assert page.locator(".ant-select-content").inner_text().strip() == target["name"]
```

改为：

```python
    assert provider_trigger(page).inner_text().strip() == target["name"]
```

（该行上方原有的 antd 类名注释保留不动。）

**3.3 改第二处调用** —— `test_select_dropdown_rich_render` 末尾、`page.keyboard.press("Escape")` 之后：

```python
    assert page.locator(".ant-select-content").inner_text().strip() == expected_name, (
        "下拉选中态必须只显示名称（label 传纯文本），否则会把整行富内容回显到触发器里"
    )
```

改为：

```python
    assert provider_trigger(page).inner_text().strip() == expected_name, (
        "下拉选中态必须只显示名称（label 传纯文本），否则会把整行富内容回显到触发器里"
    )
```

**3.4 重跑 Step 2 的两条**，Expected: **2 passed**

> ⚠️ 若 `:has(#provider)` 没命中（`#provider` 不存在），退路是改用表单项作用域：
> `page.locator(".ant-form-item").filter(has=page.get_by_label("提供商", exact=True)).locator(".ant-select-content")`

- [ ] **Step 4: 跑完整 settings e2e，确认 8 条全绿**

```bash
cd /home/clawhelper/telechat-latest/quota/e2e && python3 -m pytest test_settings_page.py -q
```

Expected: **8 passed**（约 13 秒）

- [ ] **Step 5: 提交（两个文件）**

```bash
cd /home/clawhelper/telechat-latest && git add quota/frontend/src/pages/SettingsPage.jsx quota/e2e/test_settings_page.py
git commit -m "refactor(settings): 「模型」字段换为 AutoComplete；e2e 的 .ant-select-content 收窄到提供商作用域"
```

---

### Task 2: 后端纯函数层 —— provider 映射 + 筛选规则 C1–C8

**Files:**
- Create: `backend/app/services/provider_models.py`
- Test: `backend/tests/test_provider_models.py`

- [ ] **Step 1: 写失败用例（筛选规则）**

创建 `backend/tests/test_provider_models.py`：

```python
"""provider_models 的筛选规则与降级行为（纯函数层，**全部离线**）。

设计：`quota/docs/superpowers/specs/2026-09-17-provider-model-list-design.md` §5.2 / §6.1

为什么全部离线：models.dev 在本机可达，但 CI / 离线环境不保证；`_fetch_models_dev`
一律被替换成合成数据，用例才具备确定性。
"""
from datetime import date

from app.services import provider_models as pm

TODAY = date(2026, 9, 17)


def _entry(**over):
    """一条"完全合格"的 models.dev 条目；用例只覆盖自己考的那个字段。"""
    base = {
        "tool_call": True,
        "modalities": {"input": ["text"], "output": ["text"]},
        "release_date": "2026-08-01",
    }
    base.update(over)
    return base


def _patch(monkeypatch, models, key="zhipuai"):
    monkeypatch.setattr(pm, "_fetch_models_dev", lambda: {key: {"models": models}})


def _ids(monkeypatch, models, provider="zhipu", key="zhipuai"):
    _patch(monkeypatch, models, key=key)
    return pm.list_provider_models(provider, today=TODAY).models


def test_c1_requires_tool_call(monkeypatch):
    got = _ids(monkeypatch, {
        "glm-keep": _entry(),
        "glm-drop": _entry(tool_call=False),
    })
    assert got == ["glm-keep"]


def test_c2_requires_text_output(monkeypatch):
    got = _ids(monkeypatch, {
        "glm-keep": _entry(),
        "glm-drop": _entry(modalities={"input": ["text"], "output": ["image"]}),
    })
    assert got == ["glm-keep"]


def test_c3_excludes_deprecated_and_retired(monkeypatch):
    got = _ids(monkeypatch, {
        "glm-keep": _entry(),
        "glm-old": _entry(status="deprecated"),
        "glm-gone": _entry(status="retired"),
    })
    assert got == ["glm-keep"]


def test_c4_excludes_non_chat_and_visual_variants(monkeypatch):
    got = _ids(monkeypatch, {
        "glm-keep": _entry(),
        "glm-embed-x": _entry(),
        "glm-tts-x": _entry(),
        "glm-4.6v": _entry(),          # 视觉变体：数字后跟 v
        "glm-5v-turbo": _entry(),      # 视觉变体
        "glm-vision-x": _entry(),
    })
    assert got == ["glm-keep"]


def test_c4_does_not_swallow_normal_ids(monkeypatch):
    """反例护栏：'v' 只在"数字后跟 v"或 '-vl'/'vision' 时才算视觉标记。

    `deepseek-v4-flash` 的 v 后面是数字 ⇒ 不得被误杀。
    """
    got = _ids(monkeypatch, {"glm-v4-flash": _entry()}, provider="zhipu")
    assert got == ["glm-v4-flash"]


def test_c6_excludes_preview(monkeypatch):
    got = _ids(monkeypatch, {
        "glm-keep": _entry(),
        "glm-5.4-preview": _entry(),
    })
    assert got == ["glm-keep"]


def test_c7_excludes_older_than_one_year(monkeypatch):
    got = _ids(monkeypatch, {
        "glm-new": _entry(release_date="2026-08-01"),
        "glm-old": _entry(release_date="2024-01-01"),
    })
    assert got == ["glm-new"]


def test_c7_month_granularity_is_not_falsely_dropped(monkeypatch):
    """release_date 存在 'YYYY-MM' 粒度，且它可能恰好落在边界上被误杀。

    ⚠️ 为什么必须让 cutoff 落在**月初**：字典序比较是逐字符的。
    `"2026-09" < "2025-09-17"` 在第 4 个字符（6 vs 5）就分出了大小，长度根本没参与比较
    —— 用这种值写出来的用例是**恒真**的（去掉规范化照样绿，实测过，等于没有护栏）。
    只有当年份与月份都相同、且 cutoff 恰好是某月 01 日时，才会出现
    `"2025-10" < "2025-10-01"` 为真（短串更小）的误判 —— 而规范化后两者相等、应当保留。

    🔴 实测记录（2026-09-17）：本用例最初取的是 `release_date="2026-09"` + 默认 TODAY，
    反证时**没有变红**（恒真）。改成下面这组值后才真正守住 —— 详见 Task 2 的偏差记录。
    """
    today = date(2026, 10, 1)          # ⇒ cutoff = 2025-10-01（365 天前）
    _patch(monkeypatch, {"glm-month": _entry(release_date="2025-10")})
    got = pm.list_provider_models("zhipu", today=today).models
    assert got == ["glm-month"], "月粒度 release_date 被误杀（未规范化）"


def test_c8_caps_at_eight_and_sorts_desc(monkeypatch):
    models = {
        f"glm-{i:02d}": _entry(release_date=f"2026-0{1 + i // 10}-{1 + i % 10:02d}")
        for i in range(12)
    }
    got = _ids(monkeypatch, models)
    assert len(got) == pm.MAX_MODELS == 8
    assert got[0] == "glm-11", f"应按 release_date 倒序，实际首位 {got[0]}"


def test_c5_prefix_filter_keeps_only_own_family(monkeypatch):
    """dashscope 指向 alibaba-cn，而该站点混装了第三方模型。"""
    got = _ids(monkeypatch, {
        "qwen3.8-max": _entry(),
        "deepseek-v4-pro": _entry(),
        "glm-5.3": _entry(),
        "kimi-k3": _entry(),
    }, provider="dashscope", key="alibaba-cn")
    assert got == ["qwen3.8-max"]


def test_unknown_provider_returns_empty_without_fetching(monkeypatch):
    calls = []
    monkeypatch.setattr(pm, "_fetch_models_dev", lambda: calls.append(1) or {})
    assert pm.list_provider_models("custom").models == []
    assert calls == [], "custom 不该触发 models.dev 拉取"


def test_fetch_exception_degrades_to_empty(monkeypatch):
    def boom():
        raise RuntimeError("network down")
    monkeypatch.setattr(pm, "_fetch_models_dev", boom)
    result = pm.list_provider_models("zhipu", today=TODAY)
    assert result.models == []
    assert result.source == "none"


def test_malformed_payload_degrades_to_empty(monkeypatch):
    monkeypatch.setattr(pm, "_fetch_models_dev", lambda: {"zhipuai": {"models": "oops"}})
    assert pm.list_provider_models("zhipu", today=TODAY).models == []
```

- [ ] **Step 2: 跑用例，确认失败**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_provider_models.py -q
```

Expected: **collection error** —— `ImportError: cannot import name 'provider_models' from 'app.services'`

（`app/services/__init__.py` 存在，所以失败形态是 package 上的属性错误，而不是 `ModuleNotFoundError`。净效果一样：收集阶段即中断。）

- [ ] **Step 3: 实现纯函数层**

创建 `backend/app/services/provider_models.py`：

```python
"""模型提供商 → 候选模型清单（动态来自 models.dev）。

设计：`quota/docs/superpowers/specs/2026-09-17-provider-model-list-design.md`

职责边界：本模块只回答"这个 provider 现在有哪些主力模型可选"，
不做 HTTP、不碰 DB、不认识 FastAPI。失败一律降级为空清单（spec D8）。
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

logger = logging.getLogger(__name__)

# 本项目 provider id → models.dev provider key。
# ⚠️ 国内站优先：本项目的 default_base_url 全部指向国内站点
#   （api.minimaxi.com / open.bigmodel.cn / api.moonshot.cn / dashscope.aliyuncs.com）
# ⇒ 清单必须取国内站条目，否则会"列了模型但该站点没有"。
# ollama 走本地 API、custom 无候选 ⇒ 都不在此表。
PROVIDER_TO_MODELS_DEV_KEY: dict[str, str] = {
    "openai": "openai",
    "deepseek": "deepseek",
    "minimax": "minimax-cn",
    "zhipu": "zhipuai",
    "moonshot": "moonshotai-cn",
    "dashscope": "alibaba-cn",
}

# 这些站点在 models.dev 里**混装了第三方模型**（alibaba-cn 下挂着
# deepseek-v4-pro / glm-5.3 / kimi-k3）⇒ 按名字前缀收敛到本家。
NAME_PREFIX: dict[str, str] = {
    "zhipu": "glm",
    "moonshot": "kimi",
    "dashscope": "qwen",
}

MAX_MODELS = 8
WINDOW_DAYS = 365

OLLAMA_DEFAULT_BASE_URL = "http://localhost:11434/v1"
OLLAMA_FALLBACK_MODELS = ["qwen3.5", "gemma4", "gpt-oss:20b"]

# C4：非对话类别 + 视觉变体。
# `\dv` 覆盖智谱的 glm-5v-turbo / glm-4.6v；`-vl` 覆盖 qwen3-vl-*；
# `vision` 覆盖 deepseek-v4-flash-vision-exp。
# ⚠️ 只匹配"数字后跟 v"，所以 deepseek-v4-flash（v 后跟数字）不受影响。
_EXCLUDE_RE = re.compile(
    r"embed|rerank|tts|whisper|transcri|moderation|image|video|audio|realtime"
    r"|ocr|asr|speech|music|voice|dall|sora|vision|-vl|\dv",
    re.IGNORECASE,
)


@dataclass
class ProviderModels:
    """清单结果。source 让前端与测试能区分"真候选"与"降级"。"""

    models: list[str] = field(default_factory=list)
    source: str = "none"   # models_dev | ollama_local | ollama_fallback | none


def _fetch_models_dev() -> dict[str, Any]:
    """惰性 import：hermes 是 vendored 框架，它 import 失败不该拖垮后端启动。"""
    from app.agent.hermes.agent.models_dev import fetch_models_dev

    return fetch_models_dev()


def _normalize_release_date(raw: Any) -> str:
    """把 release_date 规范化成可比较的 'YYYY-MM-DD'。

    ⚠️ models.dev 同时存在 '2026-09-04' 与 '2026-09' 两种粒度（spec F15）。
    裸字符串比较会把 '2026-09' 判为**小于** '2025-09-17'（逐字符比到短串结束）
    而误杀月粒度记录 —— 必须先把 YYYY-MM 补成 YYYY-MM-01。
    """
    text = str(raw or "").strip()
    if len(text) == 7 and text[4] == "-":
        return text + "-01"
    return text


def _is_candidate(model_id: str, entry: dict[str, Any], prefix: str | None) -> bool:
    if not entry.get("tool_call"):                                   # C1
        return False
    modalities = entry.get("modalities") or {}
    if "text" not in (modalities.get("output") or []):               # C2
        return False
    if str(entry.get("status") or "").lower() in ("deprecated", "retired"):   # C3
        return False
    if _EXCLUDE_RE.search(model_id):                                 # C4
        return False
    lowered = model_id.lower()
    if "preview" in lowered:                                         # C6
        return False
    if prefix and not lowered.startswith(prefix):                    # C5
        return False
    return True


def _pick_models(
    models: dict[str, Any], prefix: str | None, today: date,
) -> list[str]:
    """C1–C8 一把过：筛选 → 时间窗 → 倒序 → 截断。"""
    cutoff = (today - timedelta(days=WINDOW_DAYS)).isoformat()
    hits: list[tuple[str, str]] = []
    for model_id, entry in models.items():
        if not isinstance(entry, dict):
            continue
        if not _is_candidate(model_id, entry, prefix):
            continue
        released = _normalize_release_date(entry.get("release_date"))
        if released < cutoff:                                        # C7
            continue
        hits.append((released, model_id))
    hits.sort(reverse=True)
    return [model_id for _, model_id in hits[:MAX_MODELS]]           # C8


def list_provider_models(
    provider_id: str, base_url: str = "", today: date | None = None,
) -> ProviderModels:
    """取该 provider 的候选模型清单（主力口径：最近 1 年 + 上限 8）。

    任何失败都降级为空清单（spec D8）：候选是"锦上添花"，
    拿不到不该让用户看到报错，更不该阻塞保存。

    Args:
        provider_id: 本项目 provider id（openai / deepseek / ... / custom）
        base_url: 仅 ollama 有意义；空则用 OLLAMA_DEFAULT_BASE_URL
        today: 注入用（测试固定时间），空则取当天
    """
    if provider_id == "ollama":
        return _list_ollama_local_models(base_url)

    mdev_key = PROVIDER_TO_MODELS_DEV_KEY.get(provider_id)
    if not mdev_key:
        return ProviderModels([], "none")

    try:
        payload = _fetch_models_dev()
        provider_data = payload.get(mdev_key) or {}
        models = provider_data.get("models")
        if not isinstance(models, dict):
            logger.warning("models.dev payload for %s is malformed", mdev_key)
            return ProviderModels([], "none")
        hits = _pick_models(models, NAME_PREFIX.get(provider_id), today or date.today())
        return ProviderModels(hits, "models_dev" if hits else "none")
    except Exception as e:      # noqa: BLE001 — 降级是设计要求，不是兜底偷懒
        logger.warning("list_provider_models(%s) failed: %s", provider_id, e)
        return ProviderModels([], "none")
```

> `_list_ollama_local_models` 在 Task 3 实现。为了让本 Task 能独立跑通，**先加一个占位实现**放在文件末尾：

```python
def _list_ollama_local_models(base_url: str = "") -> ProviderModels:
    """Task 3 实现。"""
    return ProviderModels(list(OLLAMA_FALLBACK_MODELS), "ollama_fallback")
```

- [ ] **Step 4: 跑用例，确认全过**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_provider_models.py -q
```

Expected: **17 passed**

- [ ] **Step 5: 三条反证（每条都必须亲眼看到 FAILED 才算做完）**

**反证 a —— C7 月份粒度**：把 `_normalize_release_date` 的补齐分支去掉（函数体只剩 `return text`）。

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_provider_models.py -q -k month_granularity
```

Expected: **1 failed**

**反证 b —— C5 前缀过滤**：把 `_is_candidate` 里的 `if prefix and not lowered.startswith(prefix):` 删掉。

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_provider_models.py -q -k prefix_filter
```

Expected: **1 failed**（`deepseek-v4-pro` / `glm-5.3` / `kimi-k3` 混进了 dashscope 清单）

**反证 c —— 降级**：把 `list_provider_models` 的 `except Exception as e:` 改成 `raise`。

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_provider_models.py -q -k "degrades"
```

Expected: **`1 failed, 1 passed`**

- `test_fetch_exception_degrades_to_empty` **必须 FAILED**（异常直接穿透出来）
- `test_malformed_payload_degrades_to_empty` **仍然 PASS** —— 它走的是 `isinstance(models, dict)` 那条**显式分支**提前返回，根本不经过 `except`。所以 `-k "degrades"` 选中的两条里只有一条会变红，**这里注定凑不出 2 failed**；别为了对齐数字去改断言。

三条都还原后确认工作区干净：

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_provider_models.py -q
git -C /home/clawhelper/telechat-latest status --porcelain -- quota/backend/app/services/provider_models.py quota/backend/tests/test_provider_models.py
```

Expected: **17 passed**，且 `status --porcelain` 对这两个文件**无输出**（无残留改动）

> ⚠️ **不要**用 `git diff --stat` 做这个检查：这两个文件在 Step 6 提交**之前**仍是未跟踪状态，而 `git diff` 对未跟踪文件天然什么都不显示 —— 那样的"无输出"是**假的干净**。

> ⚠️ 还原时**直接改回代码**，不要用 `git checkout --`（本项目吃过 `git stash` 替换 inode 的亏，见 `MEMORY.md`）。

- [ ] **Step 6: 提交**

```bash
cd /home/clawhelper/telechat-latest && git add quota/backend/app/services/provider_models.py quota/backend/tests/test_provider_models.py
git commit -m "feat(services): provider 模型清单纯函数层（models.dev 映射 + C1-C8 筛选 + 降级）"
```

> **审查后补强（`ea516de` + `7a71c24`，已并入 Task 2）**：代码审查用 **29 种变异推演**找出两处缺口，补齐后本文件为 **17 条**（不是上面代码块里的 13 条）。
>
> | 补的用例 | 守什么 | 反证结果 |
> |---|---|---|
> | `test_c4_vl_family_is_excluded` | C4 的 `-vl` 分支 —— **dashscope 唯一会踩的坑**（`qwen*-vl-*` 视觉族）。原先无样本，删掉该分支全套仍绿 | ✅ 删 `-vl` ⇒ FAILED |
> | `test_c4_image_and_rerank_are_excluded` | C4 的 `image` / `rerank` 分支（同样"有 alternates、无样本"） | ✅ |
> | `test_malformed_entry_does_not_nuke_the_whole_list` | **单条脏 entry 不得连坐整份清单** | ✅ 去掉循环内兜底 ⇒ FAILED |
> | `test_c7_month_granularity_before_cutoff_is_dropped` | 钉住「补齐成**当月 01 日**」这个目标值，而非仅"补齐存在" | ✅ 改成 `-31` ⇒ FAILED |
>
> **同时修了实现**：`_pick_models` 的循环体加 `try/except`，让单条脏数据只掉自己。原本的缺口是真实的 —— `"modalities": "text"`（存在但非 dict）会让 `"text".get(...)` 抛 `AttributeError`，被最外层兜底吞掉 ⇒ **整份候选清单变成空**（审查者实测复现）。
>
> 另有 5 处「子行为无护栏」（C3/C5 的 `.lower()`、C7 空 `release_date` 的隐含行为等）经评估后**未补**，记录在审查报告里。

---

### Task 3: Ollama 本地探测与兜底

**Files:**
- Modify: `backend/app/services/provider_models.py`（替换 Task 2 留下的占位 `_list_ollama_local_models`）
- Test: `backend/tests/test_provider_models.py`（追加用例）

- [ ] **Step 1: 追加失败用例**

在 `backend/tests/test_provider_models.py` 末尾追加：

```python
def test_ollama_url_derivation(monkeypatch):
    """base_url 的 /v1 后缀必须被去掉，否则请求会打到 /v1/api/tags（404）。"""
    seen = {}

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"models": [{"name": "qwen3.5:latest"}]}

    def fake_get(url, **kwargs):
        seen["url"] = url
        return FakeResp()

    monkeypatch.setattr(pm.httpx, "get", fake_get)
    result = pm.list_provider_models("ollama")

    assert seen["url"] == "http://localhost:11434/api/tags", seen
    assert result.models == ["qwen3.5:latest"]
    assert result.source == "ollama_local"


def test_ollama_explicit_base_url_is_respected(monkeypatch):
    seen = {}

    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"models": [{"name": "a"}]}

    monkeypatch.setattr(pm.httpx, "get",
                        lambda url, **kw: (seen.update(url=url), FakeResp())[1])
    pm.list_provider_models("ollama", base_url="http://192.168.1.9:11434/v1")

    assert seen["url"] == "http://192.168.1.9:11434/api/tags", seen


def test_ollama_failure_falls_back_to_static_list(monkeypatch):
    def boom(url, **kwargs):
        raise OSError("connection refused")

    monkeypatch.setattr(pm.httpx, "get", boom)
    result = pm.list_provider_models("ollama")

    assert result.models == pm.OLLAMA_FALLBACK_MODELS
    assert result.source == "ollama_fallback"


def test_ollama_empty_tags_falls_back(monkeypatch):
    class FakeResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"models": []}

    monkeypatch.setattr(pm.httpx, "get", lambda url, **kw: FakeResp())
    assert pm.list_provider_models("ollama").source == "ollama_fallback"
```

- [ ] **Step 2: 跑用例，确认失败**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_provider_models.py -q -k ollama
```

Expected: **`4 failed`**

⚠️ 计划作者最初预测 `2 failed, 2 passed`（以为两条兜底用例会走占位实现直接通过）—— **实测不准**：4 条用例开头都引用了 `pm.httpx`，而替换实现之前模块里根本没有 `httpx` 这个名字 ⇒ 4 条**全部**在 `monkeypatch.setattr` 那一行以 `AttributeError` 失败，根本走不到断言。

这不影响 TDD 有效性（实现前必红、实现后全绿），但它说明一条硬约束：**兜底用例也依赖 `pm.httpx` 存在** ⇒ 实现必须用**模块级** `import httpx`，**不能**惰性 import，否则这 4 条连打桩都做不了。

- [ ] **Step 3: 替换占位实现**

在 `backend/app/services/provider_models.py` 顶部 import 区加 `import httpx`，并把占位函数整体替换为：

```python
def _ollama_tags_url(base_url: str) -> str:
    """把 OpenAI 兼容 base_url 推导成 Ollama 原生端点。

    'http://localhost:11434/v1' → 'http://localhost:11434/api/tags'
    """
    base = (base_url or OLLAMA_DEFAULT_BASE_URL).rstrip("/")
    if base.endswith("/v1"):
        base = base[: -len("/v1")]
    return base + "/api/tags"


def _list_ollama_local_models(base_url: str = "") -> ProviderModels:
    """列**用户本机已装**的模型。

    models.dev 只有 `ollama-cloud`（云端），与本地库不是一回事（spec D6），
    所以本地这条路必须直接问 Ollama 自己。
    """
    url = _ollama_tags_url(base_url)
    try:
        resp = httpx.get(url, timeout=3.0)
        resp.raise_for_status()
        raw = (resp.json() or {}).get("models") or []
        names = [
            str(item.get("name"))
            for item in raw
            if isinstance(item, dict) and item.get("name")
        ]
        if names:
            return ProviderModels(names[:MAX_MODELS], "ollama_local")
    except Exception as e:      # noqa: BLE001 — 本机没装/没跑 Ollama 是常态
        logger.info("ollama local tags unavailable (%s): %s", url, e)
    return ProviderModels(list(OLLAMA_FALLBACK_MODELS), "ollama_fallback")
```

- [ ] **Step 4: 跑用例，确认全过**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_provider_models.py -q
```

Expected: **21 passed**（Task 2 结束时的 17 条 + 本 Task 新增的 4 条）

> ⚠️ 本 Task 的实现在 `list_provider_models` 的**最外层 try 之外**被调用
> （`if provider_id == "ollama"` 在 `try` 之前），所以 `_list_ollama_local_models`
> **必须自带异常处理** —— 上面的实现里已有 `try/except`，**不要删**，否则 D8「绝不 500」被击穿。

- [ ] **Step 5: 反证**

把 `_ollama_tags_url` 里的 `if base.endswith("/v1")` 两行删掉，重跑：

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_provider_models.py -q -k ollama_url
```

Expected: **1 failed**（实际 URL 为 `http://localhost:11434/v1/api/tags`）

改回后重跑全文件，确认 21 passed。

- [ ] **Step 6: 提交**

```bash
cd /home/clawhelper/telechat-latest && git add quota/backend/app/services/provider_models.py quota/backend/tests/test_provider_models.py
git commit -m "feat(services): Ollama 本地模型探测（/api/tags 推导 + 静态兜底）"
```

---

### Task 4: 端点 `GET /providers/{provider_id}/models`

**Files:**
- Modify: `backend/app/agent/llm_config_schemas.py`（追加 schema）
- Modify: `backend/app/api/settings.py`（追加端点）
- Test: `backend/tests/test_provider_models.py`（追加端点用例）

- [ ] **Step 1: 追加失败用例**

在 `backend/tests/test_provider_models.py` 末尾追加：

```python
async def _get(url):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(url)


async def test_endpoint_returns_models(monkeypatch):
    _patch(monkeypatch, {"glm-5.3": _entry()})
    resp = await _get("/api/settings/llm/providers/zhipu/models")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["models"] == ["glm-5.3"]
    assert body["source"] == "models_dev"


async def test_endpoint_unknown_provider_is_404(monkeypatch):
    _patch(monkeypatch, {"glm-5.3": _entry()})
    resp = await _get("/api/settings/llm/providers/nope/models")
    assert resp.status_code == 404


async def test_endpoint_degrades_to_200_not_500(monkeypatch):
    def boom():
        raise RuntimeError("network down")

    monkeypatch.setattr(pm, "_fetch_models_dev", boom)
    resp = await _get("/api/settings/llm/providers/zhipu/models")

    assert resp.status_code == 200, "候选拉不到不该 5xx（spec D8）"
    assert resp.json()["models"] == []
```

并在文件顶部的 import 区补：

```python
import httpx

from app.main import app
```

- [ ] **Step 2: 跑用例，确认失败**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_provider_models.py -q -k endpoint
```

Expected: **3 failed**（全部 404，因为路由还不存在）

- [ ] **Step 3: 加 schema**

在 `backend/app/agent/llm_config_schemas.py` 的 `LLMProviderInfo` 之后插入：

```python
class ProviderModelsOut(BaseModel):
    """某 provider 的候选模型清单（按需拉取 models.dev）"""
    models: list[str] = []
    source: str = ""   # models_dev | ollama_local | ollama_fallback | none
```

- [ ] **Step 4: 加端点**

`backend/app/api/settings.py`：

在顶部 import 区加 `import asyncio`（放在 `import logging` 之后）：

```python
import asyncio
import logging
```

并把 import 块

```python
from app.agent.llm_config_schemas import (
    LLMProviderInfo, LLMConfigOut, LLMConfigUpdate, LLMTestRequest, LLMTestResponse,
)
from app.agent.models import _utcnow
```

改为：

```python
from app.agent.llm_config_schemas import (
    LLMProviderInfo, LLMConfigOut, LLMConfigUpdate, LLMTestRequest, LLMTestResponse,
    ProviderModelsOut,
)
from app.agent.models import _utcnow
from app.services.provider_models import list_provider_models
```

然后在 `list_providers` 端点之后插入新端点：

```python
@router.get("/providers/{provider_id}/models", response_model=ProviderModelsOut)
async def get_provider_models(provider_id: str) -> ProviderModelsOut:
    """按需返回该 provider 的候选模型清单。

    无需登录：与 GET /providers 一样是静态元信息，不含用户数据。
    """
    if provider_id not in _PROVIDERS_BY_ID:
        raise HTTPException(404, f"未知的 provider: {provider_id}")
    # ⚠️ fetch_models_dev() 内部是同步 requests，新进程首次约 2s（spec F10/F13）
    # ⇒ 必须挪出事件循环，否则这 2s 会把整个后端的所有请求一起卡住。
    result = await asyncio.to_thread(list_provider_models, provider_id)
    return ProviderModelsOut(models=result.models, source=result.source)
```

- [ ] **Step 5: 跑用例，确认全过**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_provider_models.py -q
```

Expected: **24 passed**（Task 3 结束时的 21 条 + 本 Task 新增的 3 条）

- [ ] **Step 6: 后端全量不回归**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q
```

Expected: **全过，0 failed**（Task 3 结束时的全量基线是 **278 passed**，本 Task 新增 3 条 ⇒ **281**）

- [ ] **Step 7: 反证**

把端点里的 `await asyncio.to_thread(list_provider_models, provider_id)` 改成 `list_provider_models(provider_id)` —— 用例**仍会全过**（`to_thread` 与否不影响正确性，只影响阻塞）。**这条无法用单测守护，如实记录**，改为用 Step 8 的真实响应验证路由存在。

把 `if provider_id not in _PROVIDERS_BY_ID: raise HTTPException(404, ...)` 删掉，重跑：

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_provider_models.py -q -k unknown
```

Expected: **1 failed**。改回后重跑全文件 24 passed。

- [ ] **Step 8: 提交**

```bash
cd /home/clawhelper/telechat-latest && git add quota/backend/app/services/provider_models.py quota/backend/app/agent/llm_config_schemas.py quota/backend/app/api/settings.py quota/backend/tests/test_provider_models.py
git commit -m "feat(api): GET /settings/llm/providers/{id}/models（asyncio.to_thread 防阻塞 + 404/降级）"
```

---

### Task 5: 前端候选懒加载接入

**Files:**
- Modify: `frontend/src/pages/SettingsPage.jsx`

- [ ] **Step 1: 加候选状态与拉取函数**

在 `SettingsPage.jsx` 的 import 区补 `Spin`：

```jsx
import {
  AutoComplete, Button, Col, Form, Input, Row, Select, Skeleton, Spin, Tooltip, message,
} from 'antd';
```

在 `const [form] = Form.useForm();` 之后加：

```jsx
  const [modelOptions, setModelOptions] = useState([]);
  const [modelsLoading, setModelsLoading] = useState(false);
  // 已拉取过的 provider（成功才保留，失败要允许重试）
  const fetchedProvidersRef = useRef(new Set());
```

并在文件顶部 import 里补 `useRef`：

```jsx
import { useCallback, useEffect, useRef, useState } from 'react';
```

在 **`selectProvider` 之前**插入（🔴 **位置是硬要求，不是风格问题**）：

```jsx
  /**
   * 懒加载某 provider 的候选模型。同一 provider 只拉一次（失败可重试）。
   *
   * 拉不到就退化成空候选 —— 用户仍可手输模型名（设计 D8/G4）。
   */
  const loadModelOptions = useCallback(async (providerId) => {
    if (!providerId || fetchedProvidersRef.current.has(providerId)) return;
    fetchedProvidersRef.current.add(providerId);
    setModelsLoading(true);
    try {
      const res = await api.get(`/settings/llm/providers/${providerId}/models`);
      // 竞态守卫：用户可能在响应回来前已切到别的 provider（首次拉取约 2s，足够发生）。
      // 那批候选与当前 provider 不匹配，必须丢弃 —— 否则用户会看到别家的模型名并误选。
      if (form.getFieldValue('provider') !== providerId) return;
      const list = Array.isArray(res.data?.models) ? res.data.models : [];
      setModelOptions(list.map((m) => ({ value: m, label: m })));
    } catch {
      // 失败：清空候选并允许重试，绝不弹错（G4）
      fetchedProvidersRef.current.delete(providerId);
      if (form.getFieldValue('provider') === providerId) setModelOptions([]);
    } finally {
      setModelsLoading(false);
    }
  }, [form]);
```

> 🔴 **为什么必须放在 `selectProvider` 之前**：`selectProvider` 的 `useCallback` 依赖数组
> `[providers, form, loadModelOptions]` 是**在渲染期求值**的。若 `loadModelOptions` 用 `const`
> 声明在其后，就会触发 TDZ —— `ReferenceError: Cannot access 'loadModelOptions' before
> initialization`，**页面直接白屏**（实测：把这两块的顺序对调，浏览器控制台立刻报这个错）。
>
> ⚠️ 竞态守卫的两处 `form.getFieldValue('provider')` 是**后补的**（首轮实现漏了）：不加它，
> 快速从 A 切到 B 时 A 的响应后到会覆盖 B 的候选。`loadModelOptions` 的依赖数组因此从 `[]`
> 变成 `[form]`。

- [ ] **Step 2: 在 `selectProvider` 里触发拉取**

把 `selectProvider`（`SettingsPage.jsx:73-82`）改成：

```jsx
  const selectProvider = useCallback((providerId) => {
    const prov = providers.find((p) => p.id === providerId);
    if (!prov) return;
    setTestResult(null);
    setModelOptions([]);
    loadModelOptions(providerId);
    form.setFieldsValue({
      provider: providerId,
      base_url: prov.default_base_url || '',
      model: prov.default_model || '',
    });
  }, [providers, form, loadModelOptions]);
```

- [ ] **Step 3: 接上候选**

把 Task 1 留下的 `<AutoComplete options={[]}>` 换成：

```jsx
                    <AutoComplete
                      options={modelOptions}
                      onFocus={() => loadModelOptions(form.getFieldValue('provider'))}
                      filterOption={(input, option) => (
                        String(option?.value || '')
                          .toLowerCase()
                          .includes(String(input).toLowerCase())
                      )}
                      notFoundContent={
                        modelsLoading ? <Spin size="small" /> : '未获取到候选，可直接输入模型名'
                      }
                    >
                      <Input placeholder="gpt-4o-mini" />
                    </AutoComplete>
```

> 若 Task 1 走到 3b（用了 `Select showSearch`），这里保持 `options={modelOptions}` 并删掉 `<Input>` 子元素，`onFocus` 改为 `onDropdownVisibleChange={(open) => open && loadModelOptions(form.getFieldValue('provider'))}`。

- [ ] **Step 4: eslint 验证**

项目约定：前端验收用 eslint，不跑 `vite build`。

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx eslint src/pages/SettingsPage.jsx
```

Expected: 无输出（0 problems）

- [ ] **Step 5: 真浏览器手动确认（本 Task 无自动化用例，必须手看）**

1. 打开 `http://localhost:5173/settings`
2. 点右栏 `DeepSeek` → 点「模型」输入框 → 应出现候选（`deepseek-flash` / `deepseek-v4-pro` / `deepseek-v4-flash`）
3. 输入 `flash` → 候选被过滤
4. 选中 `deepseek-flash` → 输入框变为该值
5. 手输 `my-own-model` → 值保留不被清空
6. 确认「模型」与左侧 `Base URL` 两个控件**并排高度一致** —— 「模型」从 `.ant-input` 变成了 `.ant-select`，样式改由 `agentPage.css` 的 `.ant-select-selector` 规则接管，两个控件默认高度若不同会错位。**e2e 不覆盖视觉，只能手看。**

- [ ] **Step 6: 提交**

```bash
cd /home/clawhelper/telechat-latest && git add quota/frontend/src/pages/SettingsPage.jsx
git commit -m "feat(settings): 「模型」候选懒加载（按 provider 缓存 + 失败退化手输）"
```

---

### Task 6: 静态数据刷新（`default_model` / `description`）

**Files:**
- Modify: `backend/app/api/settings.py:39-72`

- [ ] **Step 1: 替换 `LLM_PROVIDERS`**

把 `backend/app/api/settings.py` 的 `LLM_PROVIDERS` 整块替换为：

```python
# ─────────────────────────────────────────────
# 内置 provider 列表（与 hermes 通用 OpenAI-兼容协议）
#
# ⚠️ default_model / description 是**静态**的，最后核实日期 2026-09-17。
# 候选清单（供前端「模型」下拉）走动态的 GET /providers/{id}/models，
# 不在这个列表里维护 —— 这里只放"摘要 + 一个短标签"。
# ⚠️ description 的括号内容会被前端 providerMeta 渲染成**单个 chip**，而 chip 是
# nowrap 且无省略号 ⇒ 只能放短名单（≤32 字符），放长清单会撑破右栏并触发横向滚动
# （e2e 的 test_cards_opaque_no_glass_no_h_scroll_and_stacks 会因此变红）。
# ─────────────────────────────────────────────
LLM_PROVIDERS = [
    {"id": "openai", "name": "OpenAI",
     "default_base_url": "https://api.openai.com/v1",
     "default_model": "gpt-6-astra",
     "description": "OpenAI 官方（GPT-6 Astra / 5.6 系列 / 5.5）"},
    {"id": "deepseek", "name": "DeepSeek",
     "default_base_url": "https://api.deepseek.com/v1",
     "default_model": "deepseek-flash",
     "description": "深度求索 DeepSeek V4（Flash / V4 Pro）"},
    {"id": "minimax", "name": "MiniMax",
     "default_base_url": "https://api.minimaxi.com/v1",
     "default_model": "MiniMax-M3",
     "description": "MiniMax M3（1M 上下文 / M2.7 可选）"},
    {"id": "zhipu", "name": "智谱 BigModel",
     "default_base_url": "https://open.bigmodel.cn/api/paas/v4",
     "default_model": "glm-5.3",
     "description": "智谱 GLM-5.3（1M 上下文 / Flash 版可选）"},
    {"id": "moonshot", "name": "月之暗面 Kimi",
     "default_base_url": "https://api.moonshot.cn/v1",
     "default_model": "kimi-k3",
     "description": "月之暗面 Kimi K3（1M 上下文 / K2.7 Code 可选）"},
    {"id": "dashscope", "name": "阿里云 DashScope (Qwen)",
     "default_base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
     "default_model": "qwen3.8-flash",
     "description": "阿里云百炼 通义千问（Qwen3.8 Max·Flash）"},
    {"id": "ollama", "name": "Ollama (本地)",
     "default_base_url": "http://localhost:11434/v1",
     "default_model": "qwen3.5",
     "description": "本地 Ollama（Qwen3.5 / Gemma 4）"},
    {"id": "custom", "name": "自定义 (OpenAI 兼容)",
     "default_base_url": "",
     "default_model": "",
     "description": "任意 OpenAI 兼容协议端点"},
]
```

- [ ] **Step 2: 核对 e2e 的两条硬约束（手工，不改代码）**

对上面 8 条逐条确认，并把结果写进执行记录：

1. **括号外的文本不含括号内的文本**（e2e `test_provider_meta_invariants` 断言"摘要不含标签"）
2. **每条只有 1 个括号段**（1 个 chip），标签 ≤ 32 字符

- [ ] **Step 3: 跑后端全量**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q
```

Expected: 全过，0 failed

- [ ] **Step 4: 跑完整 settings e2e**

```bash
cd /home/clawhelper/telechat-latest/quota/e2e && python3 -m pytest test_settings_page.py -q
```

Expected: **8 passed**（T4/T6/T7 的期望值都从 API 现取，改数据本身不会让它们变红；若有红，说明踩到了 Step 2 的约束）

- [ ] **Step 5: 提交**

```bash
cd /home/clawhelper/telechat-latest && git add quota/backend/app/api/settings.py
git commit -m "chore(settings): 刷新 8 家 provider 的 default_model 与模型摘要（2026-09-17 核实）"
```

---

### Task 7: e2e 补充用例

**Files:**
- Modify: `quota/e2e/test_settings_page.py`（追加 **4** 条用例）

- [ ] **Step 1: 追加用例**

在 `quota/e2e/test_settings_page.py` 末尾追加：

```python
MODELS_ENDPOINT_GLOB = "**/api/settings/llm/providers/*/models"


def model_options(page):
    """「模型」下拉里**可见**的候选项。

    ⚠️ 不能用全局 `.ant-select-item-option`：① 页面上有两个 Select 系控件
    （提供商 `Select` + 模型 `AutoComplete`）；② antd 的 Popup 关闭后**仍留在 DOM**
    （`*-hidden`）⇒ 上一下拉的隐藏残留项会被 `count()` 一并计入。
    （同类坑已在本页踩过一次，见 `provider_trigger` 与 `quota/e2e/README.md`。）
    """
    return page.locator(
        ".ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option"
    )


def test_model_field_is_input_and_still_label_accessible(page, frontend_url, providers):
    """T-M1：换控件后 `get_by_label("模型")` 必须仍命中一个可输入的 INPUT。

    这是本次改动的最大回归面：既有 T2/T3 都靠这个 label 定位，
    一旦 antd AutoComplete 没有把 `id` 透传到内部 input，那些用例会**超时**而非断言失败。
    """
    open_settings(page, frontend_url)
    field = page.get_by_label("模型", exact=True)
    assert field.count() == 1, "「模型」label 应恰好命中 1 个控件"
    assert field.evaluate("el => el.tagName") == "INPUT", "命中的应是真正的 input 元素"
    field.fill("probe-model")
    assert field.input_value() == "probe-model"


def test_model_dropdown_lists_candidates_and_selects(page, frontend_url):
    """T-M2：点开「模型」能看到后端候选，选中后写回输入框。"""
    open_settings(page, frontend_url)
    page.locator('[data-provider-id="deepseek"]').click()

    field = page.get_by_label("模型", exact=True)
    field.click()

    options = model_options(page)
    options.first.wait_for(timeout=20000)
    assert options.count() >= 1, "deepseek 应至少有 1 个候选"

    wanted = options.first.inner_text().strip()
    options.first.click()
    assert field.input_value() == wanted, (
        f"选中后输入框应为 {wanted!r}，实际 {field.input_value()!r}"
    )


def test_model_free_text_survives_save(page, frontend_url, api, providers):
    """T-M3：候选之外的自定义模型名仍可保存（自由输入没被控件破坏）。"""
    custom_model = "e2e-custom-model-xyz"

    open_settings(page, frontend_url)
    page.locator('[data-provider-id="ollama"]').click()
    page.get_by_label("模型", exact=True).fill(custom_model)
    page.get_by_role("button", name=SAVE_BUTTON).click()

    page.wait_for_function(
        "expected => {"
        " const el = document.querySelector('[data-testid=\"active-model\"]');"
        " return !!el && el.textContent.trim() === expected;"
        " }",
        arg=custom_model,
        timeout=15000,
    )
    cfg = api.get("/api/settings/llm/active").json()
    assert cfg["provider"] == "ollama"
    assert cfg["model"] == custom_model


def test_models_endpoint_failure_does_not_block_save(page, frontend_url, api, providers):
    """T-M4：候选端点 500 时，页面不报错、仍能手输并保存成功（设计 G4）。"""
    page.route(
        MODELS_ENDPOINT_GLOB,
        lambda route: route.fulfill(
            status=500, content_type="application/json", body='{"detail":"boom"}'
        ),
    )
    fallback_model = "e2e-fallback-model"

    open_settings(page, frontend_url)
    page.locator('[data-provider-id="ollama"]').click()
    page.get_by_label("模型", exact=True).fill(fallback_model)
    page.get_by_role("button", name=SAVE_BUTTON).click()

    page.wait_for_function(
        "expected => {"
        " const el = document.querySelector('[data-testid=\"active-model\"]');"
        " return !!el && el.textContent.trim() === expected;"
        " }",
        arg=fallback_model,
        timeout=15000,
    )
    assert page.page_errors == [], f"候选拉取失败不该产生未捕获异常：{page.page_errors}"
```

- [ ] **Step 2: 跑新增用例**

```bash
cd /home/clawhelper/telechat-latest/quota/e2e && python3 -m pytest test_settings_page.py -q -k "model_field or model_dropdown or free_text or endpoint_failure"
```

Expected: **4 passed**

> ⚠️ 若 `test_model_dropdown_lists_candidates_and_selects` 在 `model_options(page).first.wait_for(...)` 超时：
> 1. 先确认后端新端点已生效（Task 8 Step 1 的重启）—— 未重启的后端会返回 404，候选为空
> 2. 再用 `page.locator('[role="option"]')` 替代类名定位（antd 版本间类名会变，`role` 更稳）
>
> ⚠️ **本用例依赖 models.dev 可达**（`deepseek` 的候选来自网络）。这是本页面 e2e 首次引入外部网络依赖：断网环境它必然失败，且**失败原因不是回归**。诊断时先 `curl http://127.0.0.1:8000/api/settings/llm/providers/deepseek/models` 看 `source` 是否为 `models_dev`。其余 3 条新增用例与 8 条既有用例都不依赖网络。

- [ ] **Step 3: 跑完整 settings e2e**

```bash
cd /home/clawhelper/telechat-latest/quota/e2e && python3 -m pytest test_settings_page.py -q
```

Expected: **12 passed**（既有 8 + 新增 4）

- [ ] **Step 4: 反证**

把 `frontend/src/pages/SettingsPage.jsx` 里 `loadModelOptions` 的第一个判断改成恒 `return`（模拟"候选永远拉不到"），重跑：

```bash
cd /home/clawhelper/telechat-latest/quota/e2e && python3 -m pytest test_settings_page.py -q -k "model_dropdown"
```

Expected: **1 failed**（`wait_for_selector` 超时）。改回后重跑确认 12 passed。

- [ ] **Step 5: 提交**

```bash
cd /home/clawhelper/telechat-latest && git add quota/e2e/test_settings_page.py
git commit -m "test(e2e): 「模型」下拉 4 条用例（label 可达 / 候选可选 / 自由输入 / 端点失败不阻塞）"
```

---

### Task 8: 收尾 —— 重启后端、真机验证、执行记录

**Files:**
- Modify: `quota/docs/superpowers/specs/2026-09-17-provider-model-list-design.md`（回填 §10）

- [ ] **Step 1: 重启 8000 的常驻 uvicorn**

它不带 `--reload`，不重启则新端点对用户不可见（本项目已踩过：新端点上线后前端仍 404）。

```bash
pkill -f "uvicorn app.main:app" ; sleep 1
cd /home/clawhelper/telechat-latest/quota/backend && nohup ./.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 > /tmp/quota-backend.log 2>&1 & disown
sleep 4
curl -s -o /dev/null -w "docs=%{http_code}\n" http://127.0.0.1:8000/docs
```

Expected: `docs=200`

- [ ] **Step 2: 真实响应验证（最有说服力的一条）**

```bash
curl -s http://127.0.0.1:8000/api/settings/llm/providers/deepseek/models
echo
curl -s http://127.0.0.1:8000/api/settings/llm/providers/ollama/models
echo
curl -s -o /dev/null -w "unknown=%{http_code}\n" http://127.0.0.1:8000/api/settings/llm/providers/nope/models
```

Expected:
- 第一条含 `"deepseek-flash"`，`"source":"models_dev"`
- 第二条 `"source":"ollama_fallback"`（本机未跑 Ollama，spec §9 已知）
- 第三条 `unknown=404`

- [ ] **Step 3: 全量回归**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q
cd /home/clawhelper/telechat-latest/quota/e2e && python3 -m pytest test_settings_page.py -q
cd /home/clawhelper/telechat-latest/quota/frontend && npx eslint src/pages/SettingsPage.jsx
```

Expected: 后端全过 / e2e 12 passed / eslint 无输出

- [ ] **Step 4: 回填 spec 的 §10 执行记录**

在 `docs/superpowers/specs/2026-09-17-provider-model-list-design.md` 的 `## 10. 执行记录` 下按实际写：

- 每个 Task 的提交哈希
- 后端测试的实际前后计数（**以实测为准，不写估值**）
- e2e 的实际条数与耗时
- **每条反证是否真的看到 FAILED**（没看到就写"未做/未复现"）
- Task 1 的最终结论：用的是 `AutoComplete` 还是 `Select`（见 Task 1 Step 3）
- §9 第 1 条的落地情况：Ollama 本地路径**是否仍未被真实验证**（本机没跑 Ollama）
- 任何偏离计划的地方，写明原因

- [ ] **Step 5: 提交**

```bash
cd /home/clawhelper/telechat-latest && git add quota/docs/superpowers/specs/2026-09-17-provider-model-list-design.md
git commit -m "docs(spec): 模型清单动态化执行记录（测试计数 / 反证 / 偏离）"
```

---

## 验收清单

- [ ] `backend/tests/test_provider_models.py` 20 条全过
- [ ] 后端全量 pytest 0 failed
- [ ] `quota/e2e/test_settings_page.py` 12 passed
- [ ] `npx eslint src/pages/SettingsPage.jsx` 无输出
- [ ] §6.3 的 5 条反证**都亲眼看到 FAILED**（Task 1 的 2 条由既有 e2e 覆盖）
- [ ] 后端已重启，`/providers/deepseek/models` 真实返回 `deepseek-flash`
- [ ] 设置页点开「模型」能看到候选、可搜索、可选中、可手输
- [ ] **未验证项已如实标注**：Ollama 本地路径（本机无 Ollama）
