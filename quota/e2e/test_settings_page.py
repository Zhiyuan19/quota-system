"""模型提供商设置页（/settings）的端到端用例。

复用 e2e/conftest.py 的隔离基建：
  - 隔离后端跑在**副本库**上，所以「保存配置」只写副本，真实库零写入。
  - 登录态由 token fixture 直接签 JWT（username=GPDI），不需要密码。
"""
import json
import re

import pytest

TEST_BUTTON = re.compile(r"测\s*试\s*连\s*接")
SAVE_BUTTON = re.compile(r"保\s*存\s*配\s*置")
#: 后端 description 里的括号段（与前端 providerMeta 的 BRACKET_RE 同口径）
DESC_BRACKET_RE = re.compile(r"[（(]([^）)]*)[）)]")


def open_settings(page, frontend_url):
    """打开设置页并等到右栏提供商列表渲染出来。"""
    page.goto(f"{frontend_url}/settings")
    page.wait_for_selector('[data-testid="provider-list"]')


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


@pytest.fixture(autouse=True)
def assert_no_js_errors(page):
    """本目录的既有约定：跑完断言前端没有未捕获异常（conftest 已在收集 `page.page_errors`）。"""
    yield
    assert page.page_errors == [], f"前端有未捕获异常：{page.page_errors}"


@pytest.fixture
def providers(api):
    resp = api.get("/api/settings/llm/providers")
    assert resp.ok, resp.text
    return resp.json()


@pytest.fixture
def active_config(api):
    resp = api.get("/api/settings/llm/active")
    assert resp.ok, resp.text
    return resp.json()


def test_active_config_matches_api(page, frontend_url, providers, active_config):
    """T1：右栏「当前激活」三行值 == GET /api/settings/llm/active 的真值。"""
    open_settings(page, frontend_url)

    if active_config.get("provider"):
        # 必须比对**名称**真值，不能只断言"非空"：否则「退化成直接显示 provider id」
        # 这种 bug 也不会变红（id 同样非空）。模型/Base URL 两行同理。
        expected_name = next(
            p["name"] for p in providers if p["id"] == active_config["provider"]
        )
        assert (
            page.get_by_test_id("active-provider").inner_text().strip() == expected_name
        )
        assert page.get_by_test_id("active-model").inner_text().strip() == active_config["model"]
        assert (
            page.get_by_test_id("active-base-url").inner_text().strip()
            == active_config["base_url"]
        )
        assert page.locator(".settings-page__chip--live").count() == 1
    else:
        assert page.locator(".settings-page__chip--live").count() == 0


def test_clicking_side_provider_syncs_form(page, frontend_url, providers, active_config):
    """T2：点右栏提供商 ⇒ 左栏表单同步默认值；「当前」chip 不动，高亮跟随。"""
    original = active_config.get("provider") or ""
    target_id = "ollama" if original != "ollama" else "deepseek"
    target = next(p for p in providers if p["id"] == target_id)

    open_settings(page, frontend_url)
    page.locator(f'[data-provider-id="{target_id}"]').click()

    # 左栏下拉显示该 provider 的名称
    assert (
        page.locator(".settings-page__provider-item").count() == len(providers)
    ), "右栏应渲染后端返回的全部 provider"
    # ⚠️ antd 6 单选态的 DOM 类名是 `.ant-select-content`；旧版的 `.ant-select-selection-item`
    # 在 antd 6 只由**多选**生成（`@rc-component/select/.../MultipleContent.js`），
    # 用它做 locator 会命中 0 个节点 ⇒ 超时失败而非断言失败。
    assert provider_trigger(page).inner_text().strip() == target["name"]

    # Base URL / 模型被填成该 provider 的默认值
    assert page.get_by_label("Base URL", exact=True).input_value() == target["default_base_url"]
    assert page.get_by_label("模型", exact=True).input_value() == target["default_model"]

    # 高亮跟到新项
    assert "provider-item--selected" in (
        page.locator(f'[data-provider-id="{target_id}"]').get_attribute("class") or ""
    )

    # 「当前」chip 仍在原来那个 provider 上（未保存，不迁移）
    if original:
        assert (
            page.locator(f'[data-provider-id="{original}"] .settings-page__chip--current').count()
            == 1
        )
    assert page.locator(f'[data-provider-id="{target_id}"] .settings-page__chip--current').count() == 0

    # 选中项被 hover 时不能丢掉高亮（:hover 的特异性 (0,2,0) 高于 --selected (0,1,0)，
    # 不显式兜住就会在指针移上去的一刻把"正在编辑"的高亮抹掉）
    item = page.locator(f'[data-provider-id="{target_id}"]')
    item.hover()
    page.wait_for_timeout(300)  # 等 0.2s 过渡结束
    bg = item.evaluate("el => getComputedStyle(el).backgroundColor")
    assert bg != "rgb(247, 250, 253)", f"悬停时选中高亮被 :hover 覆盖（实际 {bg}）"


