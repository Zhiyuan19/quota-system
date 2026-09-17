# `/test` 空 key 回退取已存 key — 设计

**日期：** 2026-09-17
**状态：** 已确认，待实施
**前置：** `specs/2026-09-16-settings-page-redesign-design.md` §10.3 —— 本设计修的就是那一条"已知缺陷，本轮不修"
**范围：** 后端逻辑 + 后端测试 + 1 条 e2e 用例改写。**零 schema 改动、零前端改动**

---

## 1. 背景

设置页重构（前一份 spec）交付时如实记录了一处**既有缺陷**（不是那次重构引入的）：

> 用户不改 API Key 直接点「测试连接」**必然失败**。

链路：页面加载后 Key 字段是后端回传的**掩码**（`_mask_key`：`plain[:6] + "***" + plain[-6:]`，不可逆）⇒ 前端判定"未改动"后传 `api_key: ""` ⇒ `/test` 端点没有"保留旧值"逻辑 ⇒ 直接返回 `ok:false`「缺少 API Key」。

后果：**"只改模型、不动 Key、然后测一下连通性"这个完全正常的操作永远失败**，用户会以为按钮坏了。

---

## 2. 目标 / 非目标

### 目标

- **G1** `/test` 收到空 key 时，回退使用**该用户该 provider 的已存 key**（解密后）
- **G2** 库里确实没有可用 key 时，仍返回「缺少 API Key」（不静默降级成别的错误）
- **G3** 这个契约有**分层测试**：后端逻辑归 pytest、前端契约归 e2e

### 非目标

- ❌ 不改 `LLMTestRequest` / `LLMTestResponse` schema
- ❌ 不改前端（`isKeyUnchanged` 判据本身是正确的）
- ❌ 不区分"用户没改 Key"与"用户故意清空 Key"（见 §5 已知代价）
- ❌ 不动 `PUT /active`

---

## 3. 现状关键事实

| # | 事实 | 依据 |
|---|---|---|
| F1 | `/test` 只在 `not req.api_key and req.provider != "ollama"` 时短路返回「缺少 API Key」 | `backend/app/api/settings.py:247-248` |
| F2 | 掩码不可逆（`plain[:6] + "***" + plain[-6:]`）⇒ "未改动"时前端**只能**传空串 | `settings.py:76-82` |
| F3 | `PUT /active` 已有"空 key = 保留旧值"语义 ⇒ 本设计让 `/test` 与它一致 | `settings.py:190-213` |
| F4 | `decrypt_api_key` **解密失败返回空串、不抛异常** ⇒ 坏密文不会变成 500，会自然落到"缺少 API Key" | `app/services/encryption.py:30-37` |
| F5 | `UserLLMConfig` 按 `(user_id, provider)` 记录；`PUT /active` 就是按这个维度复用旧记录的 | `settings.py:182-198` |
| F6 | 前端"未改动"传 `""`，用户**手动清空**字段也传 `""` ⇒ 后端无法区分 | `frontend/src/pages/SettingsPage.jsx` 的 `buildPayload` |
| F7 | 后端测试基建：`httpx.ASGITransport(app)` + `create_access_token({"sub": str(user.id)})` + `await init_db()` | `backend/tests/test_preview_rows_api.py:631-670` |
| F8 | e2e 的 T8 目前断言"未改 Key 点测试 ⇒ 文案含「缺少 API Key」"，**固化了旧行为** | `quota/e2e/test_settings_page.py` |

---

## 4. 决策

| # | 决策 | 理由 |
|---|---|---|
| **D1** | 后端自行回退：空 key ⇒ 取**同 provider** 的已存 key | 用户裁定；与 F3 语义一致，零 schema 改动 |
| **D2** | 回退源是 `(user_id, req.provider)`，**不是**"当前 active 配置" | 用户在表单里可能切到了另一个 provider（未保存）。拿 active 的 key 去测另一个 provider 是**错的** |
| **D3** | e2e T8 从"断言界面文案"改为"**拦截请求断言请求体** `api_key == ""`" | 修好后，"传空串"与"传掩码明文"在**连接层面完全不可区分**（同 base_url、同网络结果）⇒ 文案断言在"掩码当明文"的回归下照样通过，是假断言 |
| **D4** | "回退逻辑真的生效"由**后端 pytest** 守护（monkeypatch `AsyncOpenAI`，断言传进去的 key 是解密后的明文） | 这是唯一能直接观察到"用了哪个 key"的位置，且无网络依赖 |
| **D5** | 不新增 `use_stored_key` 字段 | 用户裁定选 A；多一个字段要前后端同时维护，收益只是区分一个自相矛盾的操作（见 §5） |