def test_failed_test_result_cleared_by_edit(page, frontend_url, providers):
    """T3：失败结果被清除（两条路径都覆盖）+ 省略号必须落在子元素上。"""
    open_settings(page, frontend_url)

    def make_failure():
        # 不可达的 base_url ⇒ 连接被拒，快速失败（不用等 10s 超时）
        page.get_by_label("Base URL", exact=True).fill("http://127.0.0.1:9/v1")
        page.get_by_role("button", name=TEST_BUTTON).click()
        page.wait_for_selector(".settings-page__chip--fail", timeout=30000)

    make_failure()

    # 单行省略号必须落在**子元素**上并真正生效：容器是 inline-flex，
    # 把 text-overflow 写在容器上不会生效（只会硬裁切）。这三个是必要前提。
    text_el = page.locator(".settings-page__chip--fail > .settings-page__chip-text")
    assert text_el.count() == 1, "失败 chip 的文案必须包在 .settings-page__chip-text 里"
    cs = text_el.evaluate(
        "el => { const s = getComputedStyle(el);"
        " return { tf: s.textOverflow, ov: s.overflowX, mw: s.minWidth, ws: s.whiteSpace }; }"
    )
    assert cs["tf"] == "ellipsis", cs
    assert cs["ov"] == "hidden", cs
    assert cs["mw"] == "0px", cs
    # 省略号还依赖 white-space: nowrap（从 .settings-page__chip 继承）；
    # 少了它文本会折行、省略号消失，而上面三项**依然成立**
    assert cs["ws"] == "nowrap", cs

    # 路径一：改表单字段 ⇒ 清除（靠 Form.onValuesChange）
    page.get_by_label("模型", exact=True).fill("settings-e2e-temp-model")
    assert page.locator(".settings-page__chip--fail").count() == 0

    # 路径二：从**右栏点击**切 provider ⇒ 也必须清除。
    # `form.setFieldsValue` 是 source:'external'，**不会**触发 onValuesChange，
    # 这条路径只能靠 `selectProvider` 里显式 `setTestResult(null)` 兜住。
    make_failure()
    page.locator(f'[data-provider-id="{providers[0]["id"]}"]').click()
    assert page.locator(".settings-page__chip--fail").count() == 0, (
        "右栏点击切 provider 后测试结果应被清除（setFieldsValue 不触发 onValuesChange）"
    )


def test_save_and_persist_after_reload(page, frontend_url, api, providers):
    """T4：保存配置 ⇒「当前」chip 迁移；reload 后仍生效，且服务端真值同步。"""
    # ollama 不需要 API Key ⇒ 避开「新 provider 且无 key ⇒ 400」
    target = next(p for p in providers if p["id"] == "ollama")

    open_settings(page, frontend_url)
    page.locator('[data-provider-id="ollama"]').click()
    page.get_by_role("button", name=SAVE_BUTTON).click()

    # 等右栏「当前激活」刷新为新模型（保存成功后组件会重新拉一次 /active）
    page.wait_for_function(
        "expected => {"
        " const el = document.querySelector('[data-testid=\"active-model\"]');"
        " return !!el && el.textContent.trim() === expected;"
        " }",
        arg=target["default_model"],
        timeout=15000,
    )

    cfg = api.get("/api/settings/llm/active").json()
    assert cfg["provider"] == "ollama"
    assert cfg["model"] == target["default_model"]

    # 刷新后仍生效
    page.reload()
    page.wait_for_selector('[data-testid="provider-list"]')
    assert page.get_by_test_id("active-model").inner_text().strip() == target["default_model"]
    assert (
        page.locator('[data-provider-id="ollama"] .settings-page__chip--current').count() == 1
    )


def test_cards_opaque_no_glass_no_h_scroll_and_stacks(page, frontend_url):
    """T5：卡片实心白（证明没用 antd Card ⇒ 没被 agentPage.css 玻璃化）、无横滚、窄屏单列。"""
    open_settings(page, frontend_url)

    styles = page.locator(".settings-page__card").first.evaluate(
        "el => { const s = getComputedStyle(el);"
        " return { bg: s.backgroundColor, bd: s.backdropFilter }; }"
    )
    assert styles["bg"] == "rgb(255, 255, 255)", f"卡片应为实心白，实际 {styles['bg']}"
    assert styles["bd"] in ("none", ""), f"卡片不应有 backdrop-filter，实际 {styles['bd']}"

    assert page.evaluate(
        "() => document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    ), "不应出现横向滚动条"

    # 宽视口两列
    wide = page.locator(".settings-page__grid").evaluate(
        "el => getComputedStyle(el).gridTemplateColumns"
    )
    assert len(wide.split()) == 2, f"宽视口应为两列，实际 {wide}"

    # 窄视口单列
    page.set_viewport_size({"width": 1000, "height": 900})
    narrow = page.locator(".settings-page__grid").evaluate(
        "el => getComputedStyle(el).gridTemplateColumns"
    )
    assert len(narrow.split()) == 1, f"窄视口应折为单列，实际 {narrow}"

    # 留档截图，供与参考图人工比对
    page.set_viewport_size({"width": 1700, "height": 1000})
    page.screenshot(path="/tmp/settings-page.png", full_page=True)


def test_provider_meta_invariants(page, frontend_url, providers):
    """T6 / D5 的持久保护：标签口径与 description 括号内容一致，且摘要不含标签。

    这是 `providerMeta.parseProvider` 唯一的长期回归保护 —— 它的临时 node 用例按计划
    不入库（项目前端无测试框架）。把实现改成"直接用原文当摘要"时本用例必须变红
    （同一改法在临时用例上会让 11 条 FAILED）。
    """
    open_settings(page, frontend_url)
    for p in providers:
        item = page.locator(f'[data-provider-id="{p["id"]}"]')

        got = [t.strip() for t in item.locator(".settings-page__chip--tag").all_inner_texts()]
        expected = [
            t.strip()
            for t in DESC_BRACKET_RE.findall(p.get("description") or "")
            if t.strip()
        ]
        assert got == expected, f'{p["id"]}: 标签应为 {expected}，实际 {got}'

        # 无条件断言：8 条真实 description 的摘要都非空。若写成 `if count():`，
        # 一旦摘要行因拼写/条件写错而不再渲染，用例会**静默跳过**、照样全绿。
        summary_el = item.locator(".settings-page__provider-summary")
        assert summary_el.count() == 1, f'{p["id"]}: 摘要行必须渲染'
        text = summary_el.inner_text().strip()
        assert text, f'{p["id"]}: 摘要不得为空'
        for tag in got:
            assert tag not in text, (
                f'{p["id"]}: 摘要 "{text}" 含标签 "{tag}" ⇒ D5 回归（同一句话渲染两遍）'
            )


def test_select_dropdown_rich_render(page, frontend_url, providers, active_config):
    """T7：下拉项富渲染真的生效 + 选中态保持纯文本（§4.4 的三处渲染口径）。

    Task 3 Step 0 的整个决策押在 antd 的 `optionRender` 上（存在才走富渲染），
    这里给它一个持久断言 —— 若哪天升 antd 把它拿掉，退路会自动暴露。

    依赖：副本库里存在 active 配置（全量跑时由真实库带入，且 T4 会先写入 ollama）。
    单跑本用例而库里无 active 配置时，触发器只有 placeholder ⇒ 末段断言会失败。
    """
    open_settings(page, frontend_url)

    page.get_by_label("提供商", exact=True).click()
    page.wait_for_selector(".settings-page__option", timeout=10000)

    options = page.locator(".settings-page__option")
    assert options.count() == len(providers), "下拉项数量应等于 provider 数量"

    for p in providers:
        expected = [
            t.strip()
            for t in DESC_BRACKET_RE.findall(p.get("description") or "")
            if t.strip()
        ]
        opt = options.filter(
            has=page.locator(f'.settings-page__option-name:text-is("{p["name"]}")')
        )
        assert opt.count() == 1, f'{p["id"]}: 下拉项应恰有 1 个'
        assert opt.locator(".settings-page__option-name").inner_text().strip() == p["name"]
        assert opt.locator(".settings-page__chip--tag").count() == len(expected), (
            f'{p["id"]}: 下拉项标签数应为 {len(expected)}'
        )
        # 摘要也要在**下拉项**里被守护：只断言"标签个数"的话，在 optionRender 里
        # 渲染 description 原文（正是 D5 要避免的写法）不会变红。
        # 注意下拉项用的是 `.settings-page__option-summary`，与右栏的
        # `.settings-page__provider-summary` 是两个类名（§6.2 的 `settings-page__option-*` 一族）。
        option_summary = opt.locator(".settings-page__option-summary")
        assert option_summary.count() == 1, f'{p["id"]}: 下拉项必须渲染摘要'
        option_text = option_summary.inner_text().strip()
        for tag in expected:
            assert tag not in option_text, (
                f'{p["id"]}: 下拉项摘要 "{option_text}" 含标签 "{tag}" ⇒ D5 回归'
            )

    # 关掉下拉，断言**触发器**只显示名称（说明 label 传的是纯文本，没回显富内容）
    page.keyboard.press("Escape")
    expected_name = next(
        (p["name"] for p in providers if p["id"] == active_config.get("provider")),
        providers[0]["name"],
    )
    assert provider_trigger(page).inner_text().strip() == expected_name, (
        "下拉选中态必须只显示名称（label 传纯文本），否则会把整行富内容回显到触发器里"
    )


def test_key_unchanged_sends_empty_string(page, frontend_url, api, providers):
    """T8：key 未改动时，前端提交的请求体里 `api_key` 必须是**空串**。

    为什么断言请求体而不是界面结果：后端已支持"空 key ⇒ 回退取已存 key"
    （`backend/app/api/settings.py` 的 `test_config`）⇒ "前端传空串"与"前端把掩码
    当明文传"在**连接层面完全不可区分**（同 base_url、同网络结果），靠界面文案断言
    不出这个契约。后端侧的回退逻辑由 `backend/tests/test_settings_llm_test.py` 守护。
    """
    target = next(p for p in providers if p["id"] == "openai")
    resp = api.put(
        "/api/settings/llm/active",
        data={
            "provider": "openai",
            "base_url": target["default_base_url"],
            "model": target["default_model"],
            "api_key": "sk-e2e-fake-key-for-mask-test",
        },
    )
    assert resp.ok, resp.text

    open_settings(page, frontend_url)
    key_value = page.locator("#api_key").input_value()
    assert "***" in key_value, f"Key 字段应显示掩码，实际 {key_value!r}"

    captured = {}

    def capture(route):
        captured["body"] = route.request.post_data
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"ok": True, "message": "stub"}),
        )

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
    """T-M4：候选端点 500 时，页面不报错、仍能手输并保存成功（设计 G4）。

    ⚠️ 必须断言"端点真的被请求过"：否则本条在"前端根本不发请求"的实现下**照样全绿**
    （已反证：把 `loadModelOptions` 首行改成恒 return，本条仍 passed）—— 那样它守护的
    只是"保存路径与候选无关"，而不是我们要的"候选失败时仍可保存"。
    """
    hits = []

    def handler(route):
        hits.append(route.request.url)
        route.fulfill(
            status=500, content_type="application/json", body='{"detail":"boom"}'
        )

    page.route(MODELS_ENDPOINT_GLOB, handler)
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

    assert hits, "候选端点根本没被请求过 ⇒ 本条并未覆盖降级路径（断言恒真）"
    cfg = api.get("/api/settings/llm/active").json()
    assert cfg["provider"] == "ollama"
    assert cfg["model"] == fallback_model