---

## 5. 逻辑设计

`test_config` 中，把原来的两行短路改成：

```python
    api_key = req.api_key
    if not api_key and req.provider != "ollama":
        # 前端在"用户没改 Key"时只能传空串（掩码不可逆）⇒ 回退取该用户该 provider 的
        # 已存 key，与 PUT /active 的"空 = 保留旧值"语义保持一致。
        row = (await db.execute(
            select(UserLLMConfig).where(
                UserLLMConfig.user_id == user.id,
                UserLLMConfig.provider == req.provider,
            )
        )).scalar_one_or_none()
        if row and row.api_key_encrypted:
            api_key = decrypt_api_key(row.api_key_encrypted)

    if not api_key and req.provider != "ollama":
        return LLMTestResponse(ok=False, message="缺少 API Key")
```

并把后面构造 client 的那一行从 `api_key=req.api_key or "ollama"` 改为 `api_key=api_key or "ollama"`。

⚠️ **顺序很重要**：「缺少 API Key」的判断必须在回退**之后**。若在回退前短路，整个修复无效。

### 已知代价（方案 A 固有，用户已接受）

用户**故意清空** Key 字段再点测试，也会回退用已存 key（F6：前端两种来源都传空串，后端无从区分）。可接受 —— "清空 key 之后去测试连通性"本身是自相矛盾的操作。

---

## 6. 测试设计（分层）

### 6.1 后端 pytest：`backend/tests/test_settings_llm_test.py`（新建）

| 用例 | 断言 |
|---|---|
| **T1** 有已存 key + 空 key 提交 | monkeypatch 后的 `AsyncOpenAI` 收到的 `api_key` == **解密后的明文**（既不是空串、也不是密文） |
| **T2** 库里无该 provider 记录 + 空 key 提交 | `ok is False`、`message == "缺少 API Key"`，且**从未构造过 client**（不该发出任何请求） |
| **T3** 有记录但 `api_key_encrypted` 为空 + 空 key 提交 | 同 T2 |

三条都走真实端点（`httpx.ASGITransport(app)` + 真实 token，F7 的模式），`AsyncOpenAI` 用 monkeypatch 换成记录参数的假实现 ⇒ **无网络依赖**。

隔离约定：`tests/conftest.py` 只在**进程**级隔离一个 `DATA_DIR`，所有测试文件共享同一套表 ⇒ 本文件的 `User.username` 必须取全局唯一的名字（沿用既有做法，如 `settings-test-user-1`）。

### 6.2 e2e 改写：`test_settings_page.py` 的 T8

```python
def test_key_unchanged_sends_empty_string(page, frontend_url, api, providers):
    """T8：key 未改动时，前端提交的请求体里 `api_key` 必须是**空串**。

    为什么断言请求体而不是界面结果：后端修好"空 key 回退取已存 key"之后，
    "前端传空串"与"前端把掩码当明文传"在**连接层面完全不可区分**（同 base_url、
    同网络结果）⇒ 靠界面文案断言不出这个契约（见设计 D3）。
    """
    target = next(p for p in providers if p["id"] == "openai")
    resp = api.put("/api/settings/llm/active", data={
        "provider": "openai",
        "base_url": target["default_base_url"],
        "model": target["default_model"],
        "api_key": "sk-e2e-fake-key-for-mask-test",
    })
    assert resp.ok, resp.text

    open_settings(page, frontend_url)
    key_value = page.locator("#api_key").input_value()
    assert "***" in key_value, f"Key 字段应显示掩码，实际 {key_value!r}"

    captured = {}

    def capture(route):
        captured["body"] = route.request.post_data
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps({"ok": True, "message": "stub"}))

    page.route("**/api/settings/llm/test", capture)
    page.get_by_role("button", name=TEST_BUTTON).click()
    page.wait_for_selector(".settings-page__chip--ok", timeout=10000)

    assert "body" in captured, "没有拦截到 /test 请求"
    payload = json.loads(captured["body"])
    assert payload["api_key"] == "", (
        f'未改动 Key 时应传空串（后端据此回退取已存 key），实际 {payload["api_key"]!r}'
        " —— 若非空，说明掩码被当成了明文提交"
    )
    assert payload["provider"] == "openai"
```

（文件顶部补 `import json`。）

---

## 7. 边界与错误处理

| 场景 | 处理 |
|---|---|
| 库里无该 provider 记录 | 「缺少 API Key」（G2） |
| 有记录但 `api_key_encrypted` 为空 | 「缺少 API Key」 |
| 密文损坏 / Fernet 密钥换过 | `decrypt_api_key` 返回空串（F4）⇒ 走「缺少 API Key」，**不会 500** |
| `ollama` | 维持"不需要 key"，不查库 |
| 提交了非空 key | 完全不查库，行为与现状一致 |
| 用户切到未保存的新 provider | 库里无该 provider 记录 ⇒ 「缺少 API Key」（正确：提示用户先填 key） |

---

## 8. 验收

1. 后端新增用例：`cd backend && ./.venv/bin/python -m pytest tests/test_settings_llm_test.py -q` → 3 passed
2. 后端全量不回归：`./.venv/bin/python -m pytest tests/ -q`
3. 前端：`cd quota/e2e && python3 -m pytest test_settings_page.py -q` → 8 passed
4. **两条反证（都必须亲眼看到 FAILED）**：
   - a. 把回退块注掉（或把「缺少 API Key」判断挪到回退**之前**）⇒ 6.1 的 T1 必须 FAILED
   - b. 把前端 `isKeyUnchanged` 改成恒 `false` ⇒ e2e T8 必须 FAILED（拦到的 `api_key` 非空）
5. 完成后**必须重启 8000 的常驻 uvicorn** —— 它不带 `--reload`，不重启则改动的端点行为对用户不可见（本项目已踩过这个坑：新端点上线后前端仍报 404）

---

## 9. 未决 / 已知取舍

1. **"故意清空 key"无法与"未改动"区分**（方案 A 固有代价，用户已接受）
2. **e2e 不再覆盖"未改 Key 时测试真的成功"这条真实链路** —— 那需要一把真实可用的 key，e2e 环境没有。该链路目前只在后端 pytest 的 T1 里被覆盖（它断言"回退拿到了正确的明文 key 并传给了 client"）。**如实记录**，不要误以为 e2e 覆盖了端到端成功路径
3. 前端「成功 chip」文案取自 `testResult.message`（上一批已改），后端成功文案仍是「连接成功」，无需改

---

## 10. 执行记录

### Task 1 — 后端回退逻辑 + pytest

- 新建 `backend/tests/test_settings_llm_test.py`，**3 条用例全过**
- TDD 顺序属实：实现前跑出 `1 failed, 2 passed`，T1 失败在 `assert resp.json()["ok"] is True` —— 正是计划预测的那一行
- **后端全量：244 → 247 passed，0 failed**（实测基线 244；计划里写的"约 243"是估值，以实测为准）
- 反证：把「缺少 API Key」判断挪到回退**之前** ⇒ `test_empty_key_falls_back_to_stored_key` **FAILED**；还原后 `git diff` 干净
- 偏离计划：**代码零偏离**。计划里标为"待验证假设"的几点实测全部吻合：`create_access_token({"sub": ...})` 走 `auth.py:72-80` 的 legacy 分支、各 import 路径正确、`pytest.ini` 的 `asyncio_mode=auto` 让 async 用例无需 marker

### Task 1 审查后的测试补强

审查结论为**批准**，但指出原 3 条的种子数据都是"单行且 `is_active=True`"⇒ 一个违反 **D2**（回退取"当前 active 配置"而非"该 provider"）的实现会让它们**全绿**。补齐 4 条并各做反证：