def test_model_options_survive_provider_switch_back(page, frontend_url):
    """C1 回归保护：切走再切回同一 provider，候选必须仍在。

    实测过的真 bug：候选缓存只记「拉过」而不存结果，而每次切换 provider 都会清空
    `modelOptions` ⇒ 第二次进入同一 provider 时命中「拉过」标记直接 return，
    候选永远填不回来 —— 现象是下拉只剩「未获取到候选，可直接输入模型名」占位文案。
    触发路径极普通：点 DeepSeek → 点 OpenAI → 再点 DeepSeek。
    """
    open_settings(page, frontend_url)

    field = page.get_by_label("模型", exact=True)
    page.locator('[data-provider-id="deepseek"]').click()
    field.click()
    options = model_options(page)
    options.first.wait_for(timeout=20000)
    first_count = options.count()
    assert first_count >= 1, "deepseek 应至少有 1 个候选"
    page.keyboard.press("Escape")

    # 切走，再切回
    page.locator('[data-provider-id="openai"]').click()
    page.locator('[data-provider-id="deepseek"]').click()
    field.click()

    options = model_options(page)
    options.first.wait_for(timeout=10000)
    assert options.count() == first_count, (
        "切回同一 provider 后候选丢失 —— 缓存只记「拉过」不存结果（C1 回归）"
    )