| 新增用例 | 守护点 | 反证结果 |
|---|---|---|
| `test_empty_key_uses_submitted_provider_not_active_one` | **D2** + §7「切到另一个已存 provider」 | ✅ 把 `provider == req.provider` 改成 `is_active == True` ⇒ **恰好且仅有**这条 FAILED，其余 6 条全绿 —— 直接证实原 3 条守不住 D2 |
| `test_ollama_uses_placeholder_and_ignores_stored_key` | §7「ollama 不查库」 | ✅ 去掉 ollama 豁免 ⇒ FAILED |
| `test_nonempty_key_skips_stored_key` | §7「提交非空 key ⇒ 不查库」 | ✅ 改成"总是回退覆盖" ⇒ FAILED |
| `test_corrupted_cipher_returns_missing_key_not_500` | §7「坏密文不 500」 | ✅ 去掉 `decrypt_api_key` 的 `except` 兜底 ⇒ FAILED（`InvalidToken` 穿透即 500） |

- 本文件 **7 passed**；后端全量 **251 passed, 0 failed**（247 + 4）
- ⚠️ `test_nonempty_key_skips_stored_key` 的守护有天然上限：仅凭"client 拿到哪个 key"无法区分"查了库但没用"与"根本没查库"。它守护的是**可观察契约**（用户输入优先、不被已存 key 顶掉），已在用例 docstring 写明

### Task 2 — e2e T8 改写

- T8 从"断言界面文案含「缺少 API Key」"改为用 `page.route` 拦截 `/api/settings/llm/test` 并直接断言请求体 `api_key == ""`
- e2e 全量 **8 passed**（约 13.5 秒）
- 反证：把前端 `isKeyUnchanged` 改成恒 `false` ⇒ **T8 FAILED**，报错原文 `实际 'sk-e2e***k-test'`（掩码被当明文传）—— 正是这条断言要抓的东西；还原后 `git diff` 干净

### Task 3 — 生效验证 + 文档收尾

- **重启了 8000 的常驻 uvicorn**（它不带 `--reload`）：旧 pid 58288（已跑 20h07m）⇒ 新 pid 89181；`/docs` 返回 200；空 body `POST /api/settings/llm/test` 返回 **401「未登录」**（而非 404）⇒ 路由存活
- **真实环境端到端验证（最有说服力的一条）**，用 GPDI（`user_id=4`）的 token：
  - `GET /api/settings/llm/active` → `provider=minimax`、`api_key_set=true`、`api_key_masked="sk-cp-***NxVrok"`
  - `POST /api/settings/llm/test` 且 **`api_key: ""`** → **`{"ok":true,"message":"连接成功"}`**
  - ⇒ 修复前这里必然返回「缺少 API Key」；现在真的回退取到了库里的 key 并连通了 MiniMax
- 全程只读（`GET /active` + `POST /test`），`/test` 不写库 ⇒ **未改动任何配置**

### 附带发现（不在本设计范围，**未修**）

审查过程中发现 `user_llm_configs` 上**没有 `(user_id, provider)` 唯一约束**，而 `GET /active`、`PUT /active`、本次的 `/test` 回退都用 `.scalar_one_or_none()` 查这个维度 ⇒ **一旦出现重复行就会抛 `MultipleResultsFound` ⇒ 500**。审查者用探针实测确认 `/test` 与 `PUT /active` 都会炸，并指出 **`/test` 的这个 500 面是本次改动新增的**（改动前 `/test` 空 key 直接短路、从不查库）。

- **实际严重度（只读核对生产库）**：`GROUP BY user_id, provider HAVING COUNT(*)>1` ⇒ **无重复行**；`user_llm_configs` 共 2 行，均属 `user_id=4`（`minimax` active + `deepseek` 非 active）⇒ **潜在风险，尚未发生**
- 触发条件：并发 `PUT /active` 用同一新 provider（双击保存 / 双标签页），或历史脏数据
- **建议另开任务**：要么给 `(user_id, provider)` 加唯一约束 + 一次性去重迁移，要么把三处查询统一改成有确定序的单行读取。⚠️ **只修 `/test` 一处是无效修补** —— 探针已证明 `PUT /active` 的同形查询也会炸
