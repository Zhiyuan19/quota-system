# 预算表 Excel 在线预览（P0）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 `BudgetEditorPage` 顶栏「下载预算表」左侧加一个「在线预览」按钮，点击后进入独立页面，用 Univer OSS 在线渲染由 DB 实时合成的 14-sheet 预算表。

**Architecture:** 先把 `api/agent.py` 内联的约 200 行建表逻辑抽成 `build_budget_workbook()`，让 `/download` 与 `/preview` 共用同一份产物（保证"预览所见 == 下载所得"）。再用 `openpyxl → Univer IWorkbookData` 转换器把工作簿序列化成 JSON 交给前端 Univer 渲染。Univer 的 xlsx 导入导出属 Pro，但本项目不需要——读写两侧都由后端 openpyxl 承担。

**Tech Stack:** FastAPI + SQLAlchemy async + aiosqlite · openpyxl · React 19.2 + AntD 6 + Vite 8（rolldown-vite）+ pnpm 11 · Univer OSS（Apache-2.0）

**Spec:** `docs/superpowers/specs/2026-09-12-excel-online-preview-design.md`

## Global Constraints

- **单一建表真源**：`/download` 与 `/preview` 必须调用同一个 `build_budget_workbook()`，禁止各写一份
- **模板只读**：`backend/app/templates/预算模板.xlsx` 不得被修改（有测试 `test_template_file_md5_unchanged` 守护）
- **只用 Univer OSS**：禁止引入任何 `@univerjs-pro/*`；装完必须 grep `pnpm-lock.yaml` 确认
- **包管理器**：前端只用 `pnpm`（项目用 `node_modules/.pnpm/`），不得用 npm
- **Univer 索引基准**：`cellData` / `mergeData` / `columnData` / `rowData` 均为 **0 基**；openpyxl 为 1 基，转换时减 1
- **Univer 动态加载**：必须 `React.lazy`，不得进入 `/agent` 首屏 bundle
- **不使用 `dangerouslySetInnerHTML`**：一切渲染走 Univer canvas
- **后端测试命令**：`cd backend && ./.venv/bin/python -m pytest tests/ -q`（**不得**在 `backend/` 下裸跑 `pytest`）
- **后端无 `--reload`**：改后端代码后必须重启进程（当前 pid 见 `ps -ef | grep uvicorn`）
- **不写 placeholder**：所有代码块必须完整可粘贴
- **每个 Task 单独 commit**

---

## Task 0: 执行前置（分支 + pytest 范围）

**Files:**
- Modify: `backend/pytest.ini`

**Interfaces:**
- Produces: 分支 `feat/excel-online-preview`；`pytest` 默认只收集 `tests/`

- [x] ~~**Step 1: 创建专用分支**~~ — **已取消**。用户拒绝了 `git checkout -b feat/excel-online-preview`。

  **改为：直接在当前分支 `feat/integration-workload-editor` 上实施**，不新建分支、不使用 worktree。
  这同时意味着 spec §9「偏离记录」中的"用专用分支达成隔离"也不再成立 —— 本功能与 `integration-workload-editor` 的改动会落在同一分支上，回滚粒度变粗。这一点已知悉并接受。

- [ ] **Step 2: 记录开工前的工作区状态**

```bash
cd /home/clawhelper/telechat-latest && git status --porcelain > /tmp/quota_worktree_before.txt; wc -l < /tmp/quota_worktree_before.txt
```
Expected: `24`（用户删死代码 + docs 改动 + `data/quota.db`）

- [ ] **Step 3: 修 pytest 收集范围**

当前 `backend/pytest.ini` 只有 `asyncio_mode = auto`，导致在 `backend/` 下裸跑 `pytest` 会递归收集 `app/agent/hermes/tests/`（605 个文件）并报 166 个 collection error。

修改 `backend/pytest.ini` 为：

```ini
[pytest]
asyncio_mode = auto
testpaths = tests
```

- [ ] **Step 4: 验证裸跑 pytest 不再报收集错误**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest -q 2>&1 | tail -3
```
Expected: `43 passed, 10 warnings in <N>s`（不再出现 `166 errors during collection`）

- [ ] **Step 5: Commit**

```bash
cd /home/clawhelper/telechat-latest && git add quota/backend/pytest.ini && git commit -m "chore(pytest): 限定 testpaths=tests, 避免收集 vendored hermes 测试"
```

---

## Task 1: 抽出 `build_budget_workbook()` 并验证产物逐格不变

**Files:**
- Create: `backend/app/services/budget_workbook.py`
- Create: `backend/tests/xlsx_diff.py`
- Modify: `backend/app/api/agent.py:633-880`（`download_budget` 函数）
- Test: `backend/tests/test_budget_workbook.py`

**Interfaces:**
- Consumes: `app.models.{BudgetEntry, BudgetMaterialEntry, BudgetEquipmentEntry, IntegrationWorkloadEntry}`、`app.scripts.generate_budget.*`、`app.scripts.integration_workload.fill_integration_workload_sheet`、`app.api.integration_workload.prefill_workload_entries`
- Produces:
  - `build_budget_workbook(db: AsyncSession, session) -> Workbook`（`app/services/budget_workbook.py`）
  - `has_budget_entries(db: AsyncSession, session_id: int) -> bool`（同文件）

- [ ] **Step 1: 启动后端并抓取重构前基线产物**

```bash
pkill -f "uvicorn app.main" 2>/dev/null; sleep 2
cd /home/clawhelper/telechat-latest/quota/backend && nohup ./.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 > /tmp/quota-backend.log 2>&1 &
sleep 8
curl -s http://127.0.0.1:8000/api/health
```
Expected: `{"status":"ok"}`

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python - <<'PY'
import json, sys, urllib.request
sys.path.insert(0, '.')
from app.services.auth import create_access_token
tok = create_access_token({'sub': '4'})
req = urllib.request.Request(
    'http://127.0.0.1:8000/api/agent/sessions/12/download',
    headers={'Authorization': 'Bearer ' + tok})
data = urllib.request.urlopen(req, timeout=90).read()
open('/tmp/wb_before.xlsx', 'wb').write(data)
print('bytes:', len(data))
PY
```
Expected: `bytes: <约 200000>`（`/tmp/wb_before.xlsx` 生成）

- [ ] **Step 2: 编写 xlsx 逐格对比工具**

创建 `backend/tests/xlsx_diff.py`：

```python
"""两个 xlsx 的逐格对比工具。

用法:
    cd backend && ./.venv/bin/python -m tests.xlsx_diff a.xlsx b.xlsx

对比维度: sheet 名称与顺序、每个非空单元格的值、合并单元格范围、列宽。
差异超过 max_report 条则截断输出。

退出码: 0 = 完全一致; 1 = 存在差异; 2 = 参数错误
"""
from __future__ import annotations

import sys
from pathlib import Path

from openpyxl import load_workbook


def _cell_map(ws) -> dict[str, object]:
    """返回 {坐标: 值}，只含非空单元格。公式以原始字符串保留。"""
    out: dict[str, object] = {}
    for row in ws.iter_rows():
        for c in row:
            if c.value is not None:
                out[c.coordinate] = c.value
    return out


def dump(path: str | Path):
    wb = load_workbook(str(path), data_only=False)
    result = {}
    for name in wb.sheetnames:
        ws = wb[name]
        result[name] = {
            "cells": _cell_map(ws),
            "merges": sorted(str(r) for r in ws.merged_cells.ranges),
            "col_widths": {
                k: round(v.width, 4)
                for k, v in ws.column_dimensions.items()
                if v.width is not None
            },
        }
    wb.close()
    return result


def diff(a_path, b_path, max_report: int = 40) -> int:
    a, b = dump(a_path), dump(b_path)
    diffs: list[str] = []

    if list(a.keys()) != list(b.keys()):
        diffs.append(f"sheet 列表不同:\n  A={list(a.keys())}\n  B={list(b.keys())}")

    for name in a:
        if name not in b:
            continue
        ca, cb = a[name]["cells"], b[name]["cells"]
        for coord in sorted(set(ca) | set(cb)):
            va, vb = ca.get(coord), cb.get(coord)
            if va != vb:
                diffs.append(f"[{name}!{coord}] A={va!r}  B={vb!r}")
        if a[name]["merges"] != b[name]["merges"]:
            diffs.append(f"[{name}] 合并单元格不同\n  A={a[name]['merges']}\n  B={b[name]['merges']}")
        if a[name]["col_widths"] != b[name]["col_widths"]:
            only_a = {k: v for k, v in a[name]["col_widths"].items() if b[name]["col_widths"].get(k) != v}
            diffs.append(f"[{name}] 列宽不同: {only_a}")

    if not diffs:
        print("IDENTICAL")
        return 0

    print(f"DIFF COUNT: {len(diffs)}")
    for d in diffs[:max_report]:
        print("  " + d)
    if len(diffs) > max_report:
        print(f"  ... 还有 {len(diffs) - max_report} 条未显示")
    return 1


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    return diff(sys.argv[1], sys.argv[2])


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 3: 验证对比工具在完全相同文件上返回 IDENTICAL**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m tests.xlsx_diff /tmp/wb_before.xlsx /tmp/wb_before.xlsx
```
Expected: `IDENTICAL`

- [ ] **Step 4: 创建 `app/services/budget_workbook.py`**

把 `api/agent.py` 的 `download_budget()` 中**从「用预算模板作为基底」到「重排 sheet 顺序」**（含前端 fallback 判断之后的全部建表逻辑）**逐行搬移**到新文件，逻辑一字不改。新文件完整内容：

```python
"""预算工作簿合成 — DB 单真源 → openpyxl Workbook

从 api/agent.py 的 download_budget() 抽取，供 /download 与 /preview 共用。
单一建表真源是架构底线：一旦两处各写一份，"预览所见 != 下载所得" 是必然事故。
"""
from __future__ import annotations

import logging

from openpyxl import Workbook, load_workbook
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BudgetEntry,
    BudgetEquipmentEntry,
    BudgetMaterialEntry,
    IntegrationWorkloadEntry,
)

logger = logging.getLogger(__name__)


async def has_budget_entries(db: AsyncSession, session_id: int) -> bool:
    """该 session 是否存在 BudgetEntry 行。

    无行时调用方应走 /download 的历史文件 fallback，不应调用 build_budget_workbook()。
    """
    row = (await db.execute(
        select(BudgetEntry.id).where(BudgetEntry.agent_session_id == session_id).limit(1)
    )).scalar_one_or_none()
    return row is not None


async def build_budget_workbook(db: AsyncSession, session) -> Workbook:
    """从 DB 单真源合成完整预算工作簿。

    Args:
        db: 异步 DB session
        session: AgentSession 实例（需有 id / project_name / file_path / materials_raw /
                 equipment_confirmed / equipment_budget_config）

    Returns:
        已填充完毕、sheet 顺序与模板一致的 openpyxl Workbook。

    Note:
        调用方负责校验 session 归属；且应先经 has_budget_entries() 判断，
        无数据时走文件 fallback 而非本函数。
    """
    # ┌─────────────────────────────────────────────────────────────┐
    # │ 这里是纯搬移区：把 api/agent.py 的 download_budget() 中       │
    # │ 「用预算模板作为基底」到「重排 sheet 顺序」之间的整块代码       │
    # │ 原样剪切到这里，缩进保持 4 空格不变。                          │
    # │                                                              │
    # │ 搬移契约（必须遵守）：                                         │
    # │ 1. 不改任何分支条件、不改任何单元格坐标、不改调用顺序            │
    # │ 2. 不重命名任何变量                                            │
    # │ 3. 原本从路由函数参数取的值（如 session）在本函数里同名可用      │
    # │ 4. 原本靠路由闭包拿到的 db 在本函数里同名可用                    │
    # │ 5. 搬移完成后，本函数体末尾 return wb                          │
    # └─────────────────────────────────────────────────────────────┘
    return wb
```

> **实现者注意**：上面的注释块是**指令**，不是占位代码 —— 它精确指定了要剪切哪一段。请照做后**删除注释块**，把 `return wb` 留在函数体最后。搬移完成后，本模块除 `has_budget_entries` 与 `build_budget_workbook` 外不应有其他公开符号。
>
> 验收依据是 Task 1 Step 8 的逐格 `IDENTICAL`，所以"照抄不发挥"是唯一正确做法。

- [ ] **Step 5: 改写 `download_budget()` 调用 builder**

修改 `api/agent.py` 的 `download_budget()`，保留：session 归属校验、读 `BudgetEntry` 判空、无行时的文件 fallback 与 404。把后续所有建表代码替换为：

```python
    from app.services.budget_workbook import build_budget_workbook
    from io import BytesIO
    from fastapi.responses import StreamingResponse
    from urllib.parse import quote as url_quote

    wb = await build_budget_workbook(db, session)

    bio = BytesIO()
    wb.save(bio)
    bio.seek(0)

    return StreamingResponse(
        bio,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{url_quote('预算表.xlsx')}"},
    )
```

同时把原本用于判空的查询改为复用 helper：

```python
    from app.services.budget_workbook import has_budget_entries
    if not await has_budget_entries(db, session_id):
        # ... 保留原有的 output_dir / 预算表.xlsx 文件 fallback 与 404 分支 ...
```

- [ ] **Step 6: 验证导入无误**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -c "
from app.services.budget_workbook import build_budget_workbook, has_budget_entries
from app.api.agent import download_budget
print('IMPORT OK')
"
```
Expected: `IMPORT OK`

- [ ] **Step 7: 重启后端并抓取重构后产物**

```bash
pkill -f "uvicorn app.main" 2>/dev/null; sleep 2
cd /home/clawhelper/telechat-latest/quota/backend && nohup ./.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 > /tmp/quota-backend.log 2>&1 &
sleep 8
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python - <<'PY'
import sys, urllib.request
sys.path.insert(0, '.')
from app.services.auth import create_access_token
tok = create_access_token({'sub': '4'})
req = urllib.request.Request(
    'http://127.0.0.1:8000/api/agent/sessions/12/download',
    headers={'Authorization': 'Bearer ' + tok})
data = urllib.request.urlopen(req, timeout=90).read()
open('/tmp/wb_after.xlsx', 'wb').write(data)
print('bytes:', len(data))
PY
```
Expected: `bytes: <与 Step 1 相同>`

- [ ] **Step 8: 逐格对比（本 Task 的核心验收）**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m tests.xlsx_diff /tmp/wb_before.xlsx /tmp/wb_after.xlsx
```
Expected: `IDENTICAL`

> ⚠️ 若出现任何差异，**停下来修**，不要继续。这步是"单一真源"的地基。

- [ ] **Step 9: 补一个防回归测试**

创建 `backend/tests/test_budget_workbook.py`：

```python
"""build_budget_workbook 的结构守卫。

不做逐格断言（那是 xlsx_diff 的职责），只钉死"模板结构没被破坏"这一点：
sheet 数量与顺序、关键 sheet 存在、模板文件未被改动。
"""
from pathlib import Path

from openpyxl import load_workbook

from app.scripts.generate_budget import get_template_path

EXPECTED_SHEETS = [
    "下拉表单", "信息填写表", "参数表", "表一", "表二", "表二下浮后",
    "表三甲", "表三乙", "表三丙", "表四主材", "表四设备", "表五",
    "工程投资分析表", "集成工作量细表",
]


def test_template_has_14_sheets_in_expected_order():
    wb = load_workbook(str(get_template_path()), data_only=False)
    assert wb.sheetnames == EXPECTED_SHEETS
    wb.close()
```

> 模板 md5 守卫**已存在**于 `tests/test_write_table_4_material.py::test_template_file_md5_unchanged`，不要重复造一个同名测试。

- [ ] **Step 10: 跑测试**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q 2>&1 | tail -3
```
Expected: `44 passed`（原 43 + 新增 1）

- [ ] **Step 11: Commit**

```bash
cd /home/clawhelper/telechat-latest && git add quota/backend/app/services/budget_workbook.py quota/backend/app/api/agent.py quota/backend/tests/xlsx_diff.py quota/backend/tests/test_budget_workbook.py
git commit -m "refactor(budget): 抽出 build_budget_workbook 单一建表真源, 产物逐格不变"
```

---

## Task 2: Univer spike — 验证技术栈可用（最高风险前置）

**Files:**
- Modify: `frontend/package.json`（经 pnpm add）
- Create: `frontend/src/lib/univer/setup.js`
- Create: `frontend/src/components/BudgetWorkbook.jsx`
- Create: `frontend/src/pages/BudgetWorkbookPage.jsx`（先用硬编码 snapshot）
- Modify: `frontend/src/App.jsx`

**Interfaces:**
- Produces: `createUniverInstance(container, snapshot) -> univer`、`disposeUniver(univer)`
- Produces: `<BudgetWorkbook sessionId editable />` 组件
- Produces: 路由 `/agent/:sessionId/workbook`

> **本 Task 的唯一目标：证明 Univer OSS 能在 Vite 8（rolldown）+ React 19 下渲染出中文表格。** 这里用**硬编码的小 snapshot**，不碰后端。只要画布出来，方案地基就成立。

> ## ⚠️ 计划修正（2026-09-12，Task 2 实测发现）
>
> **原计划让 `pnpm add @univerjs/presets`，这是错的。** `@univerjs/presets@0.25.1` 的 `dependencies` 直接依赖 4 个含 Pro 的 preset（`preset-sheets-advanced` / `preset-sheets-collaboration` / `preset-docs-advanced` / `preset-docs-collaboration`），会拉进 **27 个 `@univerjs-pro/*` 包**（`pnpm-lock.yaml` 中 `@univerjs-pro` 计数 **137**），其中 `@univerjs-pro/license` **无 SPDX license 字段**。pnpm 没有机制裁剪非 optional 的传递依赖 —— 所以「装 `@univerjs/presets`」与「lockfile 里 pro 计数为 0」**不可能同时成立**。
>
> **修正方案：弃用 `@univerjs/presets`**，改用 `@univerjs/core` 的 `Univer` 类手写 `createUniver` 的等价实现（见下方 Step 4）。`@univerjs/presets` 只是个 1392 字节的便利包装，不承载我们要的能力；其入口只 import `@univerjs/core` + `@univerjs/core/lib/facade` + `@univerjs/themes`，并不 re-export advanced/collaboration 子路径。
>
> 已核实 `@univerjs/core` 与 `@univerjs/preset-sheets-core` **各自依赖树内 pro 计数均为 0**，是干净的 OSS。

- [ ] **Step 1: 安装 Univer OSS 依赖（已修正）**

```bash
cd /home/clawhelper/telechat-latest/quota/frontend
# 若之前误装过 presets，先移除
pnpm remove @univerjs/presets 2>/dev/null || true
pnpm add @univerjs/core @univerjs/preset-sheets-core
```
Expected: `package.json` 只出现 **2 个** `@univerjs/*` 新依赖（无 `presets`）

- [ ] **Step 2: 确认没有引入任何 Pro 包（硬门禁，不可放宽）**

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && grep -c "@univerjs-pro" pnpm-lock.yaml || echo 0
```
Expected: `0`

> 若不为 0：**立即停止并报告 BLOCKED**，贴出命中的包名与依赖链。不允许带着 Pro 依赖继续。

- [ ] **Step 3: 记录实际版本**

`@univerjs/*` 的 `exports` map **没有暴露 `./package.json`**，所以 `require.resolve('@univerjs/core/package.json')` 会抛 `MODULE_NOT_FOUND`。改用直读文件：

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && node -e "
const fs = require('fs');
for (const p of ['@univerjs/core', '@univerjs/preset-sheets-core']) {
  console.log(p, JSON.parse(fs.readFileSync('node_modules/' + p + '/package.json', 'utf8')).version);
}
"
```
Expected: 打印两个版本号。**把版本号记录到 `frontend/src/lib/univer/setup.js` 顶部注释里。**

- [ ] **Step 4: 创建 `frontend/src/lib/univer/setup.js`**

> **本次不再"照抄"**：因弃用了 `@univerjs/presets`，下面的 `createUniverInstance` 是 `createUniver` 的**手写等价实现**（唯一需要"理解后重写"的一处）。
>
> **实现要求**：`createUniver` 只做 4 件事 —— `new Univer({...})` → 遍历 `presets[].plugins` 去重 → `univer.registerPlugin(ctor, options)` → `FUniver.newAPI(univer)`。所需符号**全部在 OSS**：`Univer` / `LocaleType`（`@univerjs/core`）、`FUniver`（`@univerjs/core/lib/facade`）、`UniverSheetsCorePreset`（`@univerjs/preset-sheets-core`）。已核实这 5 个 import 路径与导出名**全部正确**（逐一对照过 `node_modules` 里的 `.d.ts`），无需改名。
>
> **`sheetBar: { addSheetButton: false }`（隐藏"新建/删除工作表"）已从 spike 中移除** —— 属 UI 细节，未确认前会增加 spike 失败面。**记为 Task 4 遗留项**：Task 4 里再实现"禁止增删工作表"。

```js
/**
 * Univer 实例工厂 — 供 BudgetWorkbook 复用。
 *
 * 依赖版本（pnpm add 时锁定，升级前需回归 Task 2 的验收）:
 *   @univerjs/core@<Step 3 实测>
 *   @univerjs/preset-sheets-core@<Step 3 实测>
 *
 * ⚠️ 刻意不使用 @univerjs/presets：它直接依赖 preset-sheets-advanced /
 *    preset-sheets-collaboration / preset-docs-advanced / preset-docs-collaboration，
 *    会拉进 27 个 @univerjs-pro/* 包（其中 @univerjs-pro/license 无 SPDX license 字段）。
 *    本项目只用 OSS 包，故下面是 @univerjs/presets 之 createUniver 的等价手写实现。
 */
import { LocaleType, Univer } from '@univerjs/core';
import { FUniver } from '@univerjs/core/lib/facade';
import { UniverSheetsCorePreset } from '@univerjs/preset-sheets-core';
import UniverPresetSheetsCoreZhCN from '@univerjs/preset-sheets-core/locales/zh-CN';
import '@univerjs/preset-sheets-core/lib/index.css';

/**
 * 在给定容器上创建 Univer 实例。
 *
 * 与 @univerjs/presets 的 createUniver 等价，但只依赖 OSS 包。
 * @param {HTMLElement} container 挂载节点（必须已有确定尺寸）
 * @param {object} snapshotUniverData IWorkbookData
 * @returns {{ univer: object, univerAPI: object }} 调用方负责在卸载时 dispose()
 */
export function createUniverInstance(container, snapshotUniverData) {
  const preset = UniverSheetsCorePreset({ container });

  const univer = new Univer({
    locale: LocaleType.ZH_CN,
    locales: {
      [LocaleType.ZH_CN]: UniverPresetSheetsCoreZhCN,
    },
  });

  // IPreset.plugins 的元素是**联合类型**（见 @univerjs/preset-sheets-core/lib/types/types.d.ts:11-14）：
  //   PluginCtor             —— 无配置的插件
  //   [PluginCtor, options]  —— 带配置的插件
  // 两种形态**混在同一个数组里**（实测 @0.25.1：运行时 12 项 = 4 裸 + 8 元组），
  // 所以不能直接解构 entry。
  // ⚠️ 若写成 `const [ctor, options] = entry;` 会在第一个裸 ctor 上抛
  //    TypeError: entry is not iterable —— 这是已实测踩过的坑。
  const seen = new Set();
  for (const entry of preset.plugins) {
    const [ctor, options] = Array.isArray(entry) ? entry : [entry, undefined];
    if (seen.has(ctor)) continue;
    seen.add(ctor);
    univer.registerPlugin(ctor, options);
  }

  const univerAPI = FUniver.newAPI(univer);
  univerAPI.createWorkbook(snapshotUniverData);

  return { univer, univerAPI };
}

/** 销毁实例，释放 canvas 与事件监听 */
export function disposeUniver(univer) {
  if (univer && typeof univer.dispose === 'function') {
    univer.dispose();
  }
}
```

- [ ] **Step 5: 创建 `frontend/src/components/BudgetWorkbook.jsx`（spike 版，硬编码 snapshot）**

```jsx
/**
 * 预算表在线预览容器。
 *
 * P0（本 Task）: editable 恒为 false，snapshot 为硬编码 spike 数据。
 * Task 6 起: snapshot 由 GET /preview 提供。
 */
import React, { useEffect, useRef } from 'react';
import { Spin } from 'antd';
import { createUniverInstance, disposeUniver } from '../lib/univer/setup';

/** spike 用最小 snapshot：2 个 sheet、中文、合并单元格、列宽 */
const SPIKE_SNAPSHOT = {
  id: 'spike-budget',
  name: 'spike.xlsx',
  sheetOrder: ['s1', 's2'],
  sheets: {
    s1: {
      id: 's1',
      name: '表三甲',
      rowCount: 30,
      columnCount: 10,
      defaultColumnWidth: 88,
      defaultRowHeight: 24,
      cellData: {
        0: {
          0: { v: '序号' },
          1: { v: '定额编号' },
          2: { v: '项目名称' },
          3: { v: '单位' },
          4: { v: '数量' },
        },
        1: {
          0: { v: 1 },
          1: { v: 'TSY3-031' },
          2: { v: '安装低端局域网交换机 (厂家直装30%)' },
          3: { v: '台' },
          4: { v: 11 },
        },
        2: {
          0: { v: 2 },
          1: { v: 'TSY3-036' },
          2: { v: '理线器安装调测' },
          3: { v: '台' },
          4: { v: 4 },
        },
      },
      mergeData: [{ startRow: 0, startColumn: 0, endRow: 0, endColumn: 1 }],
      columnData: { 2: { w: 240 } },
      rowData: {},
    },
    s2: {
      id: 's2',
      name: '表三丙',
      rowCount: 20,
      columnCount: 8,
      defaultColumnWidth: 88,
      defaultRowHeight: 24,
      cellData: {
        0: { 0: { v: '序号' }, 1: { v: '定额编号' }, 2: { v: '仪表名称' } },
        1: { 0: { v: 1 }, 1: { v: 'TSY3-035' }, 2: { v: '数字传输分析仪' } },
      },
      mergeData: [],
      columnData: {},
      rowData: {},
    },
  },
  styles: {},
};

const BudgetWorkbook = ({ snapshot = SPIKE_SNAPSHOT }) => {
  const containerRef = useRef(null);
  const univerRef = useRef(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return undefined;

    let cancelled = false;
    try {
      const { univer } = createUniverInstance(el, snapshot);
      if (cancelled) {
        disposeUniver(univer);
        return undefined;
      }
      univerRef.current = univer;
    } catch (e) {
      // eslint-disable-next-line no-console
      console.error('[BudgetWorkbook] Univer 初始化失败:', e);
    }

    return () => {
      cancelled = true;
      disposeUniver(univerRef.current);
      univerRef.current = null;
    };
  }, [snapshot]);

  return (
    <div
      ref={containerRef}
      style={{ width: '100%', height: '100%', minHeight: 400, background: '#fff' }}
    />
  );
};

export default BudgetWorkbook;
export { SPIKE_SNAPSHOT };
```

- [ ] **Step 6: 创建 `frontend/src/pages/BudgetWorkbookPage.jsx`（spike 版）**

```jsx
import React from 'react';
import { Button, Space, Typography } from 'antd';
import { ArrowLeftOutlined } from '@ant-design/icons';
import { useParams, useNavigate } from 'react-router-dom';
import BudgetWorkbook from '../components/BudgetWorkbook';

const { Text } = Typography;

const BudgetWorkbookPage = () => {
  const { sessionId } = useParams();
  const navigate = useNavigate();

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100vh', background: '#f3f5f8' }}>
      <div style={{
        display: 'flex', justifyContent: 'space-between', alignItems: 'center',
        padding: '12px 24px', borderBottom: '1px solid #e8e8e8', background: '#fff',
      }}>
        <Space>
          <Button
            type="text"
            icon={<ArrowLeftOutlined />}
            size="large"
            onClick={() => navigate(`/agent/${sessionId}/budget`)}
          >
            返回预算表编辑器
          </Button>
          <Text strong style={{ fontSize: 16 }}>预算表在线预览</Text>
          <Text type="secondary">只读</Text>
        </Space>
      </div>
      <div style={{ flex: 1, minHeight: 0, padding: 16 }}>
        <BudgetWorkbook />
      </div>
    </div>
  );
};

export default BudgetWorkbookPage;
```

- [ ] **Step 7: 在 `App.jsx` 注册路由（必须 React.lazy，否则违反约束）**

Global Constraints 要求"Univer 必须 React.lazy，不得进入 `/agent` 首屏 bundle"。因此**不能**用静态 import，必须动态导入。

改 `App.jsx` 顶部第 1 行：

```jsx
import React from 'react';
```

为：

```jsx
import React, { lazy, Suspense } from 'react';
```

并在 `import BudgetEditorPage from './pages/BudgetEditorPage';` 之后追加：

```jsx
import { Spin } from 'antd';

// Univer 体积较大且只在预览页使用 → 动态导入，隔离成独立 chunk，不进首屏
const BudgetWorkbookPage = lazy(() => import('./pages/BudgetWorkbookPage'));
```

在 `<Route path="/agent/:sessionId/budget" ... />` 之后追加：

```jsx
        <Route path="/agent/:sessionId/workbook" element={
          <PrivateRoute>
            <Suspense fallback={
              <div style={{ padding: 60, textAlign: 'center' }}>
                <Spin size="large" tip="加载在线预览..." />
              </div>
            }>
              <BudgetWorkbookPage />
            </Suspense>
          </PrivateRoute>
        } />
```

- [ ] **Step 7b: 验证 Univer 被隔离成独立 chunk**

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx vite build 2>&1 | grep -iE "univer|BudgetWorkbook|dist/assets" | head -20
```
Expected: 输出里出现一个**独立的 chunk 文件名**（含 `BudgetWorkbook` 或 `univer` 字样），且它不在 `index-*.js` 内。

- [ ] **Step 8: 验证 Vite 能构建该模块**

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx vite build 2>&1 | tail -20
```
Expected: `✓ built in ...`，无 "Failed to resolve import" 错误

- [ ] **Step 9: 浏览器验收（本 Task 的关键验收）**

启动/确认前端 dev server，访问：

```
http://localhost:5173/agent/13/workbook
```

Expected:
1. 顶部栏显示「返回预算表编辑器 / 预算表在线预览 / 只读」
2. 画布渲染出表格，**能看到中文**："序号 / 定额编号 / 项目名称 / 单位 / 数量"
3. 第 2 行显示 `TSY3-031 / 安装低端局域网交换机 (厂家直装30%) / 台 / 11`
4. 第 1 行 A-B 列是**合并**单元格
5. 底部有 sheet 标签栏，可在「表三甲」「表三丙」间切换，且**没有"新建工作表"按钮**
6. 浏览器 Console **无红色报错**

> 若第 2 条失败（中文变方块）→ 检查 locale 是否正确传入。
> 若 `Intl.Segmenter` 报错 → 追加 `pnpm add @formatjs/intl-segmenter` 并在 `main.jsx` 顶部 `import '@formatjs/intl-segmenter/polyfill'`。
> 若画布高度为 0 → 确认父容器有确定高度（本页用 `flex:1; minHeight:0`）。

- [ ] **Step 10: Commit**

```bash
cd /home/clawhelper/telechat-latest && git add quota/frontend/package.json quota/frontend/pnpm-lock.yaml quota/frontend/src/lib/univer/setup.js quota/frontend/src/components/BudgetWorkbook.jsx quota/frontend/src/pages/BudgetWorkbookPage.jsx quota/frontend/src/App.jsx
git commit -m "feat(frontend): Univer OSS spike 跑通 (路由 /agent/:id/workbook, 硬编码 snapshot)"
```

---

## Task 3: `workbook_to_univer_snapshot()` 转换器

**Files:**
- Create: `backend/app/services/xlsx_to_univer.py`
- Test: `backend/tests/test_xlsx_to_univer.py`

**Interfaces:**
- Consumes: `openpyxl.Workbook`
- Produces: `workbook_to_univer_snapshot(wb: Workbook) -> dict`

- [ ] **Step 1: 写失败测试**

创建 `backend/tests/test_xlsx_to_univer.py`：

```python
"""openpyxl Workbook → Univer IWorkbookData 转换器测试。"""
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.styles.colors import Color
from openpyxl.worksheet.dimensions import ColumnDimension

from app.scripts.generate_budget import get_template_path
from app.services.xlsx_to_univer import workbook_to_univer_snapshot

# 一份最小但完整的 theme1.xml（clrScheme 的 12 个槽位齐全），色值与真实模板的
# "Office 2007 - 2010" 一致，用于验证 theme/tint 解析。
_THEME_XML = (
    b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    b'<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="T">'
    b'<a:themeElements><a:clrScheme name="T">'
    b'<a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1>'
    b'<a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1>'
    b'<a:dk2><a:srgbClr val="1F497D"/></a:dk2>'
    b'<a:lt2><a:srgbClr val="EEECE1"/></a:lt2>'
    b'<a:accent1><a:srgbClr val="4F81BD"/></a:accent1>'
    b'<a:accent2><a:srgbClr val="C0504D"/></a:accent2>'
    b'<a:accent3><a:srgbClr val="9BBB59"/></a:accent3>'
    b'<a:accent4><a:srgbClr val="8064A2"/></a:accent4>'
    b'<a:accent5><a:srgbClr val="4BACC6"/></a:accent5>'
    b'<a:accent6><a:srgbClr val="F79646"/></a:accent6>'
    b'<a:hlink><a:srgbClr val="0000FF"/></a:hlink>'
    b'<a:folHlink><a:srgbClr val="800080"/></a:folHlink>'
    b'</a:clrScheme></a:themeElements></a:theme>'
)


def _mini_wb():
    wb = Workbook()
    ws = wb.active
    ws.title = "表三甲"
    ws["A1"] = "序号"
    ws["A1"].font = Font(bold=True)
    ws["B1"] = "项目名称"
    ws["A2"] = 1
    ws["B2"] = "TSY3-031"
    ws["C2"] = "=B2"
    ws["D2"] = 11.0
    ws["D2"].number_format = "0.00"
    ws["A1"].fill = PatternFill(fill_type="solid", fgColor="FFFF00")
    ws["A1"].alignment = Alignment(horizontal="center")
    ws["A1"].border = Border(left=Side(style="thin"))
    ws.merge_cells("A1:B1")
    ws.column_dimensions["B"].width = 30
    ws.row_dimensions[2].height = 28
    return wb


def _sheet(snap, index=0):
    return snap["sheets"][snap["sheetOrder"][index]]


def test_snapshot_shape():
    snap = workbook_to_univer_snapshot(_mini_wb())
    assert "sheets" in snap and "sheetOrder" in snap
    assert len(snap["sheetOrder"]) == 1
    sid = snap["sheetOrder"][0]
    assert snap["sheets"][sid]["name"] == "表三甲"


def test_indices_are_zero_based():
    snap = workbook_to_univer_snapshot(_mini_wb())
    sid = snap["sheetOrder"][0]
    cell = snap["sheets"][sid]["cellData"][0][0]   # openpyxl A1 → 0 基 (0,0)
    assert cell.get("v") == "序号"


def test_formula_becomes_f_key():
    snap = workbook_to_univer_snapshot(_mini_wb())
    sid = snap["sheetOrder"][0]
    cell = snap["sheets"][sid]["cellData"][1][2]   # openpyxl C2 → 0 基 (1,2)
    assert cell.get("f") == "=B2"
    assert "v" not in cell


def test_merge_is_zero_based():
    snap = workbook_to_univer_snapshot(_mini_wb())
    sid = snap["sheetOrder"][0]
    md = snap["sheets"][sid]["mergeData"]
    assert md == [{"startRow": 0, "startColumn": 0, "endRow": 0, "endColumn": 1}]


def test_column_width_and_row_height_are_converted_to_pixels():
    """Univer 的 w/h 是像素；openpyxl 给的是字符数与磅，必须换算。

    列宽 30 字符 → 30 × 7 + 5 = 215px；行高 28pt → 28 × 4/3 = 37.33 → 37px。
    直接透传会得到 30/28，列被压窄到 1 个字符、行高矮 25%。
    """
    snap = workbook_to_univer_snapshot(_mini_wb())
    sid = snap["sheetOrder"][0]
    assert snap["sheets"][sid]["columnData"][1]["w"] == 215
    assert snap["sheets"][sid]["rowData"][1]["h"] == 37


def test_styles_are_deduplicated_and_referenced():
    wb = Workbook()
    ws = wb.active
    ws.title = "去重"
    for r in range(1, 4):                     # 3 个格 = 同一套样式
        c = ws.cell(row=r, column=1, value=r)
        c.font = Font(bold=True, size=11)
        c.fill = PatternFill(fill_type="solid", fgColor="FFFF00")
    ws["B1"] = "x"
    ws["B1"].font = Font(bold=True, size=12)  # 另一套样式

    snap = workbook_to_univer_snapshot(wb)
    sid = snap["sheetOrder"][0]
    cd = snap["sheets"][sid]["cellData"]

    assert len(snap["styles"]) == 2, "同一样式必须只存一份（3 格同款 + 1 格异款）"
    assert cd[0][0]["s"] == cd[1][0]["s"] == cd[2][0]["s"]
    assert cd[0][1]["s"] != cd[0][0]["s"]


def test_hidden_sheet_flag():
    wb = Workbook()
    ws1 = wb.active
    ws1.title = "可见"
    ws2 = wb.create_sheet("隐藏")
    ws2.sheet_state = "hidden"
    snap = workbook_to_univer_snapshot(wb)
    by_name = {snap["sheets"][s]["name"]: snap["sheets"][s] for s in snap["sheetOrder"]}
    assert by_name["可见"]["hidden"] == 0
    assert by_name["隐藏"]["hidden"] == 1


def test_hidden_row_and_column_flag():
    """隐藏行里是有值的（且常含未替换的模板令牌），必须用 hd=1 标出。

    BooleanNumber：1 = 隐藏（不要用 CommonHideTypes 的 ON=0/OFF=1 反语义）。
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "隐藏行列"
    ws["A1"] = "x"
    row_dim = ws.row_dimensions[2]
    row_dim.hidden = True
    row_dim.height = 28
    col_dim = ws.column_dimensions["B"]
    col_dim.hidden = True
    col_dim.width = 10

    snap = workbook_to_univer_snapshot(wb)
    sheet = _sheet(snap)
    assert sheet["rowData"][1]["hd"] == 1
    assert sheet["rowData"][1]["h"] == 37
    assert sheet["columnData"][1]["hd"] == 1
    assert sheet["columnData"][1]["w"] == 75


def test_theme_and_indexed_colors_resolve_to_rgb():
    """theme 索引与 clrScheme 是奇偶交换的；tint 必须在这里解析成 rgb。

    Univer 的 IColorStyle 只有 {rgb, th}，没有 tint 字段；而 Excel 的 theme 索引与
    Univer 的 ThemeColorType 方向相反，直接塞 th 会黑白颠倒。
    """
    wb = Workbook()
    wb.loaded_theme = _THEME_XML
    ws = wb.active
    ws.title = "主题色"
    ws["A1"] = "灰"
    ws["A1"].fill = PatternFill(fill_type="solid", fgColor=Color(theme=0, tint=-0.25))
    ws["A2"] = "黑"
    ws["A2"].fill = PatternFill(fill_type="solid", fgColor=Color(theme=1))
    ws["A3"] = "橙"
    ws["A3"].fill = PatternFill(fill_type="solid", fgColor=Color(indexed=47))
    ws["A4"] = "浅灰"
    ws["A4"].fill = PatternFill(fill_type="solid", fgColor=Color(indexed=22))

    snap = workbook_to_univer_snapshot(wb)
    cd = _sheet(snap)["cellData"]

    def bg(row0):
        return snap["styles"][cd[row0][0]["s"]]["bg"]["rgb"]

    # theme=0 → clrScheme 的 lt1 = #FFFFFF；tint=-0.25 变暗：
    # 255 × (1 - 0.25) = 191.25 → 191 = 0xBF → #BFBFBF
    assert bg(0) == "#BFBFBF"
    # theme=1 → dk1 = #000000（不做奇偶交换会得到 #FFFFFF，即黑白颠倒）
    assert bg(1) == "#000000"
    # ECMA-376 内置 indexed 调色板
    assert bg(2) == "#FFCC99"   # indexed 47
    assert bg(3) == "#C0C0C0"   # indexed 22


def test_color_resolution_degrades_without_theme():
    """取不到主题调色板时降级为「无颜色」，不能让 /preview 500。"""
    wb = Workbook()                                   # 新建工作簿没有 loaded_theme
    ws = wb.active
    ws.title = "无色"
    ws["A1"] = "x"
    ws["A1"].fill = PatternFill(fill_type="solid", fgColor=Color(theme=3, tint=-0.25))

    snap = workbook_to_univer_snapshot(wb)
    cell = _sheet(snap)["cellData"][0][0]
    assert cell["v"] == "x"
    assert "bg" not in snap["styles"][cell["s"]]


def test_styled_empty_cells_are_emitted():
    """有样式无值的格（预留行边框、色带里的空格）必须产出，否则预览丢边框/丢色。

    但"纯空白"（只挂默认字体 size=11）不能产出——实测模板有 4 万余个这种格。
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "空格"
    ws["A1"] = "有值"
    ws["C1"] = "边界"                     # 让 B1 落入有值范围，作为"纯空白"反例
    ws["A2"].border = Border(bottom=Side(style="thin"))
    ws["A3"].fill = PatternFill(fill_type="solid", fgColor="FF0000")
    ws["A4"].alignment = Alignment(horizontal="center")

    snap = workbook_to_univer_snapshot(wb)
    cd = _sheet(snap)["cellData"]

    for row0, label in ((1, "带边框"), (2, "带填充"), (3, "带对齐")):
        assert "s" in cd[row0][0], f"{label}的空格应产出样式"
        assert "v" not in cd[row0][0], f"{label}的空格不应有值"
    assert 1 not in cd[0], "无任何可见样式的空白格不应产出"


def test_column_data_cropped_to_column_count_and_skips_group_keys():
    """越界列宽（Excel 幽灵列）永远渲染不到，属死重；分组列键无法转列号，必须跳过。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "裁剪"
    ws["A1"] = "x"                                    # columnCount 由 MIN_COL_COUNT 兜底为 12
    ws.column_dimensions["A"].width = 10
    ws.column_dimensions["Z"].width = 20              # 第 26 列，远超 columnCount
    ws.column_dimensions["A:C"] = ColumnDimension(ws, index="A:C")   # 分组列键

    snap = workbook_to_univer_snapshot(wb)
    sheet = _sheet(snap)
    assert sheet["columnCount"] == 12
    assert sheet["columnData"][0]["w"] == 75
    assert 25 not in sheet["columnData"], "越界列宽必须裁掉"


def test_real_template_row_count_is_faithful():
    """rowCount 取 max(有值范围, ws.max_row, MIN_ROW_COUNT)：表一模板 125 行、有值仅到 29 行。"""
    wb = load_workbook(str(get_template_path()), data_only=False)
    snap = workbook_to_univer_snapshot(wb)
    wb.close()
    by_name = {snap["sheets"][s]["name"]: snap["sheets"][s] for s in snap["sheetOrder"]}
    assert by_name["表一"]["rowCount"] == 125
    assert by_name["表二"]["rowCount"] == 125
    assert by_name["表五"]["rowCount"] == 133


def test_real_template_converts_without_error():
    wb = load_workbook(str(get_template_path()), data_only=False)
    snap = workbook_to_univer_snapshot(wb)
    wb.close()
    assert len(snap["sheetOrder"]) == 14
    names = [snap["sheets"][sid]["name"] for sid in snap["sheetOrder"]]
    assert names[0] == "下拉表单"
    assert "表三甲" in names
    assert "集成工作量细表" in names


def test_real_template_hidden_sheets_are_flagged():
    wb = load_workbook(str(get_template_path()), data_only=False)
    snap = workbook_to_univer_snapshot(wb)
    wb.close()
    hidden = [snap["sheets"][s]["name"] for s in snap["sheetOrder"] if snap["sheets"][s]["hidden"]]
    assert sorted(hidden) == sorted(["下拉表单", "信息填写表", "表三乙"])


def test_real_template_values_are_json_safe():
    """Univer CellValue 只允许 string|number|boolean；一旦上游写进 datetime/Decimal，
    JSON 序列化会失败或静默变成文本，属难查的静默错误。"""
    wb = load_workbook(str(get_template_path()), data_only=False)
    snap = workbook_to_univer_snapshot(wb)
    wb.close()
    bad = []
    for sid, sheet in snap["sheets"].items():
        for row in sheet["cellData"].values():
            for cell in row.values():
                if "v" in cell and not isinstance(cell["v"], (str, int, float, bool)):
                    bad.append((sheet["name"], type(cell["v"]).__name__))
    assert not bad, f"出现不可 JSON 化的值类型: {bad[:5]}"
```

- [ ] **Step 2: 运行测试确认失败**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_xlsx_to_univer.py -q 2>&1 | tail -5
```
Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.xlsx_to_univer'`

- [ ] **Step 3: 实现转换器**

创建 `backend/app/services/xlsx_to_univer.py`：

```python
"""openpyxl Workbook → Univer IWorkbookData

Univer 只用 OSS 版（Apache-2.0）；其 xlsx 导入导出属 Pro，本项目不需要——
读写两侧都由本模块与 openpyxl 承担。后端合成工作簿后转成 IWorkbookData JSON
交给前端 Univer 渲染，避免在浏览器里再解析一次 xlsx。

索引基准转换：openpyxl 1 基 → Univer 0 基（cellData / mergeData / columnData / rowData）

字段名严格对照 @univerjs/core 0.25.1 的类型定义书写，不凭记忆：
  - IWorkbookData / IWorksheetData / ICellData / IRange / IRowData / IColumnData:
    node_modules/@univerjs/core/lib/types/sheets/typedef.d.ts
  - IStyleData / IStyleBase / IColorStyle / IBorderData / IBorderStyleData:
    node_modules/@univerjs/core/lib/types/types/interfaces/i-style-data.d.ts
  - 对齐/换行/边框等枚举:
    node_modules/@univerjs/core/lib/types/types/enum/{text-style,border-style-types}.d.ts
要点：cellData 是「行→列→单元格」两级键对象（非二维数组）；值/公式用 v/f 互斥；
合并用 startRow/startColumn/endRow/endColumn；尺寸用 w/h；样式缩写 bl/it/fs/cl/bg/bd/ht/vt/tb/n。

单位换算：Univer 的 columnData[].w / rowData[].h 是**像素**，而 openpyxl 的
column_dimensions[].width 是「字符数」、row_dimensions[].height 是「磅」（point）。
直接透传会把 5 字符宽的列压成 5px（"序号" 被裁），行高平均矮 25%。故一律经
_excel_col_width_to_px / _excel_row_height_to_px 换算。

颜色：Univer 的 IColorStyle 只有 {rgb, th}，**没有 tint 字段**；且 Excel 的 theme 属性索引
与 Univer 的 ThemeColorType 枚举方向相反，直接把 Excel 的索引塞进 th 会黑白颠倒。因此
theme / indexed 颜色一律在这里解析成 rgb（见 _ColorResolver），解析失败返回 None 回落
Univer 默认，不影响 /preview 可用性。

已知偏离（有意不实现的字段）：
  - `tabColor` 不输出：模板当前 14 张表均无标签色，Univer 侧留空即默认行为。
  - `zoomRatio` 不输出：该字段在 @univerjs/core 0.25.1 已标注 `@deprecated`，输出无意义。
日后模板若真需要还原这两项，再按同版类型定义补。
"""
from __future__ import annotations

import json
import re

from openpyxl import Workbook
from openpyxl.utils import column_index_from_string
from openpyxl.worksheet.worksheet import Worksheet

# 默认尺寸（与 Univer 默认一致，避免前端出现巨大空白）
DEFAULT_COL_WIDTH = 88
DEFAULT_ROW_HEIGHT = 24

# 每个 sheet 至少给这么多行列，防止空 sheet 渲染成 1x1
MIN_ROW_COUNT = 30
MIN_COL_COUNT = 12

# 顶层 IWorkbookData 的必填项（@univerjs/core 0.25.1 起为 required）。
# 取值与 Univer 自身 getEmptySnapshot() 一致：appVersion = 包版本，locale = zhCN。
UNIVER_APP_VERSION = "0.25.1"
UNIVER_LOCALE = "zhCN"

_COORD_RE = re.compile(r"^([A-Z]+)(\d+)$")
_HEX6_RE = re.compile(r"^[0-9A-Fa-f]{6}$")

# 对齐枚举：openpyxl 为字符串，Univer 为数字
# （HorizontalAlign: LEFT=1 CENTER=2 RIGHT=3 JUSTIFIED=4 BOTH=5 DISTRIBUTED=6）
_H_ALIGN = {
    "left": 1,
    "center": 2,
    "right": 3,
    "justify": 4,
    "centerContinuous": 5,
    "distributed": 6,
}
# （VerticalAlign: TOP=1 MIDDLE=2 BOTTOM=3）
_V_ALIGN = {"top": 1, "center": 2, "bottom": 3}
# （WrapStrategy.WRAP）
_WRAP = 3

# 边框线型：openpyxl 字符串 → BorderStyleTypes 数字枚举
# （NONE=0 THIN=1 HAIR=2 DOTTED=3 DASHED=4 DASH_DOT=5 DASH_DOT_DOT=6 DOUBLE=7
#   MEDIUM=8 MEDIUM_DASHED=9 MEDIUM_DASH_DOT=10 MEDIUM_DASH_DOT_DOT=11
#   SLANT_DASH_DOT=12 THICK=13）
_BORDER_STYLE = {
    "thin": 1,
    "hair": 2,
    "dotted": 3,
    "dashed": 4,
    "dashDot": 5,
    "dashDotDot": 6,
    "double": 7,
    "medium": 8,
    "mediumDashed": 9,
    "mediumDashDot": 10,
    "mediumDashDotDot": 11,
    "slantDashDot": 12,
    "thick": 13,
}

# IBorderData 的四条边：openpyxl 属性名 → Univer 缩写键
_BORDER_SIDES = (("left", "l"), ("right", "r"), ("top", "t"), ("bottom", "b"))

# ECMA-376 内置 indexed 调色板（索引 0-63）。索引 64/65 是「系统前景/背景色」，
# 不是固定色值，本模块诚实返回 None（降级 Univer 默认），不猜。
_INDEXED_PALETTE: tuple[str, ...] = (
    "000000", "FFFFFF", "FF0000", "00FF00", "0000FF", "FFFF00", "FF00FF", "00FFFF",
    "000000", "FFFFFF", "FF0000", "00FF00", "0000FF", "FFFF00", "FF00FF", "00FFFF",
    "800000", "008000", "000080", "808000", "800080", "008080", "C0C0C0", "808080",
    "9999FF", "993366", "FFFFCC", "CCFFFF", "660066", "FF8080", "0066CC", "CCCCFF",
    "000080", "FF00FF", "FFFF00", "00FFFF", "800080", "800000", "008080", "0000FF",
    "00CCFF", "CCFFFF", "CCFFCC", "FFFF99", "99CCFF", "FF99CC", "CC99FF", "FFCC99",
    "3366FF", "33CCCC", "99CC00", "FFCC00", "FF9900", "FF6600", "666699", "969696",
    "003366", "339966", "003300", "333300", "993300", "993366", "333399", "333333",
)

# theme1.xml 里 <a:clrScheme> 子元素的**文档顺序**。
_THEME_SCHEME_ORDER = (
    "dk1", "lt1", "dk2", "lt2",
    "accent1", "accent2", "accent3", "accent4", "accent5", "accent6",
    "hlink", "folHlink",
)

# Excel 的 theme 属性索引 → clrScheme 文档顺序的下标：
#   0→lt1(1) 1→dk1(0) 2→lt2(3) 3→dk2(2)（前两对奇偶交换）
#   4..9→accent1..6  10→hlink  11→folHlink（一一对应）
# 交换的存在意味着 Excel 的索引**不能**当作 Univer 的 ThemeColorType 直接用，
# 否则 dk/lt 会对调（黑白颠倒）。
_THEME_INDEX_TO_SCHEME_POS = {
    0: 1, 1: 0, 2: 3, 3: 2,
    4: 4, 5: 5, 6: 6, 7: 7, 8: 8, 9: 9, 10: 10, 11: 11,
}


def _excel_col_width_to_px(chars: float) -> int:
    """Excel 列宽单位是"字符数"，Univer 的 w 是像素。

    MDW(最大数字宽度) ≈ 7px（Calibri/宋体 11pt），另加 5px 单元格内边距。
    """
    return int(round(chars * 7 + 5))


def _excel_row_height_to_px(points: float) -> int:
    """Excel 行高单位是磅(point)，Univer 的 h 是像素。96dpi / 72pt = 4/3。"""
    return int(round(points * 4 / 3))


def _apply_tint(hex_rgb: str, tint: float) -> str:
    """对 #RRGGBB 应用 Excel 语义的 tint（分量按 0-255 计算）。

    tint < 0 变暗：c * (1 + tint)
    tint > 0 变亮：c + (255 - c) * tint
    tint == 0 原色
    """
    r = int(hex_rgb[0:2], 16)
    g = int(hex_rgb[2:4], 16)
    b = int(hex_rgb[4:6], 16)
    if tint:
        if tint < 0:
            r, g, b = (c * (1 + tint) for c in (r, g, b))
        else:
            r, g, b = (c + (255 - c) * tint for c in (r, g, b))
        r, g, b = (max(0, min(255, int(round(c)))) for c in (r, g, b))
    return "#%02X%02X%02X" % (r, g, b)


class _ColorResolver:
    """把 openpyxl 的 Color 解析成 Univer IColorStyle.rgb（'#RRGGBB'）。

    Univer 的 IColorStyle 只有 {rgb, th} 且没有 tint 字段，所以 theme/indexed 颜色必须在
    后端解析成 rgb 再交给前端。需要工作簿的 theme1.xml（wb.loaded_theme），故按工作簿
    构造一次、在整次转换里复用。

    任何解析失败（theme 缺失/残缺、indexed 越界或属系统色、色值非法）一律返回 None，
    由调用方按"无颜色"处理，保证 /preview 不会因为颜色解析而 500。
    """

    def __init__(self, wb: Workbook):
        self._scheme = self._parse_theme(getattr(wb, "loaded_theme", None))

    @staticmethod
    def _parse_theme(theme_xml) -> list[str] | None:
        """从 theme1.xml 取出 clrScheme 的 12 个色值（按文档顺序）。

        每个子元素取 <a:srgbClr val="..."/> 的 val，或 <a:sysClr lastClr="..."/> 的 lastClr。
        调色板不完整（任一槽位缺失）即整体判定解析失败，返回 None。
        """
        if not theme_xml:
            return None
        try:
            text = theme_xml.decode("utf-8", "replace") if isinstance(theme_xml, bytes) else theme_xml
            scheme_xml = re.search(r"<a:clrScheme\b.*?</a:clrScheme>", text, re.S)
            if scheme_xml is None:
                return None
            pos_of = {tag: i for i, tag in enumerate(_THEME_SCHEME_ORDER)}
            colors: list[str | None] = [None] * len(_THEME_SCHEME_ORDER)
            for child in re.finditer(r"<a:(\w+)>(.*?)</a:\1>", scheme_xml.group(0), re.S):
                pos = pos_of.get(child.group(1))
                if pos is None:
                    continue
                inner = child.group(2)
                hit = re.search(r'srgbClr[^>]*\bval="([0-9A-Fa-f]{6})"', inner)
                if hit is None:
                    hit = re.search(r'sysClr[^>]*\blastClr="([0-9A-Fa-f]{6})"', inner)
                if hit is not None:
                    colors[pos] = hit.group(1)
            return colors if all(c is not None for c in colors) else None
        except Exception:
            return None

    def _theme_color(self, index, tint) -> str | None:
        if self._scheme is None or not isinstance(index, int):
            return None
        pos = _THEME_INDEX_TO_SCHEME_POS.get(index)
        if pos is None:
            return None
        return _apply_tint(self._scheme[pos], tint or 0.0)

    def _indexed_color(self, index, tint) -> str | None:
        if not isinstance(index, int) or not 0 <= index < len(_INDEXED_PALETTE):
            return None
        return _apply_tint(_INDEXED_PALETTE[index], tint or 0.0)

    def resolve(self, color) -> str | None:
        """openpyxl Color → '#RRGGBB'；无颜色或无法解析时返回 None。"""
        if color is None:
            return None
        color_type = getattr(color, "type", None)
        tint = getattr(color, "tint", 0.0)
        if color_type == "rgb":
            value = getattr(color, "rgb", None)
            if not isinstance(value, str):
                return None
            digits = value[-6:]  # 去掉 ARGB 的 alpha 前导
            if not _HEX6_RE.match(digits):
                return None
            return "#" + digits.upper()
        if color_type == "theme":
            return self._theme_color(getattr(color, "theme", None), tint)
        if color_type == "indexed":
            return self._indexed_color(getattr(color, "indexed", None), tint)
        return None


def _split_coord(coord: str) -> tuple[int, int]:
    """'B3' → (row0, col0)，均为 0 基。"""
    m = _COORD_RE.match(coord)
    if not m:
        raise ValueError(f"非法坐标: {coord}")
    col_letters, row_digits = m.group(1), m.group(2)
    return int(row_digits) - 1, column_index_from_string(col_letters) - 1


def _style_payload(cell, resolver: _ColorResolver) -> dict:
    """openpyxl 单元格样式 → Univer IStyleData。

    只转换 Univer OSS 能表达的维度：加粗、斜体、字号、字色、填充色、四边边框、
    水平/垂直对齐、自动换行、数字格式。

    注意：本函数对未显式设置样式的单元格通常也返回非空 dict —— openpyxl 对它们同样
    返回默认字体（约 11pt），于是 ``fs`` 总会出现。取舍：这里**有意不做**「默认样式不写
    s」的优化，判定"工作簿默认字体"需读 styles.xml 的 cellStyleXfs，误判会让整表掉字体，
    收益（约 14% payload）远小于风险。
    """
    style: dict = {}

    font = cell.font
    if font is not None:
        if font.bold:
            style["bl"] = 1
        if font.italic:
            style["it"] = 1
        if font.size:
            style["fs"] = font.size
        font_rgb = resolver.resolve(font.color)
        if font_rgb:
            style["cl"] = {"rgb": font_rgb}

    fill = cell.fill
    if fill is not None and fill.fill_type == "solid":
        bg_rgb = resolver.resolve(fill.fgColor)
        if bg_rgb:
            style["bg"] = {"rgb": bg_rgb}

    border = cell.border
    if border is not None:
        bd: dict = {}
        for attr, key in _BORDER_SIDES:
            side = getattr(border, attr, None)
            if side is None or not side.style:
                continue
            style_code = _BORDER_STYLE.get(side.style)
            if style_code is None:
                continue
            bd[key] = {"s": style_code, "cl": {"rgb": resolver.resolve(side.color) or "#000000"}}
        if bd:
            style["bd"] = bd

    align = cell.alignment
    if align is not None:
        ht = _H_ALIGN.get(align.horizontal) if align.horizontal else None
        if ht is not None:
            style["ht"] = ht
        vt = _V_ALIGN.get(align.vertical) if align.vertical else None
        if vt is not None:
            style["vt"] = vt
        if align.wrap_text:
            style["tb"] = _WRAP

    if cell.number_format and cell.number_format != "General":
        style["n"] = {"pattern": cell.number_format}

    return style


def _style_key_and_payload(cell, resolver: _ColorResolver) -> tuple[str | None, dict]:
    """一次算出单元格样式的 (内容指纹 key, payload)。

    以 _style_payload 的规范化 JSON 作 key，使同一样式在工作簿内只存一份，供顶层
    styles 复引用（Univer 的 styles 是工作簿级，非单 sheet 级）。无有效样式时 key 为 None。
    payload 一并返回，避免对新样式重复计算两遍。
    """
    payload = _style_payload(cell, resolver)
    if not payload:
        return None, {}
    return json.dumps(payload, sort_keys=True), payload


def _has_visible_style(cell) -> bool:
    """单元格是否携带「可见样式」：边框 / 填充 / 非 General 数字格式 / 显式对齐。

    用来筛选"有样式无值"的单元格：这类格在 Excel 里是可见的（预留行边框、色带里的空格），
    必须产出 entry；但不能把所有空白的带样式格都写进去——实测模板有 4 万余个空白格只挂了
    一个默认字体 size=11.0，全写会白涨约 0.5MB。故这里只看上述四项，**刻意不看字体**：
    字号/加粗/字色在没有内容时本就不可见。
    """
    border = cell.border
    if border is not None:
        for attr, _ in _BORDER_SIDES:
            side = getattr(border, attr, None)
            if side is not None and side.style:
                return True

    fill = cell.fill
    if fill is not None and fill.fill_type == "solid":
        return True

    if cell.number_format and cell.number_format != "General":
        return True

    align = cell.alignment
    if align is not None and (align.horizontal or align.vertical or align.wrap_text):
        return True

    return False


def _worksheet_to_sheet(
    ws: Worksheet, sheet_id: str, styles: dict, style_ids: dict, resolver: _ColorResolver
) -> dict:
    """单个 openpyxl Worksheet → Univer IWorksheetData（Partial）。

    调用方义务：styles / style_ids 是工作簿级共享字典，本函数就地写入，
    以保证样式跨 sheet 去重、id 全局唯一；resolver 由 workbook_to_univer_snapshot
    按工作簿构造一次后传入。
    """
    cell_data: dict = {}
    max_row = 0
    max_col = 0

    for row in ws.iter_rows():
        for cell in row:
            value = cell.value
            if value is None and not _has_visible_style(cell):
                continue                       # 空值且无可见样式：不产出
            row_idx = cell.row - 1
            col_idx = cell.column - 1

            entry: dict = {}
            if value is not None:
                max_row = max(max_row, row_idx)
                max_col = max(max_col, col_idx)
                if isinstance(value, str) and value.startswith("="):
                    entry["f"] = value         # 公式单元格不写值字段
                else:
                    entry["v"] = value

            style_key, style_payload = _style_key_and_payload(cell, resolver)
            if style_key is not None:
                style_id = style_ids.get(style_key)
                if style_id is None:
                    style_id = f"s{len(style_ids) + 1}"
                    style_ids[style_key] = style_id
                    styles[style_id] = style_payload
                entry["s"] = style_id

            if not entry:
                continue                       # 既不产出值也无有效样式
            cell_data.setdefault(row_idx, {})[col_idx] = entry

    merge_data = []
    for merged in ws.merged_cells.ranges:
        start, end = str(merged).split(":")
        start_row, start_col = _split_coord(start)
        end_row, end_col = _split_coord(end)
        merge_data.append({
            "startRow": start_row,
            "startColumn": start_col,
            "endRow": end_row,
            "endColumn": end_col,
        })

    # 保真：rowCount / columnCount 取「有值范围」与模板自身维度的较大者，
    # 否则预留行会被裁掉（表一/表二模板 125 行，有值仅到 29 行）。
    row_count = max(max_row + 1, ws.max_row or 0, MIN_ROW_COUNT)
    column_count = max(max_col + 1, ws.max_column or 0, MIN_COL_COUNT)

    column_data: dict = {}
    for letter, dim in ws.column_dimensions.items():
        if not letter.isalpha():
            continue                           # 分组列键（如 "A:C"）无法转列号，跳过
        col_idx = column_index_from_string(letter) - 1
        if not 0 <= col_idx < column_count:
            continue                           # Excel 幽灵列：渲染不到，纯死重
        item: dict = {}
        if dim.width is not None:
            item["w"] = _excel_col_width_to_px(dim.width)
        if dim.hidden:
            item["hd"] = 1                     # BooleanNumber: 1 = 隐藏
        if item:
            column_data[col_idx] = item

    row_data: dict = {}
    for row_idx, dim in ws.row_dimensions.items():
        r0 = row_idx - 1
        if not 0 <= r0 < row_count:
            continue
        item = {}
        if dim.height is not None:
            item["h"] = _excel_row_height_to_px(dim.height)
        if dim.hidden:
            item["hd"] = 1
        if item:
            row_data[r0] = item

    freeze: dict = {}
    if ws.freeze_panes:
        try:
            f_row, f_col = _split_coord(ws.freeze_panes)
        except ValueError:
            f_row, f_col = 0, 0
        if f_row or f_col:
            freeze = {
                "xSplit": f_col,
                "ySplit": f_row,
                "startRow": f_row,
                "startColumn": f_col,
            }

    return {
        "id": sheet_id,
        "name": ws.title,
        "hidden": 1 if ws.sheet_state == "hidden" else 0,
        "rowCount": row_count,
        "columnCount": column_count,
        "defaultColumnWidth": DEFAULT_COL_WIDTH,
        "defaultRowHeight": DEFAULT_ROW_HEIGHT,
        "freeze": freeze,
        "mergeData": merge_data,
        "cellData": cell_data,
        "rowData": row_data,
        "columnData": column_data,
    }


def workbook_to_univer_snapshot(
    wb: Workbook,
    workbook_id: str = "quota-budget",
    name: str = "预算表.xlsx",
) -> dict:
    """openpyxl Workbook → Univer IWorkbookData（JSON 可序列化 dict）。

    调用方义务：wb 须以 data_only=False 加载（否则公式只剩缓存值，公式字段会丢）；
    返回值可直接交给前端 univerAPI.createWorkbook()。
    """
    styles: dict = {}
    style_ids: dict = {}
    sheets: dict = {}
    sheet_order: list = []
    resolver = _ColorResolver(wb)

    for idx, ws in enumerate(wb.worksheets):
        sheet_id = f"sheet{idx + 1}"
        sheets[sheet_id] = _worksheet_to_sheet(ws, sheet_id, styles, style_ids, resolver)
        sheet_order.append(sheet_id)

    return {
        "id": workbook_id,
        "name": name,
        "appVersion": UNIVER_APP_VERSION,
        "locale": UNIVER_LOCALE,
        "sheetOrder": sheet_order,
        "sheets": sheets,
        "styles": styles,
    }
```

- [ ] **Step 4: 运行测试确认通过**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_xlsx_to_univer.py -q 2>&1 | tail -8
```
Expected: `16 passed`

- [ ] **Step 5: 全量测试**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q 2>&1 | tail -3
```
Expected: `60 passed`（44 + 16）

- [ ] **Step 6: Commit**

```bash
cd /home/clawhelper/telechat-latest && git add quota/backend/app/services/xlsx_to_univer.py quota/backend/tests/test_xlsx_to_univer.py
git commit -m "feat(service): workbook_to_univer_snapshot 转换器 (openpyxl → IWorkbookData)"
```

---

## Task 4: `GET /preview` 端点 + 真实模板驱动前端

**Files:**
- Modify: `backend/app/api/agent.py`（新增端点）
- Modify: `frontend/src/lib/api/preview.js`（新建）
- Modify: `frontend/src/components/BudgetWorkbook.jsx`（去掉硬编码，改读接口）

**Interfaces:**
- Consumes: `build_budget_workbook()`、`workbook_to_univer_snapshot()`
- Produces: `GET /api/agent/sessions/{session_id}/preview`
- Produces: `getPreview(sessionId) -> {snapshot, editable, coord_map}`

- [ ] **Step 1: 在 `api/agent.py` 新增端点**

在 `download_budget` 之后追加：

```python
@router.get("/sessions/{session_id}/preview")
async def preview_budget(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """返回预算表的 Univer snapshot，供前端在线预览（只读）。

    与 /download 共用 build_budget_workbook()，保证预览与下载一致。
    """
    sess_result = await db.execute(
        select(AgentSession).where(
            AgentSession.id == session_id,
            AgentSession.user_id == user.id,
        )
    )
    session = sess_result.scalar_one_or_none()
    if not session:
        raise HTTPException(404, "会话不存在")

    from app.services.budget_workbook import build_budget_workbook, has_budget_entries
    if not await has_budget_entries(db, session_id):
        raise HTTPException(404, "该会话尚未生成预算数据")

    from app.services.xlsx_to_univer import workbook_to_univer_snapshot

    wb = await build_budget_workbook(db, session)
    snapshot = workbook_to_univer_snapshot(
        wb,
        workbook_id=f"quota-budget-{session_id}",
        name=f"{session.project_name or '预算表'}.xlsx",
    )

    return {
        "snapshot": snapshot,
        "editable": {},   # P0 只读；P1 填充 可编辑列矩阵
        "coord_map": {},  # P0 只读；P1 填充 坐标→DB字段 映射
        "generated_at": _to_iso(datetime.datetime.now(datetime.timezone.utc)),
    }
```

- [ ] **Step 2: 重启后端并验证端点**

```bash
pkill -f "uvicorn app.main" 2>/dev/null; sleep 2
cd /home/clawhelper/telechat-latest/quota/backend && nohup ./.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 > /tmp/quota-backend.log 2>&1 &
sleep 8
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python - <<'PY'
import json, sys, urllib.request
sys.path.insert(0, '.')
from app.services.auth import create_access_token
tok = create_access_token({'sub': '4'})
req = urllib.request.Request(
    'http://127.0.0.1:8000/api/agent/sessions/12/preview',
    headers={'Authorization': 'Bearer ' + tok})
data = json.loads(urllib.request.urlopen(req, timeout=120).read())
snap = data['snapshot']
print('payload bytes:', len(json.dumps(data)))
print('sheet count  :', len(snap['sheetOrder']))
print('sheet names  :', [snap['sheets'][s]['name'] for s in snap['sheetOrder']])
print('styles count :', len(snap['styles']))
PY
```
Expected:
```
payload bytes: <记录实际值>
sheet count  : 14
sheet names  : ['下拉表单', '信息填写表', '参数表', '表一', ...]
styles count : <正整数>
```

> **记录 `payload bytes`** —— 这是评估首屏耗时的依据。若 > 3MB，需回头考虑对空行稀疏化。

- [ ] **Step 3: 创建 `frontend/src/lib/api/preview.js`**

```js
/**
 * 预算表在线预览 API 封装。
 */
import api from '../../api';

/** 拉取某 session 的预算表 Univer snapshot */
export const getPreview = async (sessionId) => {
  const r = await api.get(`/agent/sessions/${sessionId}/preview`, { timeout: 120000 });
  return r.data;
};
```

- [ ] **Step 4: 改造 `BudgetWorkbook.jsx` 去掉硬编码**

把 `SPIKE_SNAPSHOT` 与 `export { SPIKE_SNAPSHOT }` **整体删除**，改为从 props 接收 `sessionId` 并拉接口。新文件完整内容：

```jsx
/**
 * 预算表在线预览容器。
 *
 * P0: 只读，snapshot 由 GET /agent/sessions/{id}/preview 提供。
 * P1: 将按 editable 白名单解锁数据区。
 */
import React, { useEffect, useRef, useState } from 'react';
import { Spin, Alert } from 'antd';
import { createUniverInstance, disposeUniver } from '../lib/univer/setup';
import { getPreview } from '../lib/api/preview';

const BudgetWorkbook = ({ sessionId }) => {
  const containerRef = useRef(null);
  const univerRef = useRef(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [snapshot, setSnapshot] = useState(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError('');
    getPreview(sessionId)
      .then((data) => {
        if (cancelled) return;
        setSnapshot(data.snapshot);
      })
      .catch((e) => {
        if (cancelled) return;
        setError(e?.response?.data?.detail || e.message || '预览加载失败');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, [sessionId]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || !snapshot) return undefined;

    let cancelled = false;
    try {
      const { univer } = createUniverInstance(el, snapshot);
      if (cancelled) {
        disposeUniver(univer);
        return undefined;
      }
      univerRef.current = univer;
    } catch (e) {
      // eslint-disable-next-line no-console
      console.error('[BudgetWorkbook] Univer 初始化失败:', e);
      setError(`渲染失败: ${e.message}`);
    }

    return () => {
      cancelled = true;
      disposeUniver(univerRef.current);
      univerRef.current = null;
    };
  }, [snapshot]);

  if (error) {
    return <Alert type="error" showIcon message={error} />;
  }

  return (
    <div style={{ position: 'relative', width: '100%', height: '100%' }}>
      {loading && (
        <div style={{
          position: 'absolute', inset: 0, display: 'flex',
          alignItems: 'center', justifyContent: 'center', zIndex: 10, background: 'rgba(255,255,255,.7)',
        }}>
          <Spin size="large" tip="正在生成预算表快照..." />
        </div>
      )}
      <div
        ref={containerRef}
        style={{ width: '100%', height: '100%', minHeight: 400, background: '#fff' }}
      />
    </div>
  );
};

export default BudgetWorkbook;
```

- [ ] **Step 5: 把 `sessionId` 传下去**

`BudgetWorkbookPage.jsx` 中 `<BudgetWorkbook />` 改为：

```jsx
        <BudgetWorkbook sessionId={Number(sessionId)} />
```

- [x] **Step 6: 浏览器验收 + 产出「丢失清单」（本 Task 的核心产出）**

访问 `http://localhost:5173/agent/13/workbook`，与用 Excel 打开 `/tmp/wb_after.xlsx` 逐项对照。

逐条记录结果到本节下方（这是 P1 的决策依据）：

| 检查项 | 结果 | 证据 / 备注 |
|---|---|---|
| 14 个 sheet 全部出现且顺序与模板一致 | ✅ | 浏览器 `getSheets()` 返回 14 个，顺序 `下拉表单/信息填写表/参数表/表一/表二/表二下浮后/表三甲/表三乙/表三丙/表四主材/表四设备/表五/工程投资分析表/集成工作量细表`，与 `wb.sheetnames` 逐项相同。底部 tab 栏**只渲染 11 个**（`下拉表单`/`信息填写表`/`表三乙` 不在 tab 栏）→ 隐藏态也一致 |
| 合并单元格（表头/标题行）是否还原 | ✅ | 截图：表三甲 A1:I1 居中合并 + 第 3–4 行表头纵向/横向合并；表四设备 A1:J1、「单价(元)」跨 F:G、「合计(元)」跨 H:I；表五 A1:G1、「金额(元)」跨 D:F。snapshot `mergeData` 非空：信息填写表 47 / 表一 12 / 表四设备 11 / 表四主材 11 / 表三丙 10 / 表三甲 8 / 表五 6 |
| 列宽是否接近 Excel | ⚠️ 目视合理，**未与 Excel 逐列比对** | `columnData` 带像素值（表三甲 col0=58 / col1=117 / col2=282 / col9=97 / col10=384）；截图 A 列「序号」可正常显示（不是 1 字符被裁）、C 列「项目名称/规格程式」很宽。注意 snapshot 只含 Excel 显式设过宽的列（表三甲只有 9 列有 `w`），其余走默认宽 |
| 行高是否接近 Excel | ⚠️ **未与 Excel 比对** | `rowData` 只有极少数行含 `h`（表三甲仅第 1、2 行 = 57px / 20px），其余走默认；截图表四设备表头行较高、数据行偏矮 |
| 数字格式（千分位/两位小数）是否正确 | ✅ | 表五 D21 显示 `316,041.77`（千分位 + 两位小数）；表三甲 E9=`48.00`、F9=`5.50`、H9=`264.00`；表四设备 G/H/I 空值为会计格式 ` -   `（与 Excel 会计格式一致） |
| 加粗 / 字体颜色 | ⚠️ 部分（目视未见异常） | 各 sheet 表头行加粗正常；**未发现白底白字**（参数表/表三甲/表四设备/表五截图中黑字均可见）。**未逐格校验字体颜色** |
| 背景填充色（表头灰底等） | ⚠️ 部分 | 表三甲/表四设备/表五表头行灰底可见。**`信息填写表` 表头 #BFBFBF 未单独验证**（该 sheet 隐藏，未切到它截图；`styles` 表 430 条仍可静态断言见 Task 3 记录） |
| 边框 | ⚠️ 目视有但不完整 | 表头行边框可见；数据区主要靠网格线。**未逐格校验** |
| **公式是否算出值**（表三甲 H/I 列、表四设备 G/H/I 列） | ✅ **能算** | `表三甲!H9` `=F9*E9` → `264.00`（E9=48.00 × F9=5.50）✓；`H10` → `240.00`；`H11` `=F11*E11` → `13.75`（11.00 × 1.25）✓；`I9`/`I11` `=G9*E9`/`=G11*E11` → `0.00` ✓（G 列全 0）；`表四设备!G12/H12/I12` `=F12*E12`/`=G12*0.13`/`=G12+H12` → `0`（源格空，显示会计格式 ` - `）✓ |
| **跨表公式**（参数表 → 表二 → 表五） | ❌ **大面积失败** | 根因：**snapshot 完全没有 `definedNames` 键**（构建出的 `wb.defined_names` 有 **574** 个名字，转换器一个都没导出）。实测 1673 个公式格中 **390 个（23.3%）** 引用了这些名字 → 必然 `#NAME?`。逐格实证：`表五!D19` `=集成工作量细表!I76` → `#NAME?`（I76 本体是 `=集成总工日*305.66`，`集成总工日` 未定义）；`表五!D20` `=ROUND((表三甲.总计.公式1+表三甲.总计.公式2)*…)` → `#NAME?`；`表五!D18` → `#REF!`；`参数表!E5/E14/D53` → `#NAME?`；`表二!D6` `=ROUND(直接费+间接费+利润+销项税额,2)` → `#NAME?`；`表一!E8` `=表四设备.总计.公式1` → `#NAME?`；`表一!A1` → `#NAME?`。**跨表引用本身是能解析的**（`表二!A3` `=表一!A3` 找到了 表一），失败是「名字未定义 + 级联」，不是跨表寻址本身的锅 |
| `HLOOKUP(集成定额, ...)` 是否显示 0 而非 #N/A | ✅ | `集成工作量细表!F4` `=IFERROR(HLOOKUP(D4,集成定额,3,FALSE),0)` → `0`；`H4` → `0.00`；`F9/H9/F10/H10/F64…F73` 同族全部为 0。**但这是 IFERROR 兜底的结果，不是真算出来的**（`集成定额` 名字未定义，内层是 `#NAME?`）。反例：`参数表!D53` 的同族 HLOOKUP 没有 IFERROR → 显示 `#NAME?` |
| 中文是否正常（无方块） | ✅ | 截图：UI 文案、sheet tab、表头、项目名称、计算说明列的中文全部正常，无 □/豆腐块 |

**附 A：取证方法（可复现）**

- 服务：`:8000` uvicorn、`:5173` vite 均在跑（`vite:200`、`api:200`）
- 登录态：与 Task 2 spike 一致 —— 先打开 `/`，再 `localStorage.setItem('token', <JWT sub=4>)`（`PrivateRoute` 只判断 token 是否存在，后端按 `sub` 查 user）
- 读值（关键）：**临时**在 `setup.js` 的 `createUniverInstance` 末尾加 `if (import.meta.env.DEV) window.__univerAPI = univerAPI;`，用 `FUniver` facade：`getActiveWorkbook().getSheetByName(name).getRange(a1).getValue() / .getFormula() / .getDisplayValue()`。**验收后已还原**，`md5sum setup.js` = `e9562c6c4fc6ec22d52349e844c316db`（= HEAD 状态，`git status` 中 setup.js 无改动），本次提交不含该文件
- 截图：`/tmp/t4b_preview.png`、`/tmp/t4d_表三甲.png`、`/tmp/t4d_表四设备.png`、`/tmp/t4d_表五.png`
- **坑**：`getActiveWorkbook().setActiveSheet(name)` 只改 facade 状态、**不会重绘 canvas**（连拍三张 PNG 字节数完全相同）。切屏必须点 DOM 里的 sheet tab（`page.locator('text="表三甲"').last.click()`），点完 `getActiveSheet().getSheetName()` 会真的变

**附 B：原始逐格读取结果（`值` / `公式`）**

```
表三甲      E9  48.00 | F9  5.50 | G9 0.00 | H9  264.00  =F9*E9
                                 | I9  0.00    =G9*E9
表三甲      H11 13.75 =F11*E11   | I11 0.00    =G11*E11     (E11=11.00, F11=1.25)
表三甲      A9  1
表四设备    E12 null  | F12 null  | G12 " -   " =F12*E12 | H12 " -   " =G12*0.13 | I12 " -   " =G12+H12
表四设备    G13 " -   " =SUM(G12) | I13 " -   " =SUM(I12)
集成工作量细表 F4 0     =IFERROR(HLOOKUP(D4,集成定额,3,FALSE),0)
集成工作量细表 H4 0.00  =IFERROR(HLOOKUP(D4,集成定额,2,FALSE),0)
表五        D18 #REF!   =SUM(系统集成费.公式2:结、决算审计费用估列.公式2)
表五        D19 #NAME?  =集成工作量细表!I76
表五        D20 #NAME?  =ROUND((表三甲.总计.公式1+表三甲.总计.公式2)*资源录入工日系数*资源录入工日工资,2)
表五        D21 " 316,041.77 " =0.62*(733.569+109.263)*0.7*24*30*1.2
表五        F21 " 316,041.77 " =D21+E21
表五        D22 " -   " =SUM(表四设备!G121,表四设备!G143)*0.66%*20%
表一        A1  #NAME?  ="工程"&概算预算&"总表（表一）"
表一        E8  #NAME?  =表四设备.总计.公式1
表一        G8  #NAME?  =下浮_建设安装工程费_不含税
表二        A3  #NAME?  =表一!A3
表二        G3  #NAME?  ="表格编号:"&参数表!E5&"-2 "&地方缩写&参数表!E14
表二        D6  #NAME?  =ROUND(直接费+间接费+利润+销项税额,2)
参数表      E5  #NAME?  =VLOOKUP(项目性质,费率查询表,MATCH("专业代码",费率表头,0),0)
参数表      E14 #NAME?  =IF(是否修正="是","X","")
参数表      D53 #NAME?  =HLOOKUP(施工地区分类,冬雨季施工增加费费率表,2,FALSE)
```

**附 C：受 `definedNames` 缺失影响的公式格分布（静态统计）**

`wb.defined_names` 共 **574** 个；全簿公式格 **1673**，其中引用到这些名字的 **390**（23.3%）。
按 sheet：参数表 142/87、表一 45/23、表二 78/65、表二下浮后 79/65、表三甲 54/9、表三乙 9/4、表三丙 39/6、表四主材 305/43、表四设备 313/15、表五 75/51、工程投资分析表 17/4、集成工作量细表 99/18、信息填写表 418/0、下拉表单 0/0。（格式：公式格 / 其中引用名字）

**附 D：其他发现**

- 隐藏行还原正确：表三甲第 6/7 行、表四设备第 7/8 行、表五第 56–61 行已隐藏（截图行号可见跳过），因此 `{表三甲.定额编号}` 这类**未替换令牌不会露到正文** ✅
- 首屏默认激活 sheet = `参数表`（`sheetOrder` 里第一个非隐藏 sheet）
- 公式栏正确回显原始公式（如 `=建筑安装工程量"&概算预算&"表（表三）甲"`）
- console/pageerror 仅 2 条 `[antd: Spin] tip is deprecated` 警告（既有风格），**无 Univer 报错、无白屏**

**附 E：未验证项（明确未做，勿当作通过）**

1. 行高与 Excel 的逐行比对 —— 无 Excel 端基准可对照
2. 列宽与 Excel 的逐列数值比对 —— 同上；仅目视
3. `信息填写表` 表头 `#BFBFBF` 填充 —— 该 sheet 隐藏，未单独切屏截图
4. 字体颜色逐格校验（含「白字」个例）—— 仅目视未见异常
5. 边框逐格校验 —— 仅目视
6. 双屏/真实 GPU 浏览器下的观感 —— 本次为 headless SwiftShader 软渲染
7. `表四主材` 冻结窗格（`freeze.ySplit=103`）体感、`表一/表二/表五` 空区观感 —— 未在本次截图覆盖的 sheet 内，未验证

### Task 4 验收结论（2026-09-12）

> **修复状态（2026-09-12，浏览器复验）**：`9f262fc` 已在 `workbook_to_univer_snapshot()` 中把 Excel **定义名称展开成 A1 引用**（按工作表作用域，局部名覆盖全局名）。全簿公式格报错率**实测**：**392/1694 = 23.1%（修复前）→ 47/1673 = 2.81%（修复后）**；`#REF!` **归零**（0 个）。剩余 47 个报错 = **42 个 `#NAME?`（静态溯源全部来自外部工作簿引用 `[1]Data!…`，已无一条源自定义名称）+ 5 个 `#DIV/0!`（除零，与名字/外部引用无关）**。逐格对照、按 sheet 分布与口径见下方「复验（定义名称展开后，2026-09-12）」。
>
> **修复状态补充（2026-09-14，浏览器复验）**：`618de27` 进一步把 Excel **外部工作簿引用**（`[1]Data!…` / `[2]Data!…`）解析为本地隐藏表 —— 解析 `xl/externalLinks` 的 `<sheetDataSet>` 缓存后合成 `_ext1` / `_ext2`（均 `hidden=1`），并把公式改写成 `_ext1!$AV$98:$IG$100` 这类 A1 引用。**实测：全簿公式格报错率 47/1673 = 2.81% → 8/1673 = 0.48%；`#NAME?` 归零（42 → 0），`#REF!` 保持 0。** 剩余 8 个全为 `#DIV/0!`，且**经 `openpyxl(data_only=True)` 读模板缓存值逐格核对，模板自身同样是 `#DIV/0!`**（`参数表!C319:F319`、`工程投资分析表!D4/D5/D6/D8`）→ 与 Univer 无关。故上一段「剩余 42 个 `#NAME?`（静态溯源全部来自外部工作簿引用）」**已过时**：该问题已修复，`#NAME?` 现为 **0**。逐格对照、按 sheet 分布见下方「复验（外部引用解析后，2026-09-14）」。

**结论一句话（修复前口径，保留作对照）**：页面能打开，sheet 结构 / 隐藏态 / 合并 / 数字格式 / 中文均保真，行内算术与普通跨表引用能算出值；但**约四分之一的公式格（模板口径 392/1694 = 23.1%）会整格报错（`#NAME?` / `#REF!`）**，根因唯一 —— Excel **defined name** 与**结构化引用**未被快照导出，且错误沿引用链**向下游传播**。故：作为**只读预览可用**，作为**可信计算 / 可编辑**不可用。

**✅ 可用的**（附证据）

| 项 | 证据 |
|---|---|
| 14 sheet 全出现、顺序与模板一致 | 浏览器 `getSheets()` 返回 14 个，顺序与 `wb.sheetnames` 逐项相同（见上表 + 附 B） |
| 隐藏态正确（3 张隐藏） | 模板 `sheet_state`：`下拉表单` / `信息填写表` / `表三乙` = hidden；**DOM 复核（2026-09-12）tab 栏恰为 11 个标签**：`参数表/表一/表二/表二下浮后/表三甲/表三丙/表四主材/表四设备/表五/工程投资分析表/集成工作量细表`，3 张 hidden 确实未出现 → 隐藏态与快照、模板三方一致。截图 `/tmp/t4b_step2.png` |
| 行内算术 + 同行引用能算 | `表三甲!H9` `=F9*E9` → `264.00`（48.00×5.50）；`H11` `=F11*E11` → `13.75`；`I9` `=G9*E9` → `0.00` |
| 普通跨表引用能解析 | `表五!D22` `=SUM(表四设备!G121,表四设备!G143)*0.66%*20%` → ` - `（源格空，非报错）；`表二!A3` `=表一!A3` 的**寻址本身成功**（报错来自源格，见下） |
| `IFERROR(...,0)` 兜底生效 | `集成工作量细表!F4` / `H4` `=IFERROR(HLOOKUP(D4,集成定额,3\|2,FALSE),0)` → `0` / `0.00 `（内层其实是 `#NAME?`，被兜住） |
| 数字格式正确 | `表三甲!E9=48.00`、`F9=5.50`；`表五!D21=316,041.77`（千分位）；`表四设备!G12=" -   "`（会计格式） |
| 合并单元格还原 | snapshot `mergeData` 非空：信息填写表 47 / 表一 12 / 表四设备 11 / 表四主材 11 / 表三丙 10 / 表三甲 8 / 表五 6 |
| 中文与稳定性 | 无方块/豆腐块；console 仅 2 条 antd `Spin tip is deprecated` 警告，无 Univer 报错、无白屏 |

**❌ 修复前的失败面 —— 根因：Excel defined name 未被快照导出（已由 `9f262fc` 展开修复）**

> ⚠️ **本节三条描述已被实现者查实并更正（2026-09-12 复验）**，原文保留在下方引用块中，勿再引用旧值。

- ~~**失败率（独立静态复核，2026-09-12，模板口径）**：全簿公式格 **1694**，其中含 **defined name** 引用的 **392** 个 → **失败率 23.1%**；其中形如 `标识符.标识符[.公式N]` 的**结构化引用** 58 个（与前一项有交叠，不是并集）。~~
  - **✅ 更正 1（失败率）**：上述 392/1694 = 23.1% 是**修复前**基线，**保留作对照**。修复后浏览器实测为 **47/1673 = 2.81%**（同口径见「复验」小节）。
  - **❌ 更正 2（「结构化引用 58 个」是错的）**：**不存在结构化引用**。那 58 个（以及全部 574 个全局名）**全是定义名称**。实证：`表四设备.总计.公式1` 的类型是 `RANGE`、`attr_text` 实测 = **`表四设备!$G$161`**（`公式2`/`公式3` = `表四设备!$H$161` / `表四设备!$I$161`）。点号只是名字的**字面字符**，不是表对象-列标记（`表四设备.总计.公式1` 并不指向任何名为 `表四设备` 的表对象）。`表一!E8` 展开为 `=表四设备!$G$161` 而非 `#REF!`，也反证它是普通名字。
  - **✅ 更正 3（名字总数与类型，原文「574 个名字全是 RANGE」不准确）**：**574 全局（559 `RANGE` + 15 个 `#REF!` 破损，type=`ERROR`）+ 15 局部条目 = 589 条目**；按**唯一名**计则是 **580**（局部 15 条目只对应 10 个唯一名，其中 4 个与全局同名）。破损的 15 个都是 `表四自定义其他.*.公式N`（`#REF!`），**无公式引用它们**。匹配口径（词边界匹配、排除后接 `!`/`(`）与函数名排除规则仍然成立、无需修改。
  - **✅ 更正 4（`definedNames` 键缺失仍成立，但根因已换解法）**：构建出的 `wb.defined_names` 确实有 **574** 个名字，`/preview` 产出的 snapshot 至今**仍然没有 `definedNames` 键**（复验实测 `'definedNames' in snap == False`）。区别在于：**这次不是补导该字段，而是在生成快照时把名字展开成 A1 引用**，故 Univer 无需理解定义名称即可算出值。
  - **📌 新增事实（局部定义名称，逐格取证）**：本模板另有 **15 个工作表级局部定义名称条目**（openpyxl 挂在 `ws.defined_names`，**不在** `wb.defined_names`），对应 **10 个唯一名字**（`结束标记` 在 5 张表各一份、`集成总工日` 在 2 张表各一份）。其中**恰好 6 个被公式引用**（实测：把 `expand_defined_names` 换成恒等函数做 A/B，逐个名字按作用域回溯）：

    | 局部名 | 生效作用域 | `refers_to` | 被引用格 |
    |---|---|---|---|
    | `集成定额` | 集成工作量细表 | `[1]Data!$AV$98:$IG$100` | 16（`F4/H4/F9/H9/…/F73/H73`） |
    | `集成费工程复杂程度调整系数` | 集成工作量细表 | `[1]Data!$D$136` | 2（`C75`、`I75`） |
    | `施工再小计` | 集成工作量细表 | `集成工作量细表!$I$66` | 1（`I74`） |
    | `验收阶段小计` | 集成工作量细表 | `集成工作量细表!$I$73` | 1（`I74`） |
    | `准备阶段小计` | 集成工作量细表 | `集成工作量细表!$I$9` | 1（`I74`） |
    | `集成总工日` | **表五 / 集成工作量细表（各一份）** | `表五!$I$38` / `集成工作量细表!$I$75` | 1（`集成工作量细表!I76`） |

    **必须按工作表作用域解析（局部覆盖全局）**：**4 个局部名与全局名同名** —— `工作内容`（全局 = `[2]Data!$AU$93:$EU$93` / 局部 = `[1]Data!$AU$93:$EU$93`）、`集成定额`（`[2]Data!$AV$98:$IG$100` / `[1]Data!$AV$98:$IG$100`）、`集成属性`、`集成费工程复杂程度调整系数`。**两组都是外部工作簿引用，差别只在工作簿索引 `[1]` vs `[2]`** —— 若不做作用域覆盖，`集成定额` 会展开成 `[2]Data!…`（错的簿）。另：`工作内容` / `集成属性` 虽在 4 张表有定义，**本数据中无任何公式引用**（A/B 实测 0 命中）。
- **结构性缺口的硬证据（修复前）**：构建出的 `wb.defined_names` 有 **574** 个名字，而 `/preview` 产出的 snapshot **完全没有 `definedNames` 键** → 名字一个都没下发，Univer 只能报 `#NAME?`。**该事实至今成立，但已不再是失败根因。**
- **影响 sheet（前 5，按受影响的公式格数）**：参数表 **87**、表二 **65**、表二下浮后 **65**、表五 **53**、表四主材 **43**（全表见附 C）。占比最高的是 表二 / 表二下浮后（65/78 = **83%**、65/79 = **82%**），其次 表五 53/75 = 71%、参数表 87/144 = 60%。
- **典型样例**（`→` 左侧为修复前，右侧为 `9f262fc` 后的实测展开结果）：
  1. `表一!E8` `=表四设备.总计.公式1` → `#NAME?`；展开后 `=表四设备!$G$161`（**定义名称**，非结构化引用；`attr_text` 实测 = `表四设备!$G$161`）→ 实测值 ` -   `（源格为 0）
  2. `表二!D6` `=ROUND(直接费+间接费+利润+销项税额,2)` → `#NAME?`（4 个裸 defined name）；展开后 `=ROUND(表二!$D$8+表二!$H$15+表二!$H$22+表二!$H$23,2)` → 实测 ` 244,707.85 `
  3. `参数表!E5` `=VLOOKUP(项目性质,费率查询表,MATCH("专业代码",费率表头,0),0)` → `#NAME?`（三个操作数都是 defined name）；展开后 `=VLOOKUP(参数表!$D$5,参数表!$A$160:$T$167,MATCH("专业代码",参数表!$A$160:$T$160,0),0)` → 实测 `TSY`
  4. `表五!D20` `=ROUND((表三甲.总计.公式1+表三甲.总计.公式2)*资源录入工日系数*资源录入工日工资,2)` → `#NAME?`；展开后 `=ROUND((表三甲!$H$30+表三甲!$I$30)*参数表!$D$152*参数表!$D$151,2)` → 实测 ` 3,010.56 `
  5. `表五!D18` `=SUM(系统集成费.公式2:结、决算审计费用估列.公式2)` → `#REF!`（**区域的两个端点各是一个定义名称**，非结构化区域引用）；展开后 `=SUM(表五!$D$19:表五!$D$25)` → 实测 `#NAME?`（错误码变了 —— 根因转移为下游 `表五!D19` 的外部引用）
- **错误会向被引用方传播**：`表二!A3` `=表一!A3` 的 `#NAME?` **不是寻址失败** —— 跨表寻址成功，是源格 `表一!A3` 自身报错后**传播**过来的。故报错虽集中在少量「源头格」，视觉上却扩散到引用它的整片下游，**实际不可用面大于 23.1%**。

#### 复验（定义名称展开后，2026-09-12）

**取证方法**：重启后端（uvicorn 无 `--reload`）→ `GET /preview` 确认公式串里已无中文名字 → 浏览器读值。读值方式与前次一致：**临时**在 `setup.js` 的 `createUniverInstance` 末尾加 `if (import.meta.env.DEV) window.__univerAPI = univerAPI;`（仅 dev），用 `FUniver` facade 逐格读；**验收后已 `git checkout --` 还原**（`git diff --stat` 对该文件为空，本次提交不含它）。脚本 `/tmp/t4b_after.py`，**一次跑完、不重试**（Playwright 共 2 次运行，均在预算内）。

**读值 API**：主用 `getValue()`，并用 `getDisplayValue()` 交叉核对 —— **两者完全一致**（同为 47 报错 / 42 `#NAME?` / 0 `#REF!` / 5 其他 / 10 空），未出现「未计算返回 `null`」的情况（那 10 个 `null` 是公式本身求值为空，非未计算）。

**Step 1：服务端确认展开生效**

- `payload bytes`（`len(json.dumps(响应))`）= **578,040**；`sheet count` = **14**；`'definedNames' in snapshot` = **False**
- 用 `概算预算` / `表四设备.总计` / `系统集成费.公式2` 三个名字扫描全部 `cellData.f` → **命中 0 条**（公式串里已无中文名字）

**payload 变化（受控 A/B，同一份 `Workbook`）**：对 session 13 的同一份工作簿跑两次转换器（一次正常、一次把 `expand_defined_names` 临时替换为恒等函数）：

| | snapshot 字节数 |
|---|---|
| 修复前（不展开） | **589,760** |
| 修复后（展开） | **577,828** |
| 变化 | **−11,932（−2.02%）** |

→ **「payload 会增长」是错的，实际下降。** 原因：`json.dumps` 默认 `ensure_ascii=True`，中文名字按 6 字节/字符计（如 `表四设备.总计.公式1` = 60 字节），常比其 A1 引用（`表四设备!$G$161` = 20 字节）更长。
> 注：任务描述里 `576,691 → 564,759` 的**差值恰好也是 −11,932**，与本次受控实测吻合；**绝对值差异来自会话数据不同**（本次是 session 13）。
> ❌ **另更正一处**：任务描述里 `表四设备.总计.公式1 = 表四设备!$G$159` 有误 —— 实测 `attr_text` = **`表四设备!$G$161`**（`公式2/公式3` 分别为 `$H$161` / `$I$161`）。

**全簿公式格报错率（实测，运行时口径）**

| 指标 | 修复前（基线） | 修复后（实测） |
|---|---|---|
| 公式格总数 | 1694（模板口径）/ 1673（运行时口径） | **1673** |
| 报错格 | 392（模板口径，**静态**计数） | **47** |
| 报错率 | **23.1%** | **2.81%** |
| `#NAME?` | — | **42** |
| `#REF!` | ≥1 | **0** |
| 其他（`#DIV/0!` 等） | — | **5** |
| 求值为空（非报错） | — | 10 |

> ⚠️ 两个口径不同，勿混用：修复前的 392/23.1% 是**静态**计数（"公式串引用到 defined name 的格数 / 公式格数"，与附 C 同源），修复后的 47/2.81% 是**浏览器实测**。
> **另有一条独立佐证**：把 `expand_defined_names` 临时替换为恒等函数做 A/B（同一工作簿），**恰好 390 个公式串被改写** —— 与附 C 的运行时口径 **390 个引用名字的公式格**逐格吻合。即修复前受影响集合 = **390**（运行时口径），修复后实测报错 = **47**，**约 88% 的受阻公式被救回**。

**按 sheet 分布（修复后浏览器实测：公式格 / 报错数）**

| sheet | 公式格 | 报错 | （修复前静态口径：引用名字的公式格，附 C） |
|---|---|---|---|
| 下拉表单 | 0 | **0** | 0 |
| 信息填写表 | 418 | **0** | 0 |
| 参数表 | 142 | **4** | 87 |
| 表一 | 45 | **16** | 23 |
| 表二 | 78 | **0** | 65 |
| 表二下浮后 | 79 | **0** | 65 |
| 表三甲 | 54 | **0** | 9 |
| 表三乙 | 9 | **0** | 4 |
| 表三丙 | 39 | **0** | 6 |
| 表四主材 | 305 | **0** | 43 |
| 表四设备 | 313 | **0** | 15 |
| 表五 | 75 | **9** | 51 |
| 工程投资分析表 | 17 | **15** | 4 |
| 集成工作量细表 | 99 | **3** | 18 |
| **合计** | **1673** | **47** | 392 |

> 运行时口径的逐 sheet 公式格数（1673、表三丙 39、表四设备 313、集成工作量细表 99）与附 C **完全一致** → 「模板口径 1694 vs 运行时口径 1673」的分歧本次已复现（差异来自数据驱动的公式格，如 表三丙 28 vs 39），见「待确认」第 2 条。
> 修复后的 `工程投资分析表` 报错 15 > 修复前静态口径 4，**不是回归**：静态口径只数「**直接**引用名字的格」，实测数包含**沿引用链传播**的下游格。

**逐格对照（35 个 TARGETS：修复前 → 修复后）**

| # | 单元格 | 修复前 | 修复后（实测） | 修复后公式（展开结果） |
|---|---|---|---|---|
| 1 | 表三甲 H9 | `264.00` | `264.00` | `=F9*E9`（不变） |
| 2 | 表三甲 H11 | `13.75` | `13.75` | `=F11*E11`（不变） |
| 3 | 表三甲 I9 / I11 | `0.00` | `0.00` | `=G9*E9` / `=G11*E11`（不变） |
| 4 | 表三甲 E9/F9/G9/A9 | 48.00 / 5.50 / 0.00 / 1 | 同 | 字面值，无公式 |
| 5 | 表四设备 G12/H12/I12/G13/I13 | `" -   "` | `" -   "` | `=F12*E12` / `=G12*0.13` / `=G12+H12` / `=SUM(G12)` / `=SUM(I12)`（不变） |
| 6 | 集成工作量细表 F4 | `0`（内层 `#NAME?`，被 IFERROR 兜住） | `0` | `=IFERROR(HLOOKUP(D4,集成定额,3,FALSE),0)` → `=IFERROR(HLOOKUP(D4,[1]Data!$AV$98:$IG$100,3,FALSE),0)` |
| 7 | 集成工作量细表 H4 | `0.00` | `0.00` | 同上，列号 `2` |
| 8 | 表五 D18 | **`#REF!`** | **`#NAME?`**（仍是错误，错误码变了） | `=SUM(系统集成费.公式2:结、决算审计费用估列.公式2)` → `=SUM(表五!$D$19:表五!$D$25)` |
| 9 | 表五 D19 | **`#NAME?`** | **`#NAME?`**（未修复） | `=集成工作量细表!I76`（公式本就无名字；错误在源头 I76 的外部引用） |
| 10 | 表五 D20 | **`#NAME?`** | **` 3,010.56 `** ✅ | `=ROUND((表三甲.总计.公式1+表三甲.总计.公式2)*资源录入工日系数*资源录入工日工资,2)` → `=ROUND((表三甲!$H$30+表三甲!$I$30)*参数表!$D$152*参数表!$D$151,2)` |
| 11 | 表五 D21 / F21 | `316,041.77` | `316,041.77` | `=0.62*(733.569+109.263)*0.7*24*30*1.2` / `=D21+E21`（不变） |
| 12 | 表五 D22 | `" -   "` | `" -   "` | `=SUM(表四设备!G121,表四设备!G143)*0.66%*20%`（不变） |
| 13 | 表一 A1 | **`#NAME?`** | **`工程预算总表（表一）`** ✅ | `="工程"&概算预算&"总表（表一）"` → `="工程"&参数表!$D$13&"总表（表一）"` |
| 14 | 表一 E8 | **`#NAME?`** | **`" -   "`**（源格为 0）✅ | `=表四设备.总计.公式1` → `=表四设备!$G$161` |
| 15 | 表一 G8 | **`#NAME?`** | **` 90,736.49 `** ✅ | `=下浮_建设安装工程费_不含税` → `=表二下浮后!$D$7` |
| 16 | 表二 A3 | **`#NAME?`** | **`项目名称: 2026年广东公司超节点二期配套建设项目       建设单位名称: `** ✅ | `=表一!A3`（寻址本就成功，源格现已算得出） |
| 17 | 表二 G3 | **`#NAME?`** | **`表格编号:TSY-2 (GZ)`** ✅ | `="表格编号:"&参数表!E5&"-2 "&地方缩写&参数表!E14` → `="表格编号:"&参数表!E5&"-2 "&参数表!$D$11&参数表!E14` |
| 18 | 表二 D6 | **`#NAME?`** | **` 244,707.85 `** ✅ | `=ROUND(直接费+间接费+利润+销项税额,2)` → `=ROUND(表二!$D$8+表二!$H$15+表二!$H$22+表二!$H$23,2)` |
| 19 | 参数表 E5 | **`#NAME?`** | **`TSY`** ✅ | `=VLOOKUP(项目性质,费率查询表,MATCH("专业代码",费率表头,0),0)` → `=VLOOKUP(参数表!$D$5,参数表!$A$160:$T$167,MATCH("专业代码",参数表!$A$160:$T$160,0),0)` |
| 20 | 参数表 E14 | **`#NAME?`** | **`""`**（D14≠"是"）✅ | `=IF(是否修正="是","X","")` → `=IF(参数表!$D$14="是","X","")` |
| 21 | 参数表 D53 | **`#NAME?`** | **`0.00%`** ✅ | `=HLOOKUP(施工地区分类,冬雨季施工增加费费率表,2,FALSE)` → `=HLOOKUP(参数表!$D$19,参数表!$A$291:$E$298,2,FALSE)` |

**统计**：基线清单里的 11 个 `#NAME?` **有 10 个修复**（真值/空串，不再报错），**1 个仍为 `#NAME?`**（`表五!D19`，根因在源头的外部引用）；`表五!D18` 从 `#REF!` 变为 `#NAME?`（**仍是错误**，只是错误码随展开后的失败点改变）。其余 23 个目标格（本就正常的行内算术 / 跨表引用 / 会计格式空值）**数值与修复前完全一致**。

> ⚠️ **本小节起至「对 P1 的含义 / 建议」止（含「未验证项」「待确认」）中一切关于「外部引用 → `#NAME?`」的结论，均已被 `618de27` 修复取代**：修复后 `#NAME?` **归零**、全簿报错 **47 → 8（2.81% → 0.48%）**；`表五!D19`、`表一!H9`、`工程投资分析表!B3–B15` 均已出数，**错误不再沿引用链传播**。下文保留原文仅作「修复前」对照记录，最新结论见本节末尾「复验（外部引用解析后，2026-09-14）」。

**剩余 42 个 `#NAME?` 的根因（静态溯源，逐条核对公式文本）：全部来自外部工作簿引用 `[1]Data!…`**

- 全簿共 **18 个公式格**含 `[1]Data!`，**全部在 `集成工作量细表`**，由 **4 个局部定义名称**展开而来：

| 局部名（`集成工作量细表` 作用域） | 展开为 | 出现格数 |
|---|---|---|
| `集成定额` | `[1]Data!$AV$98:$IG$100` | 16（F/H 列 `HLOOKUP`） |
| `工作内容` | `[1]Data!$AU$93:$EU$93` | 0（本次数据未引用到） |
| `集成属性` | `[1]Data!$AV$95:$AZ$95` | 0（同上） |
| `集成费工程复杂程度调整系数` | `[1]Data!$D$136` | 2（`C75`、`I75`） |

- 16 个 F/H 列 `HLOOKUP` **都被 `IFERROR(…,0)` 包裹** → 实测显示 `0` / `0.00`（兜底，**不是真算出来的**）
- **未包裹的 2 格报错**：`集成工作量细表!C75`（`=…&TEXT([1]Data!$D$136,"0.00")&…`）与 `I75`（`=I74*[1]Data!$D$136`）→ `#NAME?`
- 传播链（实测逐格取证）：`集成工作量细表!I75` → `I76`（`=集成工作量细表!$I$75*305.66`）→ `表五!D19`（实测 `#NAME?`）→ `表五!D18` → `表五!D26` → `表一!H9` / `K9` → `表一!J9/L9/I11/J11/…`（16 个）→ `工程投资分析表!B5/B6/B8/…`（15 个）
- 即：**修复后所有剩余 `#NAME?` 都源自外部工作簿引用，已无一条源自定义名称**。实证：用全部 **580 个名字**（574 全局 ∪ 10 局部唯一名，4 个同名取并集）对快照里全部公式串做扫描，**命中 0 格** —— 且扫描口径与展开逻辑一致，**排除字符串字面量**（如 `MATCH("预备费费率",…)` / `IF(参数表!$D$100="标准",…)` 里的名字是字面量，本就不该展开）；若不排除字面量会误报 66 格。

**外部引用的实际显示结果（待裁决点的答案）**

- `集成定额` → `[1]Data!$AV$98:$IG$100`：外层有 `IFERROR` → `集成工作量细表!F4` / `H4` 等 16 格实测显示 **`0` / `0.00`**（**不是** `#REF!`，也不是空）
- `集成费工程复杂程度调整系数` → `[1]Data!$D$136`：`C75` / `I75` 未兜底 → 实测显示 **`#NAME?`**
- **结论：Univer(OSS) 把 `[n]外部!` 引用解析成 `#NAME?`（不是 `#REF!`）。** 供裁决的选项：(a) 外部引用**不展开**、保留原名（仍 `#NAME?`，但公式对读者更可读）；(b) 展开为显式 `#REF!` 让错误语义更直白；(c) 把外部工作簿数据并入本簿（唯一能真正算出值的路）。

**未验证项（明确未做，勿当作通过）**

1. 剩余 47 个报错格的**逐格坐标清单**未采集（扫描脚本的样例数组只回传前 15 个，均为 表一）；只有**按 sheet 的报错数**是实测的。
2. 5 个非 `#NAME?` 错误中，4 个已确证为 `参数表!C319:F319` 的 `#DIV/0!`；**第 5 个未逐格定位**。实测口径能确定它落在 表一 / 表五 / 工程投资分析表 / 集成工作量细表 四张表之一。**推断**为 `工程投资分析表!D4`（`=B4/B3`，`B3`=0）—— 该表公式含除法，另三张表不含；**此推断未取证**。
3. 修复前的**浏览器实测**报错率基线**未重测**（不重跑旧 commit 的 2 次 Playwright 预算），对照值取静态口径 392/1694。

**⚠️ 待确认 / 未验证**

- ~~标签栏数量~~ → **已由 DOM 复核解决：11 个，与模板 hidden 一致**（曾疑 12，未复现；证据：DOM 抓到的 11 条叶子标签 + `/tmp/t4b_step2.png`）。注：`[class*="sheet-bar"]`、`[class*="sheet-tab"]` 等猜测选择器命中均为 **0**，Univer 标签栏用的是 `univer-*` 类名；本次以「叶子节点文本 == sheet 名」的计数为准。
- ~~**模板口径与运行时口径的公式格数不一致**（本次 1694/392 vs 附 C 1673/390；且 表三丙 28 vs 39、集成工作量细表 140 vs 99、表四设备 304 vs 313）—— 说明二者并非「公式集合一致、只是数据不同」。**运行时（真实 DB）口径本次未复现**，需 DB 会话才能验。~~
  - **✅ 已由 2026-09-12 复验复现并定性**：浏览器实测运行时口径 **1673**，逐 sheet 与附 C **完全一致**（表三丙 39、表四设备 313、集成工作量细表 99）→ 两者是**同一公式集合**、差异来自**数据驱动的公式格**（模板 vs 真实 DB）。模板口径的 1694 不再用于对照，统一改用 **1673**。
- 行高 / 列宽 / 字体颜色 / 边框与 Excel 的**逐格**比对 —— 未做（无 Excel 端基准）。
- `信息填写表` 表头 `#BFBFBF` 填充 —— 该 sheet 隐藏，未单独切屏。
- `表四主材` 冻结窗格（`freeze.ySplit=103`）体感、`表一/表二/表五` 空区观感 —— 未在截图覆盖范围内。

**对 P1 的含义 / 建议（2026-09-12 按修复后实测更新）**

1. **只读预览可以上，且比修复前可信得多**。报错率 **23.1% → 2.81%**（392 → **47** / 1673），`#REF!` **归零**；基线清单里的 11 个 `#NAME?` 有 **10 个变为真值**（`表一!A1` = `工程预算总表（表一）`、`表二!D6` = ` 244,707.85 `、`参数表!D53` = `0.00%`、`参数表!E5` = `TSY` …）。剩余报错仍是**显式错误码**，不是静默错值，对读者无欺骗性。
2. **`9f262fc` 的「后端展开」路线已被浏览器实证有效，应保持不变**：只展开 `RANGE` 类型（559 全局 + 15 局部中的 RANGE 项），`FUNCTION`/`CONSTANT`/`ERROR`（15 个 `#REF!` 破损名）一律跳过；并按**工作表作用域**解析（局部名覆盖全局名）—— 这是唯一能正确处理 `集成总工日` 在 `表五` / `集成工作量细表` **同名两份局部定义**的方式。**不要回头去补导 `definedNames`**：Univer(OSS) 是否消费该字段仍**未验证**，而"展开"已有实测背书。
3. **P1 的瓶颈已从「定义名称」转移到「外部工作簿引用 `[1]Data!`」**：剩余 **42 个 `#NAME?` 全部**源自它（4 个局部名展开而来，全在 `集成工作量细表`，再沿引用链传播到 表五 / 表一 / 工程投资分析表）。这是**数据可及性**问题而非引用语法问题，需产品决策：(a) 外部工作簿数据并入本簿（唯一能真正算出值的路）；(b) 接受这部分保持 `#NAME?`/`0` 并在 UI 标注；(c) 外部引用不展开、显式渲染为 `#REF!` 以便一眼识别。**裁决前，含外部引用的区域不要纳入可编辑面。**
4. **可编辑化的建议面（据修复后实测）**：以下 sheet 已**全绿**、是代价最小收益最直接的编辑面 —— 信息填写表（418 公式 / 0 报错）、表四设备（313 / 0）、表四主材（305 / 0）、表二下浮后（79 / 0）、表二（78 / 0）、表三甲（54 / 0）、表三丙（39 / 0）、表三乙（9 / 0）。**仍应保持只读并标注**：表一（45 / 16）、工程投资分析表（17 / 15）、表五（75 / 9）、集成工作量细表（99 / 3）。
5. **「不要把可编辑公式排进 P1」的依据已部分失效**：名字已展开，编辑公式**不再必然**把 `#NAME?` 固化进用户数据。但**外部引用区域的例外仍在** —— 建议收紧为「可编辑公式仅限不含外部引用的区域」，而非全面禁止。
6. **顺手清掉两个误导性口径**：①「结构化引用 58 个」不存在（见上）；② 修复前的 392/1694（模板口径）**只数"直接引用名字的格"**，会**低估**传播后的实际报错面（例：`工程投资分析表` 静态 4 vs 实测 15）。后续评估一律用**浏览器实测 + 运行时 1673 口径**。

#### 复验（外部引用解析后，2026-09-14）

**修复**：`618de27 fix(xlsx_to_univer): 解析外部工作簿缓存为本地隐藏表 (消除预览 #NAME?)`。机制：解析 `xl/externalLinks/*.xml` 的 `<sheetDataSet>` 缓存，把 `[1]Data!…` / `[2]Data!…` 各合成一张本地隐藏表 `_ext1` / `_ext2`，并把公式里的外部引用改写成 `_ext1!$AV$98:$IG$100` 这类 A1 引用。

**Step 1：服务端 HTTP 核对（`GET /api/agent/sessions/13/preview`）**

| 项 | 实测 |
|---|---|
| `payload bytes`（`len(json.dumps(响应))`） | **621,324**（当时的测量值。2026-09-16 复测：**session 13 = 615,176 B**、session 12 = 612,326 B —— `1e79796` 去掉未被引用的 `_ext2` 后下降） |
| sheet 数 | **16**（当时含 `_ext2`。2026-09-16 复测：**15** = 14 张业务表 + 隐藏表 `_ext1`） |
| sheet 顺序 | `下拉表单, 信息填写表, 参数表, 表一, 表二, 表二下浮后, 表三甲, 表三乙, 表三丙, 表四主材, 表四设备, 表五, 工程投资分析表, 集成工作量细表, _ext1, _ext2` |
| **真实外部引用残留**（正则 `\[\d+\][^\s!"\]()]*!`） | **0** ✅ |
| `_ext1` | `hidden=1`，有值格 **582** ✅ |
| `_ext2` | `hidden=1`，有值格 **582** ✅ |

> 注意：合成表**排在 sheetOrder 末尾**，14 张模板表的相对顺序不变（`names[:14]` 与模板 14 表逐一相同）。

**Step 2a：全簿报错率（浏览器实测，一次 `page.evaluate` 内读完全部 1673 个公式格）**

| 指标 | 修复前（`9f262fc` 后，基线） | **修复后（`618de27`，本次实测）** |
|---|---|---|
| 公式格总数 | 1673 | **1673** |
| 报错格 | 47 | **8** |
| 报错率 | **2.81%** | **0.48%** |
| `#NAME?` | 42 | **0** ✅ |
| `#REF!` | 0 | **0** ✅ |
| 其他（全为 `#DIV/0!`） | 5 | **8** |
| 求值为空（非报错） | 10 | **0** |

**按 sheet 分布（本次实测：公式格 / 报错数）**

| sheet | 公式格 | 报错 | （修复前实测报错） |
|---|---|---|---|
| 下拉表单 | 0 | **0** | 0 |
| 信息填写表 | 418 | **0** | 0 |
| 参数表 | 142 | **4**（`C319:F319`，`#DIV/0!`） | 4 |
| 表一 | 45 | **0** | 16 |
| 表二 | 78 | **0** | 0 |
| 表二下浮后 | 79 | **0** | 0 |
| 表三甲 | 54 | **0** | 0 |
| 表三乙 | 9 | **0** | 0 |
| 表三丙 | 39 | **0** | 0 |
| 表四主材 | 305 | **0** | 0 |
| 表四设备 | 313 | **0** | 0 |
| 表五 | 75 | **0** | 9 |
| 工程投资分析表 | 17 | **4**（`D4/D5/D6/D8`，`#DIV/0!`） | 15 |
| 集成工作量细表 | 99 | **0** | 3 |
| _ext1 | 0 | **0** | — |
| _ext2 | 0 | **0** | — |
| **合计** | **1673** | **8** | 47 |

**剩余 8 个报错的定性：Excel 模板自身同样是 `#DIV/0!`，不是预览缺陷**

用 `openpyxl(..., data_only=True)` 读模板缓存值逐格核对：

- `参数表!C319:F319`：模板缓存 = **`#DIV/0!`**；公式 `="应用软件费×"&TEXT(C318/应用软件费/0.4,"0.00%")&"×"&TEXT(0.4,"0.00%")`，分母 `应用软件费` = 0
- `工程投资分析表!D4/D5/D6/D8`：模板缓存 = **`#DIV/0!`**；公式 `=B4/B3`…`=B8/B3`，`B3` = 0

→ **修复后已无任何 `#NAME?` / `#REF!`；这 8 个除零在 Excel 里也一样。**

**Step 2b：关键格逐格对照（`getValue()` / `getDisplayValue()` 两者一致）**

| sheet | 格 | 修复前 | **修复后实测** | 修复后公式 | 模板参照值 |
|---|---|---|---|---|---|
| 集成工作量细表 | F4 | `0`（内层 `#NAME?` 被兜住） | `0` | `=IFERROR(HLOOKUP(D4,_ext1!$AV$98:$IG$100,3,FALSE),0)` | 0 |
| 集成工作量细表 | H4 | `0.00 ` | `0.00 ` | 同上，列号 `2` | — |
| 集成工作量细表 | F73 | `0` | `0` | `=IFERROR(HLOOKUP(E73&D73,_ext1!$AV$98:$IG$100,3,FALSE),0)` | 0 |
| 集成工作量细表 | **H73** | `0.00 `（内层 `#NAME?`） | **`0.00 `（数字，非报错）** | 同上，列号 `2` | 0 |
| 集成工作量细表 | C75 | `#NAME?` | **`集成工日总计（集成工日合计×工程复杂程度调整系数1.00）`** ✅ | `="集成工日总计（集成工日合计×工程复杂程度调整系数"&TEXT(_ext1!$D$136,"0.00")&"）"` | 同字符串（逐字一致） |
| 集成工作量细表 | I73 | `#NAME?`（传播） | **`23.00 `** | `=SUM(I68:I72)` | 41 |
| 集成工作量细表 | I74 | `#NAME?`（传播） | **`678.00 `** | `=SUM(集成工作量细表!$I$9,集成工作量细表!$I$66,集成工作量细表!$I$73)` | 41 |
| 集成工作量细表 | I75 | `#NAME?`（源头） | **`678.00 `** | `=I74*_ext1!$D$136` | 41 |
| 集成工作量细表 | I76 | `#NAME?`（源头） | **`207237.48`** ✅ | `=集成工作量细表!$I$75*305.66` | 12532.06 |
| 表五 | D18 | `#REF!` → `#NAME?` | **` 526,289.81 `** ✅ | `=SUM(表五!$D$19:表五!$D$25)` | — |
| 表五 | **D19** | `#NAME?` | **` 207,237.48 `** ✅ | `=集成工作量细表!I76` | 12532.06 |
| 表五 | D20 | `3,010.56` | ` 3,010.56 `（不变） | `=ROUND((表三甲!$H$30+表三甲!$I$30)*参数表!$D$152*参数表!$D$151,2)` | — |
| 表五 | D21 | `316,041.77` | ` 316,041.77 ` | `=0.62*(733.569+109.263)*0.7*24*30*1.2` | — |
| 表五 | **D26** | `#NAME?`（传播） | **` 788,755.26 `** ✅ | `=ROUND(SUM(表五!$D$6:表五!$D$18),2)` | 2320112.17 |
| 表五 | F21 | `316,041.77` | ` 316,041.77 ` | `=D21+E21` | — |
| 表一 | A1 | `#NAME?` | `工程预算总表（表一）`（上一修复已救回） | `="工程"&参数表!$D$13&"总表（表一）"` | — |
| 表一 | E8 | `" -   "` | `" -   "` | `=表四设备!$G$161` | 0 |
| 表一 | G8 | ` 90,736.49 ` | ` 90,736.49 ` | `=表二下浮后!$D$7` | 5246.61 |
| 表一 | **H9** | `#NAME?` | **` 788,755.26 `** ✅ | `=表五!$D$26` | 2320112.17 |
| 表一 | I11 | `" -   "` | `" -   "` | `=ROUND(表一!$J$10*参数表!$D$30,2)` | — |
| 工程投资分析表 | **B3** | `#NAME?` | **`0.00`** ✅ | `=表一!$E$8` | 0 |
| 工程投资分析表 | **B4** | `#NAME?`/`#DIV/0!` | **`90,736.49`** ✅ | `=表一!$G$8` | 5246.61 |
| 工程投资分析表 | **B5** | `#NAME?` | **`788,755.26`** ✅ | `=表一!$H$9` | 2320112.17 |
| 工程投资分析表 | **B6** | `#NAME?`/`#DIV/0!` | **`0.00`** ✅ | `=表一!$I$11` | 0 |
| 工程投资分析表 | **B8** | `#NAME?` | **`879,491.75`** ✅ | `=SUM(B3:B7)` | 2325358.78 |
| 工程投资分析表 | **F8** | `#NAME?` | **`87.95 `** ✅ | `=B8/10000` | 232.535878 |
| 工程投资分析表 | **B14** | `#NAME?` | **`87.95 `** ✅ | `=ROUND(B8/10000,2)` | 232.54 |
| 工程投资分析表 | **B15** | `#NAME?` | **`96039.05 `** ✅ | `=A14-B14` | 95894.46 |
| 表二 | A3 | `#NAME?` | `项目名称: 2026年广东公司超节点二期配套建设项目       建设单位名称: `（上一修复已救回） | `=表一!A3` | — |
| 表二 | G3 | `#NAME?` | `表格编号:TSY-2 (GZ)`（上一修复已救回） | `="表格编号:"&参数表!E5&"-2 "&参数表!$D$11&参数表!E14` | — |
| 表二 | D6 | `#NAME?` | ` 244,707.85 `（上一修复已救回） | `=ROUND(表二!$D$8+表二!$H$15+表二!$H$22+表二!$H$23,2)` | — |

**逐格结论**

1. **全部 18 个「外部引用格」都不再报错**，且 `_ext1` 的数据**确实参与了计算**（不是"仅仅不报错"）——决定性证据：`集成工作量细表!I75 = I74*_ext1!$D$136` 实测 `678.00`，与 `I74 = 678.00` 联立 ⇒ **`_ext1!$D$136` = 1**（与模板 `D136=1` 一致）；`C75` 的 `TEXT(_ext1!$D$136,"0.00")` 也渲染出 `1.00`。
2. **错误不再沿引用链传播**：`集成工作量细表!I75 → I76 → 表五!D19`，`表五!D26 → 表一!H9 → 工程投资分析表!B5` 两条链末端的实测值**逐级相等**（`I76 = 表五!D19 = 207,237.48`；`表五!D26 = 表一!H9 = 工程投资分析表!B5 = 788,755.26`）⇒ 链上每一环都真的算出了值。
3. **与模板参照值对照：数量级 / 类型全部合理，无数值异常**。差异全部可由「session 13 的真实业务数据 ≠ 模板自带样例数据」解释，且**结构关系一致**：模板 `表五!D19 = 集成工作量细表!I76`（12532.06 = 12532.06），本次同为 `207237.48 = 207237.48`；模板 `表一!H9 = 表五!D26`（2320112.17），本次同为 `788755.26`。`I76 = I75 × 305.66 = 678 × 305.66 = 207,237.48` 算术自洽。
4. **一处需要标注、但不是缺陷**：`F73` / `H73` 实测为 `0` / `0.00`，公式是 `IFERROR(HLOOKUP(E73&D73, _ext1!$AV$98:$IG$100, n, FALSE), 0)`。模板缓存值**同样是 0** ⇒ Excel 本身也算 0。但**从显示值无法区分「真取到 0」与「HLOOKUP 未命中、被 IFERROR 兜底为 0」**——`E73&D73` 的拼接键若不命中表头即走兜底。此格的语义强度**弱于** `I75`/`C75`（后者有上面第 1 条那样的取值实证）。
5. **超出任务判据的一格**：任务判据要求「`H73`（工日）应能算出数字」—— 实测返回的是**数字 `0.00`，不是报错**，判据成立；但它是 `IFERROR` 兜底路径下的 `0`，**不宜表述为"工日真算出来了"**（工日真值体现在 `I73/I74/I75`）。

**Step 2c：标签栏**

- 「叶子节点文本 == sheet 名」计数 = **11** ✅，且正是预期 11 张：`参数表, 表一, 表二, 表二下浮后, 表三甲, 表三丙, 表四主材, 表四设备, 表五, 工程投资分析表, 集成工作量细表`
- `_ext1` / `_ext2` 的叶子文本命中 **0** ⇒ 隐藏表未泄漏到标签栏 ✅
- （`wb.getSheets()` 返回全部 **15** 张 —— 当时为 16 张，`1e79796` 去掉 `_ext2` 后为 15；2026-09-16 复测。说明「11」是**渲染层**的隐藏态生效，不是数据层缺失）
- 截图：`/tmp/t_ext_after.png`（默认表）、`/tmp/t_ext_after_jicheng.png`（`集成工作量细表`）、`/tmp/t_ext_after_gongcheng.png`（`工程投资分析表`）

**本次新发现的坑（验收脚本方法论）**

1. **判「是否还有外部引用残留」的正则不能是朴素 `\[\d+\]`**：模板里有**文号字符串字面量**，如 `="按财建[2016]504号文计算，按50%计列"`，朴素正则会把它误判成外部工作簿引用而**虚报残留**。必须要求 `]` 后紧跟 `!`，即 `\[\d+\][^\s!"\]()]*!`。该坑已有测试固化：`test_snapshot_leaves_bracket_year_literals_untouched`（断言该格公式原文不变）。
2. Univer 标签栏选择器：`[class*="sheet-bar"]` 命中 0，真实钩子是 `data-u-comp`；本次沿用「叶子节点文本 == sheet 名」计数（与上次口径一致，11 与上次结论相同）。
3. 取证方式：**临时**在 `setup.js` 的 `createUniverInstance` 中 `createWorkbook()` 之后加 `if (import.meta.env.DEV) window.__univerAPI = univerAPI;`（仅 dev），用 facade 在**一次** `page.evaluate` 内读完 1673 格；**验收后已 `git checkout --` 还原**，`git diff --stat` 对该文件为空，本次提交不含它。脚本与截图均在 `/tmp`，不提交。

**Step 3：上一位执行者对 `tests/test_xlsx_to_univer.py` 的断言改动是否诚实（只判断，未改动）**

改动共 2 处（`git show 618de27 -- quota/backend/tests/test_xlsx_to_univer.py`）：

1. `test_real_template_converts_without_error`：`assert len(snap["sheetOrder"]) == 14` → `== 16`。
   - **动机正当**（修复确实新增 2 张合成表，旧断言必然失败），**没有删断言、没有弱化任何行为断言** ⇒ **不属于"为了通过而放宽"的作弊**。
   - **但守卫被削弱**：该断言的**意图**是「14 张模板表都在、顺序正确」。改成 `16` 后，这个数字**不再与模板内容挂钩** —— 若模板将来多一张表、或外部链接解析失败导致只合成 1 张（甚至 0 张），只要总数凑成 16 就会通过。该测试**其余断言只覆盖 3 个名字**（`names[0] == "下拉表单"`、`"表三甲" in names`、`"集成工作量细表" in names`），**不足以守住「14 张模板表按序」**。
   - **判定：必要但不足 —— 把一条精确守卫换成了弱计数守卫。建议改法**（本次 Step 1 实测 `names[:14]` 与模板 14 表逐一相同，故此写法可过）：
     ```python
     TEMPLATE_SHEETS = ["下拉表单", "信息填写表", "参数表", "表一", "表二", "表二下浮后",
                        "表三甲", "表三乙", "表三丙", "表四主材", "表四设备", "表五",
                        "工程投资分析表", "集成工作量细表"]
     assert names[:14] == TEMPLATE_SHEETS                     # 14 张模板表按序，不变
     assert sorted(names[14:]) == ["_ext1", "_ext2"]          # 合成表只追加在末尾
     ```
     （等价写法：`assert [n for n in names if not n.startswith("_ext")] == TEMPLATE_SHEETS`。）
2. `test_real_template_hidden_sheets_are_flagged`：`["下拉表单","信息填写表","表三乙"]` → 追加 `"_ext1","_ext2"`。
   - 仍是**精确集合相等**，**守卫强度未变**（多出/漏掉任一隐藏表都会失败）⇒ **诚实**。
   - 小瑕疵：把「模板自身的隐藏表」与「合成表」混在一条断言里，语义不够清晰；可拆成两条，但**不构成弱化**。
3. 新增 `tests/test_external_link_resolve.py`（117 行）是**正向补强**：断言 `_ext1`/`_ext2` 存在且 `hidden == 1`、缓存值按 `t` 属性定型（`int` / `str`）、`t="str"` 保留前导零（`"00"` 不得变成 `0`）、快照里外部引用残留为空、以及**文号字面量不被误改**。均为真实行为断言。

- [ ] **Step 7: Commit**

```bash
cd /home/clawhelper/telechat-latest && git add quota/backend/app/api/agent.py quota/frontend/src/lib/api/preview.js quota/frontend/src/components/BudgetWorkbook.jsx quota/frontend/src/pages/BudgetWorkbookPage.jsx
git commit -m "feat(preview): GET /preview 端点 + 前端接入真实 snapshot"
```

---

## Task 5: `BudgetEditorPage` 加「在线预览」按钮

**Files:**
- Modify: `frontend/src/pages/BudgetEditorPage.jsx:43-52`

**Interfaces:**
- Consumes: 路由 `/agent/:sessionId/workbook`（Task 2 已注册）
- Produces: 顶栏两个按钮 —— 「在线预览」(default) + 「下载预算表」(primary)

- [ ] **Step 1: 加 import**

在 `BudgetEditorPage.jsx` 顶部 import 区，把：

```jsx
import { ArrowLeftOutlined, DownloadOutlined } from '@ant-design/icons';
```

改为：

```jsx
import { ArrowLeftOutlined, DownloadOutlined, FileExcelOutlined } from '@ant-design/icons';
```

- [ ] **Step 2: 替换顶栏右侧按钮为 Space 包裹的两个按钮**

把第 49-51 行：

```jsx
        <Button type="primary" icon={<DownloadOutlined />} onClick={handleDownload} size="large">
          下载预算表
        </Button>
```

替换为：

```jsx
        <Space>
          <Button
            icon={<FileExcelOutlined />}
            size="large"
            onClick={() => navigate(`/agent/${sessionId}/workbook`)}
          >
            在线预览
          </Button>
          <Button type="primary" icon={<DownloadOutlined />} onClick={handleDownload} size="large">
            下载预算表
          </Button>
        </Space>
```

> 设计意图：「在线预览」用 default 次级样式放在左侧，「下载预算表」保持 primary 最右，形成"先看 → 再下载"的操作节奏。

- [ ] **Step 3: 验证 JSX 无语法错误**

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx vite build 2>&1 | tail -8
```
Expected: `✓ built in ...`

- [ ] **Step 4: 浏览器验收**

访问 `http://localhost:5173/agent/13/budget`

Expected:
1. 顶栏右上角出现**两个**按钮：`[在线预览] [下载预算表]`
2. 「下载预算表」仍是蓝色 primary，「在线预览」是白底 default
3. 点「在线预览」→ 跳转 `/agent/13/workbook`，渲染出预算表
4. 在 workbook 页点「返回预算表编辑器」→ 回到 `/agent/13/budget`，**5 个结构化表格正常加载**（验证自动刷新）
5. 点「下载预算表」→ 仍能正常下载 xlsx（未被破坏）

- [ ] **Step 5: Commit**

```bash
cd /home/clawhelper/telechat-latest && git add quota/frontend/src/pages/BudgetEditorPage.jsx
git commit -m "feat(editor): 顶栏新增「在线预览」按钮 (紧邻下载按钮左侧)"
```

---

## Task 6: 端到端验收

**Files:** 无代码改动，仅验证

- [ ] **Step 1: 确认两个服务在跑**

```bash
curl -s -m 5 http://127.0.0.1:8000/api/health; echo
ss -ltn 2>/dev/null | grep -E ':(8000|5173)'
```
Expected: `{"status":"ok"}` + 两个端口都在 LISTEN

- [ ] **Step 2: 后端全量测试**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q 2>&1 | tail -3
```
Expected: `82 passed`

> **2026-09-16 实测（本次 Task 6 重做）：`82 passed, 10 warnings in 24.57s`。**
> 演进：原 plan 的 `51 passed` → 2026-09-12 的 `71 passed` → **本次 `82 passed`**。该数字已随 **Task 3** 及此后 5 个提交（`9f262fc` 定义名称展开、`618de27` 外部引用解析、`2caf44e` 补字体族、`5c1c276` `color-scheme: light`、`1e79796` 去冗余 `_ext2` + 加固断言）继续增长（相对 71 共 +11）。

- [ ] **Step 3: 前端构建 + 确认首屏未打包 Univer**

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx vite build 2>&1 | tail -15
```
Expected: `✓ built in ...`，且产物中出现独立的 `BudgetWorkbookPage-*.js` chunk（**注意不是 `BudgetWorkbook-*.js`** —— 实际文件名取自页面组件名）；`index-*.js` 中不含 Univer。

> **2026-09-16 实测（本次）：`✓ built in 1.81s`；`dist/assets/BudgetWorkbookPage-q_1oYfop.js 5,487.11 kB │ gzip 1,539.50 kB`；`dist/assets/index-gSxWvfII.js 1,573.12 kB │ gzip 506.89 kB`。** 另有 1 条 chunk 体积告警（>500 kB），属既有。

可用下面命令复验：

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && grep -l "Univer" dist/assets/index-*.js 2>/dev/null && echo "❌ Univer 进了首屏" || echo "✅ Univer 未进首屏"
```
Expected: `✅ Univer 未进首屏`

- [ ] **Step 4: 预览与下载一致性（架构底线复验）**

> ### ⚠️ 原「0 不一致」结论的证据无效 —— 本节已于 2026-09-16 重做
>
> 原 Task 6（`cdb5c17`）的结论是「值不一致数 = 0」，但那份证据**不可证伪**：
>
> 1. **脚本不自证（根因）**：循环把「快照缺格」与「值相同」都归入「不报错」（`if cell is None: continue`），却**从不输出「实际比较了多少格」**。于是只要键类型写错，**每一格都会被 `continue` 跳过**，输出仍是一个漂亮的 `0` —— 与「真的一致」**完全不可区分**。控制器复述的执行版脚本即用 int 键去查 JSON 快照：
>
>    ```python
>    sc = cd.get(cell.row - 1, {}).get(cell.column - 1)   # ← 错的：JSON 往返后键是 str
>    if sc is None:
>        continue
>    ```
>
>    **本次核对**：该 int 键写法**不在**本 plan 的 `cdb5c17` 文本里（文本里已经是 `cd.get(str(r - 1), {})...`，见 `git show cdb5c17:quota/docs/superpowers/plans/2026-09-12-excel-online-preview.md`）。故「int 键」一条按**执行版脚本**记，plan 文本同版另有下面的缺陷 2。
> 2. **覆盖面不足**：plan 文本的脚本只比 **session 12 的 `表三甲` 一张表**、且只比「有值非公式」格，却在 P0 结论里被表述为「session 12 与 session 13 **逐 sheet、逐格**比对」。
>
> **本次重做的两条修正**：
> - 一律用 **`str` 键**查找（`/preview` 走 HTTP 后 `cellData` / `rowData` / `columnData` 的键全部变成字符串，`"0"` 而非 `0`；兼容 int 只为防御）；
> - 把**「实际比较格数」**作为**自证指标**打进输出 —— **该数为 0 就说明又在空比**，无论不一致数是多少都不可采信。

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python - <<'PY'
import json, urllib.request
from openpyxl import load_workbook
from app.services.auth import create_access_token

tok = create_access_token({'sub': '4'})
H = {'Authorization': 'Bearer ' + tok}

def at(cd, r, c):
    """注意：JSON 往返后键是 str。兼容 int 只为防御。"""
    row = cd.get(str(r))
    if row is None:
        row = cd.get(r) or {}
    cell = row.get(str(c))
    if cell is None:
        cell = row.get(c)
    return cell

for SID in (12, 13):
    req = urllib.request.Request(f'http://127.0.0.1:8000/api/agent/sessions/{SID}/preview', headers=H)
    snap = json.loads(urllib.request.urlopen(req, timeout=180).read())['snapshot']
    req = urllib.request.Request(f'http://127.0.0.1:8000/api/agent/sessions/{SID}/download', headers=H)
    open(f'/tmp/wb_final_{SID}.xlsx', 'wb').write(urllib.request.urlopen(req, timeout=120).read())

    wb = load_workbook(f'/tmp/wb_final_{SID}.xlsx')
    snap_names = [snap['sheets'][s]['name'] for s in snap['sheetOrder']]
    tmpl_in_snap = [n for n in snap_names if not n.startswith('_ext')]

    missing = [n for n in wb.sheetnames if n not in snap_names]
    print(f'=== session {SID} ===')
    print(f'  xlsx 表数={len(wb.sheetnames)}  快照表数={len(snap_names)}  快照非_扩展表={len(tmpl_in_snap)}')
    print(f'  xlsx 有而快照缺的表: {missing or "无"}')
    print(f'  快照表序前 14 与 xlsx 一致: {tmpl_in_snap == list(wb.sheetnames)}')

    total_val = mism = 0
    snap_f_coords = set()
    xlsx_f_coords = set()
    samples = []
    for name in wb.sheetnames:
        ws = wb[name]
        sids = [s for s in snap['sheetOrder'] if snap['sheets'][s]['name'] == name]
        if not sids:
            continue
        cd = snap['sheets'][sids[0]]['cellData']
        for row in ws.iter_rows():
            for cell in row:
                v = cell.value
                key = (name, cell.coordinate)
                is_f = isinstance(v, str) and v.startswith('=')
                sc = at(cd, cell.row - 1, cell.column - 1)
                if is_f:
                    xlsx_f_coords.add(key)
                    if sc is not None and sc.get('f'):
                        snap_f_coords.add(key)
                    continue
                if v is None:
                    continue
                total_val += 1
                if sc is None:
                    mism += 1
                    if len(samples) < 5: samples.append(f'  快照缺格 {name}!{cell.coordinate}: xlsx={v!r}')
                    continue
                if sc.get('v') != v:
                    mism += 1
                    if len(samples) < 5: samples.append(f'  值不符 {name}!{cell.coordinate}: xlsx={v!r} snap={sc.get("v")!r}')
    # 反向：快照里有 f 但 xlsx 该格不是公式
    for name in wb.sheetnames:
        sids = [s for s in snap['sheetOrder'] if snap['sheets'][s]['name'] == name]
        if not sids: continue
        cd = snap['sheets'][sids[0]]['cellData']
        for rk, row in cd.items():
            for ck, c in row.items():
                if c.get('f'):
                    from openpyxl.utils import get_column_letter
                    coord = f'{get_column_letter(int(ck)+1)}{int(rk)+1}'
                    key = (name, coord)
                    if key not in xlsx_f_coords:
                        snap_f_coords.add(key)
    print(f'  比较过的「有值非公式」格数 = {total_val}   ← 必须 > 0，否则说明又在空比')
    print(f'  其中不一致 = {mism}')
    for s in samples: print(s)
    print(f'  xlsx 公式格 {len(xlsx_f_coords)}  快照对应有 f 的 {len(snap_f_coords & xlsx_f_coords)}')
    only_xlsx = xlsx_f_coords - snap_f_coords
    only_snap = snap_f_coords - xlsx_f_coords
    print(f'  xlsx 有公式但快照无 f: {len(only_xlsx)} {sorted(only_xlsx)[:5]}')
    print(f'  快照有 f 但 xlsx 非公式: {len(only_snap)} {sorted(only_snap)[:5]}')
    wb.close()
PY
```

**2026-09-16 实测输出（原样粘贴）**

```
=== session 12 ===
  xlsx 表数=14  快照表数=15  快照非_扩展表=14
  xlsx 有而快照缺的表: 无
  快照表序前 14 与 xlsx 一致: True
  比较过的「有值非公式」格数 = 4209   ← 必须 > 0，否则说明又在空比
  其中不一致 = 0
  xlsx 公式格 1662  快照对应有 f 的 1662
  xlsx 有公式但快照无 f: 0 []
  快照有 f 但 xlsx 非公式: 0 []
=== session 13 ===
  xlsx 表数=14  快照表数=15  快照非_扩展表=14
  xlsx 有而快照缺的表: 无
  快照表序前 14 与 xlsx 一致: True
  比较过的「有值非公式」格数 = 4284   ← 必须 > 0，否则说明又在空比
  其中不一致 = 0
  xlsx 公式格 1673  快照对应有 f 的 1673
  xlsx 有公式但快照无 f: 0 []
  快照有 f 但 xlsx 非公式: 0 []
```

**判据逐条对账**

| # | 判据 | session 12 | session 13 |
|---|---|---|---|
| 1 | `比较过的格数` > 0（几百以上） | **4209** ✅ | **4284** ✅ |
| 1' | `不一致 = 0` | **0** ✅ | **0** ✅ |
| 2 | `xlsx 有而快照缺的表` = 无 | **无** ✅ | **无** ✅ |
| 3 | 快照非 `_ext` 表序与 xlsx 一致 | **True** ✅ | **True** ✅ |
| 4 | `xlsx 有公式但快照无 f` = 0 | **0** ✅ | **0** ✅ |
| 5 | 两个 session 都过 | ✅ | ✅ |

> **第 4 条的口径（重要，勿误读）**：比的是**「哪些格是公式」的坐标集合**，**不是公式串内容**。快照里的公式已把定义名称与外部引用**展开**成 `_ext1!$AV$98:$IG$100` 这类本地 A1 引用（`9f262fc` / `618de27` 的**有意行为**），而 xlsx 保留原始写法 `[1]Data!…`。二者公式串本就不同，**不代表公式被改坏**。
> 反向也验了：`快照有 f 但 xlsx 非公式 = 0`（两个 session 均为 0），即快照没有凭空多出公式格。

> 补充现状：快照 **15 张表** = 14 张业务表 + 隐藏表 `_ext1`（`hidden=1`）；`_ext2` 已由 `1e79796` 去掉（不再合成未被引用的外部链接）。

- [ ] **Step 5: 人工验收清单**

> **执行口径（2026-09-16 重做）**：系统 Python 的 **Playwright 1.59.0** + Chromium（`~/.cache/ms-playwright/chromium-1217`），viewport 1440×900；`localStorage.setItem('token', …)` 注入（`create_access_token({'sub':'4'})`）。
> **浅色与深色各跑一遍**（`color_scheme='light'` / `'dark'`）。理由：`5c1c276` 修的正是**只在深色偏好下才出现**的 `color-scheme` 类缺陷，只跑浅色会整类漏检。
> **关键格数值**用 `window.__univerAPI` 读渲染后的值：临时在 `setup.js` 的 `createUniverInstance` 里 `univerAPI.createWorkbook(...)` 之后插入 `if (import.meta.env.DEV) { window.__univerAPI = univerAPI; }`，**跑完已 `git checkout --` 还原**（`git diff --stat` 为空）。

| 项 | 浅色 | 深色 |
|---|---|---|
| `/agent/13/budget` 顶栏两个按钮 | ✅ 全部 button 文本含「在线预览」「下载预算表」（同页另有 `返回预算助手`/`新增行`/`保存修改`/`删除` 等结构化编辑器按钮） | 未跑（该页与色偏好无关） |
| 「在线预览」→ 渲染出预算表 | ✅ 点按钮后 URL 变 `http://localhost:5173/agent/13/workbook`；`canvas` 数 = **3** | ✅ 直接开 `/agent/13/workbook`，`canvas` 数 = **3** |
| 标签栏 **11** 个、可切换、**无「新建工作表」** | ✅ 叶子节点文本 == 表名：**11/11 全部各命中 1 次**（参数表 / 表一 / 表二 / 表二下浮后 / 表三甲 / 表三丙 / 表四主材 / 表四设备 / 表五 / 工程投资分析表 / 集成工作量细表）。**可切换**：点「集成工作量细表」→ 活动表 `参数表 → 集成工作量细表`（`getActiveSheet().getSheetName()`），同区域截图字节 `161,436 → 166,775`。**无「+」**：`[data-u-comp="sheet-bar-append-button"].univer-mr-2` = **0**；`innerText` 无「新建工作表」、无「+」 | 未重跑（同判据，浅色已验；深色下标签栏同样渲染） |
| 「返回预算表编辑器」→ 结构化表格正常 | ✅ URL 回到 `http://localhost:5173/agent/13/budget`，`innerText` 含「表三甲」 | 未跑 |
| 「下载预算表」仍可用 | ✅ `expect_download()` 捕获，文件名 `预算表.xlsx`（含「预算表」），存于 `/tmp/t6_downloads/light/` | 未跑 |
| `/agent`（聊天页）首屏未加载 Univer | ✅ `document.querySelectorAll('canvas').length === 0` | 未跑 |
| **深色下工具栏可用** | 不适用 | ✅ 见下方「深色字体下拉实测」 |
| 关键格数值不再是 `#NAME?` | ✅ 见下方「关键格数值实测」 | 未重跑 |
| 控制台 | `console.error` **4** 条、`pageerror` **0** 条 —— 2× antd `Spin tip is deprecated`（浅色）+ 1× React `Attempted to synchronously unmount a root while React was already rendering`（浅色）+ 1× antd `Spin tip is deprecated`（深色）。**4 条全部为已知既有**（antd 弃用告警、Univer 在 effect cleanup 内卸载自身 React root 的 dev-only 告警） | 同左（已含在 4 条内） |

截图：`/tmp/t6_light_1_agent.png`、`/tmp/t6_light_2_budget.png`、`/tmp/t6_light_3_workbook.png`、`/tmp/t6_light_3b_tabswitch.png`、`/tmp/t6_light_4_back.png`；`/tmp/t6_dark_1_workbook.png`、`/tmp/t6_dark_2_font_dropdown.png`、`/tmp/t6_dark_3_toolbar.png`（均为无头软件渲染 SwiftShader WebGL，非真实 GPU 浏览器）。

**深色字体下拉实测（`color_scheme='dark'`）**

- 控件：工具栏里一个 `input.univer-bg-transparent`（`value="Times New Roman"`，位于 x=195 y=129，173×29）—— 正是 `5c1c276` 注释里描述的「工具栏字体/字号 input（bg-transparent）」。
- 点开后弹层 **`li` 数 = 13**（Arial / Times New Roman / Tahoma / Verdana / 微软雅黑 / 宋体 / 黑体 / 楷体 / 仿宋 / 新宋体 / 华文新魏 / 华文行楷 …）。
- `li` 颜色直方图 = `{"rgb(27, 28, 31)": 13}` → **白色文字项（`rgb(255, 255, 255)`）数 = 0** ✅（修复前该弹层是「白底 + UA ButtonText 白字」的空白大块）。
- 位置：控件底 `y=158`，最上一个 `li` `y=176` → **全部在控件下方** ✅。

**关键格数值实测（`window.__univerAPI` 读渲染值）**

| 表 | 格 | value / display |
|---|---|---|
| 集成工作量细表 | `H73` | `0.00 ` |
| 表五 | `D19` | ` 207,237.48 ` |
| 表五 | `D26` | ` 788,755.26 ` |
| 表一 | `H9` | ` 788,755.26 ` |
| 工程投资分析表 | `B4` | `90,736.49` |
| 工程投资分析表 | `B5` | `788,755.26` |
| 工程投资分析表 | `B8` | `879,491.75` |

**7 格全部不再是 `#NAME?`** ✅（`getSheets()` 同时回报 15 个表名 = 快照 15 张表，含隐藏表）。

> **与旧记录的两处出入（如实记录，勿按旧结论引用）**
> 1. 旧记录称「`/agent` 页面 HTML 中 `/univer/i` 匹配为 `false`」，**本次实测为 `true`**（原因未查明：dev 模式下 Vite 内联注入的内容也可能命中该子串）。**该字符串判据不可靠**，首屏是否加载 Univer 应以 `canvas` 数 = 0 为准 —— 本次该判据 ✅。
> 2. 旧记录称标签栏最左端有 icon-only「+」（`sheet-bar-append-button`）。本次：**带 `.univer-mr-2` 的计数 = 0** ✅，但**不带该类的同名 `data-u-comp` 仍有 1 个**（34×27 @ x≈39, y≈853）。查 `@univerjs/sheets-ui@0.25.1` 源码：`+` 按钮的 `className` **硬编码为 `univer-mr-2`** 且被 `addSheetButtonShow &&` 短路（bundle 行 23186），而 `SheetBarMenu`（行 21806）与左右滚动按钮（行 23196/23200）**复用同一个 `SheetBarButton` 组件**，故该 `data-u-comp` **不是「+」的专属标识**。**残留的那 1 个究竟是哪个按钮未直接验证**（Playwright 运行次数已用尽）。判据「无 `.univer-mr-2`」= 0 ✅、`innerText` 无「新建工作表」✅。

- [ ] **Step 6: 把 Task 4 Step 6 的「丢失清单」整理成结论**

写入本 plan 末尾的「P0 结论」小节，作为 P1 是否追加样式映射的依据。

- [ ] **Step 7: 最终提交**

```bash
cd /home/clawhelper/telechat-latest && git add -A quota/docs/superpowers && git commit -m "docs(plan): 记录 P0 验收结果与样式/公式丢失清单"
```

---

## Summary

| Task | 状态 | 改动 | 新增文件 |
|------|------|------|----------|
| 0 | ✅ | 分支 + pytest testpaths | - |
| 1 | ✅ | 抽 `build_budget_workbook()` 单一建表真源 | `services/budget_workbook.py`、`tests/xlsx_diff.py`、`tests/test_budget_workbook.py` |
| 2 | ✅ | Univer OSS spike（最高风险前置） | `lib/univer/setup.js`、`components/BudgetWorkbook.jsx`、`pages/BudgetWorkbookPage.jsx` |
| 3 | ✅ | `workbook_to_univer_snapshot()` 转换器 | `services/xlsx_to_univer.py`、`tests/test_xlsx_to_univer.py` |
| 4 | ✅ | `GET /preview` + 前端接真实数据 + 丢失清单 | `lib/api/preview.js` |
| 5 | ✅ | 顶栏「在线预览」按钮 | - |
| 6 | ✅ | 端到端验收（2026-09-16 **重做**：一致性检查改用 `str` 键 + 自证比较格数；浅色 / 深色各 1 次 Playwright） | - |

**共计 7 个任务，7 个新文件 / 6 个修改文件。**

> 状态口径：Task 6 由本次端到端运行直接验证；Task 0–5 的打勾取自本 plan 内各 Task 的完成记录与交付物存在性，Task 6 **未**逐项复验其代码，仅通过端到端行为间接覆盖。

---

## P0 结论

> 本节按 **Task 6 重做（2026-09-16）** 的实测更新。其中 §1 / §3 的数字是**本次一手实测**；§2 的报错率两项取自本 plan「Task 4 复验（外部引用解析后，2026-09-14）」的浏览器实测（`page.evaluate` 一次读完 1673 个公式格），**本次未复测该口径**（原因见 §2 末）。命令、脚本与原始输出见上方各 Step 与「复验」小节。

### 1. 功能可用性：闭环打通 ✅

「生成 → 预览 → 下载」闭环在 session 13 上完整跑通（浅色 + 深色两遍）：

- 后端全量测试 **`82 passed, 10 warnings in 24.57s`**。
- `/agent/13/budget` 顶栏两按钮齐备（`在线预览`、`下载预算表`），浅色下由 Playwright 实际点中。
- `在线预览` → `/agent/13/workbook`：`canvas` 数 = **3**；快照 **15 张表**（14 张业务表 + 隐藏表 `_ext1`），底部标签栏 **11** 个（另 3 张 hidden：下拉表单 / 信息填写表 / 表三乙），叶子节点文本对 11 个表名**各命中 1 次**；点「集成工作量细表」活动表由 `参数表` 切到它（截图字节 `161,436 → 166,775`）。
- `下载预算表` → `expect_download()` 捕获，文件名 `预算表.xlsx`，**202,503 bytes**（`/tmp/t6_downloads/light/预算表.xlsx`）。同次 Step 4 落盘的 `/tmp/wb_final_13.xlsx` = 202,502 bytes、`wb_final_12.xlsx` = 201,902 bytes —— 逐次运行的 zip 时间戳带来 ±1 字节抖动，故与旧记录的 202,502 bytes **实质一致**（不是「已过时」）。
- `返回预算表编辑器` → 回到 `/agent/13/budget`，页面含「表三甲」。

### 2. 预览保真度：`#NAME?` 归零，报错率 0.48%；剩余 8 个是模板自带的 `#DIV/0!` ✅

公式格报错率的演进（同一分母口径 = 全簿公式格数）：

| 阶段 | 报错格 / 公式格 | 报错率 |
|---|---|---|
| `9f262fc` 前（静态基线） | 392 / 1694 | 23.1% |
| `9f262fc`（定义名称展开） | 47 / 1673 | 2.81% |
| **`618de27`（外部引用解析为本地隐藏表 `_ext1`）** | **8 / 1673** | **0.48%** |

- **`#REF!` 归零**；**`#NAME?` 归零（42 → 0）** —— 外部工作簿引用 `[1]Data!…` 已由 `618de27` 解析为本地隐藏表（把 `xl/externalLinks` 的 `<sheetDataSet>` 缓存合成 `_ext1`，公式改写为 `_ext1!$AV$98:$IG$100` 这类 A1 引用）。`_ext2` 不再合成（`1e79796`）。
- 剩余 **8 个 `#DIV/0!` 是模板自带，不是预览缺陷**。本次（2026-09-16）用 `openpyxl(data_only=True)` 独立复核模板 `quota/backend/app/templates/预算模板.xlsx` 的缓存值：
  - `工程投资分析表!D4 / D5 / D6 / D8` → **全部 `#DIV/0!`** ✅
  - `参数表!C319 / D319 / E319 / F319` → **全部 `#DIV/0!`** ✅
- 本次新测的公式格数（用于对齐上面分母口径）：session 13 = **1673**、session 12 = **1662**。
- 快照现状：**15 张表**（14 业务 + `_ext1`，`_ext1` 为隐藏表）。

> ⚠️ **报错率本身本次未复测**，两条原因：① Playwright 次数（3 次）用于浅/深色 UI 验收，未留给「读全部公式格」的遍历；② `/preview` 返回的快照里，公式格**不带缓存值**（本次实测 session 12 / 13 的「带缓存值」格数**均为 0**），因此**无法从快照复算该口径** —— 复算必须回到浏览器渲染后的值。故此处引用 2026-09-14 的浏览器实测，并已用模板缓存值独立佐证「8 个 `#DIV/0!` 来自模板」这一条。

### 3. 架构底线：守住 ✅

- **预览所见 == 下载所得（本次重做，证据已做实）**：改用 **`str` 键**查 JSON 快照，并以**「实际比较格数」自证**。session 12 实比 **4209** 格、session 13 实比 **4284** 格，**不一致均为 0**；两个 session 均满足：xlsx 表名快照无缺、快照非 `_ext` 表序与 xlsx 一致、**公式格坐标集合完全对齐**（`xlsx 有公式但快照无 f = 0`，反向 `快照有 f 但 xlsx 非公式 = 0`）。详见上方 Step 4（含**原证据为何无效**的说明）。
- **首屏不为预览付打包代价**：`npx vite build` 产出独立懒加载 chunk `BudgetWorkbookPage-*.js`（**5,487.11 kB / gzip 1,539.50 kB**）；`grep -l Univer dist/assets/index-*.js` 无命中 → **`✅ Univer 未进首屏`**；`/agent` 聊天页首屏 `canvas` 数 = **0**。（首屏 `index-*.js` = 1,573.12 kB。）
- **深色偏好下工具栏可用**：`color_scheme='dark'` 下点开字体下拉，`li` 数 = **13**、白色文字项 = **0**、弹层全部位于控件下方 —— `5c1c276` 的 `color-scheme: light` 修复**回归通过**。

### 4. 遗留与 P1 建议

| 遗留 | 建议 | 理由 |
|---|---|---|
| ~~标签栏最左端 icon-only「+」（`sheet-bar-append-button`）~~ | **已关闭** | `b3ad0ce` 起在 `setup.js` 传 `footer.addSheetButtonConfig.show=false`；本次复验 `.univer-mr-2` 计数 = **0**、`innerText` 无「新建工作表」。旧记录的「未通过」是 `5c1c276` 之前的状态。（注意：`data-u-comp="sheet-bar-append-button"` 是通用 `SheetBarButton` 的标识，`SheetBarMenu` 与滚动按钮复用，因此裸计数仍有 1 个，**不能**当「+」的证据。） |
| ~~外部工作簿引用 `[1]Data!…`~~ | **已解决** | `618de27` 把外部链接缓存解析为本地隐藏表 `_ext1`，`#NAME?` 42 → **0**，报错率 2.81% → **0.48%** |
| 样式映射（边框 / 底色 / 列宽 / 数字格式） | **P1 追加，不阻塞 P0** | 快照结构已能承载样式；`2caf44e` 已补字体族等部分属性；P0 的目标是「值可信」，已达成 |
| 数据区可编辑化 | **P1 再做** | 需先定义写回契约（哪些格可写、写回哪张表、与结构化编辑器如何同步），是设计问题不是实现问题 |
| 预览页 chunk 5.49 MB（gzip 1.54 MB） | **P1 体积优化** | 隔离目标达成，但首屏懒加载块很重（见 Task 2 遗留 C6） |
| `/agent` 页面 HTML 里 `/univer/i` 本次命中 `true` | **换判据** | 该字符串判据不可靠（本次与旧记录结论相反）；首屏是否加载 Univer 应看 `canvas` 数 = 0 |

**结论：P0 目标达成。** 生成 → 预览 → 下载闭环可用；**预览与下载值一致已有可证伪的证据**（4209 / 4284 格实比、0 不一致、公式格坐标集合全对齐）；首屏无 Univer 打包代价；深色偏好下的字体下拉回归通过。剩余问题均已定位为**明确的 P1 范围**，无阻断项。原「唯一需要 P1 收口的读数与语义不符项」（标签栏「+」）已随 `b3ad0ce` 关闭。

---

## Task 1 完成记录与审查遗留（2026-09-12）

**状态：完成** —— `9d62927`（主体重构）+ `a38de36`（清理多余 import）

**验收证据**
- 搬移块 **169 / 169** 行；唯一差异 `sql_select(x)` → `select(x)`（原文件是函数内别名 `from sqlalchemy import select as sql_select`，新模块用模块级 `select`；实测 `sql_select is select` 为 `True`，行为等价）
- 逐格对比 **`IDENTICAL`**；审查者另做 **zip 成员级逐字节对比**，仅 `docProps/core.xml` 的 `dcterms:modified` 时间戳不同（同一代码连跑两次字节数就会 ±1）
- `44 passed`
- spec 合规审查**两轮通过**；代码质量审查 **Approve，0 Critical**
- 约束核对：未建分支 / 未用 worktree / 未 push；`quota/data/quota.db` 未被提交；模板 md5 未变

**审查遗留项（已登记，均不阻塞 P0）**

| # | 级别 | 内容 | 处理时机 |
|---|---|---|---|
| I1 | Important | `tests/test_budget_workbook.py` 名义上守卫 `build_budget_workbook`，实际只断言**模板文件**的 sheet 列表、**从未调用被测函数** → 捕获不到新模块的回归（sheet 重排块的 `except: pass`、表三甲/丙"无数据时仍清空数据区"分支）。根因在 **plan Step 9 给出的测试代码本身**（执行者"照抄不发挥"是当时正确做法） | 随 **Task 4** 一起改成真正调用 `build_budget_workbook`：`tests/conftest.py` 已隔离 `DATA_DIR`，`app/database.py` 有 `init_db()` / `async_session`，项目已在 `asyncio_mode = auto` 下跑；可断言 `wb.sheetnames == EXPECTED_SHEETS` 且 `wb["参数表"]["D3"].value == session.project_name` |
| I2 | Important | `budget_workbook.py:192` 的 `from app.api.integration_workload import prefill_workload_entries` 使依赖方向倒置为 `services/ → api/`（原在 `api/` 内部时是 api→api）。今天是函数内延迟导入所以能跑，但属**潜伏 import 环** | 后续把 `prefill_workload_entries` 下沉到 service 层，api 路由与 `budget_workbook` 都从那里导入。**纯搬移契约禁止在本 PR 内改动** |
| M1 | Minor | `build_budget_workbook` docstring 的 `session` 属性清单**列错**：多列了 `materials_raw` / `equipment_confirmed`（`equipment_confirmed` 是 `prefill_workload_entries` 自己按 session_id 从 DB 读的）。实测只访问 4 个：`id` / `equipment_budget_config` / `project_name` / `file_path`。契约不准比没有契约更糟（写 fake 的人会去补用不到的属性） | 可顺手修（1 行） |
| M2 | Minor | `build_budget_workbook(db, session)` 的 `session` 缺类型注解。建议 `TYPE_CHECKING` 下标注 `app.agent.models.AgentSession`，**不要**为此改签名（属行为外重构） | 可选 |
| M3 | Minor | `tests/xlsx_diff.py` docstring 只写了"对比维度"，没写**盲区**：不比对 `docProps/core.xml`（时间戳）、zip 成员顺序与元数据、**行高**、单元格样式 / 数字格式 / 边框 / 填充、defined names、`sheet_state`、打印设置、图片。注意 **Task 4 Step 6 的验收清单里恰好有"行高"一项**，而工具不比对行高 | Task 4 迭代时补声明 + 考虑加行高比对 |
| M4 | Minor | `xlsx_diff.diff()` 用宽松相等（`if va != vb`），Python 里 `True == 1`、`False == 0` 成立 → "布尔单元格被改成数字"这类回归**看不见** | 可选加固：`type(va) is not type(vb) or va != vb`（注意别把 `1` / `1.0` 误报为差异，`NaN` 需单独处理） |
| M5 | Minor | `xlsx_diff.py` 的 `max_report` 无法从命令行指定；`dump` / `diff` / `main` 缺类型注解 | 可选打磨 |
| M6 | Minor | `budget_workbook.py` docstring 的"单一建表真源是架构底线"表述过于绝对：仓库里 `scripts/generate_budget.py` 的 `main()` 与 `services/budget.py` 的 `export_budget_excel()` 仍在合成工作簿（project_id 维度）。建议限定为"`/download` 与 `/preview` 的单一真源"；"供 /preview 共用"目前是前瞻表述（`/preview` 见 Task 4） | 可选 |
| Q8 | 建议 | `download_budget` 会先 `has_budget_entries()` 再 `build_budget_workbook()`，对 `budget_entries` 查两次。**判定为建议而非缺陷**：它是 spec §6.3"`/preview` 需回 404"的直接支撑；`has_budget_entries` 走 `id` + `limit(1)` 命中索引，成本可忽略；成功路径 +1 次、**空数据路径反而 −2 次**；现在改会破坏本次等价性验证 | 不处理 |

**明确不做**：不为 I2 / Q8 在本 PR 内改动搬移块或改签名 —— 本 PR 最有价值的资产就是那份"169 行逐行可验证"的等价性证据，任何"顺手优化"都会销毁它。`build_budget_workbook` 内部（表四 / 表三甲丙 / 集成工作量 / 表五 D21 四段）确有天然抽取点，但**等 `/preview` 落地并被验证之后**，再用本 PR 刚建好的 `xlsx_diff` 当安全网去拆。

**顺带修正 plan 自身缺陷**：Task 1 Step 2 的 `xlsx_diff.py` 代码块已按交付内容为准；Task 0 Step 1 的分支步骤已标记取消（用户拒绝建分支）；控制器在 Task 1 派发脚本里给的 `sed -n '84,252p'` 行号在清理 5 行后失效（实际块边界变为 `79,247`）—— 后续任务引用行号时**必须自行定位，不要沿用硬编码行号**。

---

## Task 2 完成记录与审查遗留（2026-09-12）

**状态：完成** —— `6840bd3`（Univer OSS spike）

**验收证据**
- `@univerjs-pro` 计数 **0**（门禁通过）；`package.json` 只有 `@univerjs/core` + `@univerjs/preset-sheets-core`，**无 `presets`**
- 版本：两者均 `0.25.1`
- `vite build` ✅ 无解析错误；**`✅ Univer 未进首屏`**，隔离为独立 chunk `BudgetWorkbookPage-*.js`
- dev server transform ✅（`setup.js` 的 4 个 import 均被重写到 `.vite/deps/`）
- **视觉验收：用 Playwright + Chromium 无头实跑（不是推测）** —— 环境里恰好有这两个工具，推翻了"无法验证"的假设：
  - canvas 渲染成功；中文 UI 完整（开始/公式/数据 功能区、常规、计数: 2、100%）
  - 表格内容渲染：`序号 | TSY3-031 | 安装低端局域网交换机 (厂家直装30%) | 台 | 11`
  - sheet 标签 `表三甲 / 表三丙` 可切换，切到表三丙正确渲染第 2 张表
  - **生产构建 0 console error / 0 page error**
  - **卸载验证**：3 个 canvas → 点「返回预算表编辑器」→ **0 个 canvas**；StrictMode 下每次挂载都走一遍 create→dispose→create
  - 局限：无头软件渲染（SwiftShader WebGL），非真实 GPU 浏览器

**⚠️ 已修正的 plan 缺陷（重要）**
`IPreset.plugins` 的类型是 `Array<PluginCtor | [PluginCtor, options]>` —— **裸 ctor 与元组混在同一数组**（实测 @0.25.1：运行时 **12 项 = 4 裸 + 8 元组**；源码数组 13 项 = 5 个非数组，其中 1 个是被 preset 自身 `.filter(p => !!p)` 滤掉的三元 + 8 个元组）。plan 原模板写的 `const [ctor, options] = entry` 会在首个裸 ctor（`UniverNetworkPlugin`）上抛 `TypeError: entry is not iterable`。Step 4 已改为：

```js
const [ctor, options] = Array.isArray(entry) ? entry : [entry, undefined];
```

**⚠️ spike snapshot 自身缺陷（不影响结论，Task 4 自然消失）**
Step 5 的 `SPIKE_SNAPSHOT` 内部矛盾：sheet1 同时设了 `mergeData`(A1:B1) 与 B1 的值 `定额编号`。合并单元格只保留左上角值 → sheet1 表头看不到 `定额编号`（sheet2 无合并、正常显示，正好反证原因）。实现者按原样实现并如实标出 —— 处理正确。

**遗留**

| # | 级别 | 内容 |
|---|---|---|
| C6 | 重要 | 预览页 chunk **5.49 MB（gzip 1.54 MB）** —— 隔离目标达成，但首屏很重。后续需做体积优化：按需引入 sheets 子包、检查 preset 是否带入了用不到的插件 |
| C1 | 信息 | `pnpm remove @univerjs/presets` 后 `node_modules/.pnpm` 物理残留 27 个 `@univerjs-pro+*` + 22 个 `@univerjs+preset-*` 目录（`pnpm install` 不剪枝）。已核实**不可达、不在依赖图中**（`pnpm why` 返回空）、`node_modules` 被 gitignore → **不影响提交物与构建**。`rm -rf node_modules` 被 safe-delete 守卫拒绝，**决定不清理** |
| C3 | 观察 | dev-only React 警告 `Attempted to synchronously unmount a root while React was already rendering`（Univer 在 effect cleanup 内卸载自己的 React root）。生产构建无此问题 |
| C4 | 观察 | 新增 2 个 `'React' is defined but never used` lint 错误，属项目既有风格（`npx eslint src` 原有 98 problems / 89 errors）。按"不做计划外改动"未处理 |
| C5 | 观察 | 冷缓存首次加载有 ~30 条 `Identifier "…" already exists` —— Vite 依赖预优化导致模块二次求值，热启动归零，生产构建无此现象 |

**代码质量审查结论：Approve（0 Critical）**，但它独立读了上游源码，查出 4 条 Important。**两条必须在 Task 4 之前修**：

| # | 级别 | 内容 | 处置 |
|---|---|---|---|
| I1 | Important | **`setup.js` 的「等价手写实现」表述不成立**。上游 `createUniver` 源码是 `new Univer({ logLevel: d.WARN, ...config, override })` —— **强制 `logLevel: WARN`**；手写版没传 → `LogLevel` 默认 `3`(INFO)，而 `@univerjs/core` 单包内有 **53 处 `.log(`** → **上游抑制的 INFO 日志会真的打到生产 console**。（验收里"0 console error"统计不到 `console.log`，所以没暴露。） | **Task 4 前修**：`new Univer({ logLevel: LogLevel.WARN, locale, locales })`；并把 docstring 从"等价"改为"只复刻本项目用到的行为；已知差异：省略 `logLevel`/`override`/`collaboration`" |
| I3 | Important | **缺"预设契约自检"**：若上游把 `plugins` 改成对象数组/改名/返回空数组，`seen`/`registerPlugin` 不会可靠抛错 → **白画布 + 无报错**（`BudgetWorkbook.jsx` 只 `console.error`）。这正是 **Task 4 第一次喂真实 snapshot** 时的主要静默失败面 | **Task 4 前修**：加 3 行守卫 —— `plugins` 为空则 throw；`typeof ctor !== 'function'` 则 throw，附"请对照 setup.js 顶部版本号回归 Task 2 验收" |
| I4 | Important | **全仓无 ErrorBoundary，而 `App.jsx` 是仓库第一个 `lazy()`**。React 19 下 lazy 的 promise reject 会向上冒泡**卸载整个 root** → **整站白屏**（不只是预览页）。触发条件：弱网、重新部署后旧 chunk 404。5.3MB 是仓库最大 chunk，加载窗口最长、失败概率最高 | **必须在 Task 5 把入口按钮暴露给用户之前**补最简 ErrorBoundary（约 30 行）|
| I2 | Important | `package.json` 用 `^0.25.1`，而 `setup.js` 注释宣称"锁定"——**真正钉死版本的只有 lockfile**。手写代码复制的是上游内部实现细节（`plugins` 混类型形态、去重语义、`FUniver.newAPI`），patch 版本可静默改掉 | Task 4 前改为精确版本 `"0.25.1"`，与 I3 自检形成自动防护 |

**审查者的两条重要纠正（我记错了）**：
1. **"`sessionId` 未被使用"不成立** —— `BudgetWorkbookPage.jsx:24` 的返回按钮用了它。真正缺口是 `sessionId` **没有传给 `<BudgetWorkbook />`**，那正是 Task 4 要补的 wiring。**不要把 `:10` 当死代码删掉**（会连带弄坏返回按钮）。
2. **"5 裸 + 7 元组"数字错误** —— 实际源码数组 13 项 = 5 非数组（含 1 个会被 preset 自身 `.filter(p => !!p)` 滤掉的三元）+ 8 元组，**运行时 12 项 = 4 裸 + 8 元组**。结论（必须用守卫）不变，但具体数字错了会误导下一个人逐项核对。→ `setup.js` 注释需更正。

**体积结论（M9，审查者实测产物后给出，纠正了我的方向性误判）**：
- ❌ **`manualChunks` 细分在这里有害无益**：5.3MB 的 `BudgetWorkbookPage-*.js` 只被这一个 lazy 路由引用，拆开只会把 1 个请求变 N 个并引入加载瀑布，总传输量不变
- ✅ **`preset-sheets-core` 没有带入多余的 feature preset**（产物中检索 `conditional`/`find-replace`/`thread-comment` 均 0 命中）→「按需裁剪插件」已是最优，无进一步空间
- ✅ **~70 个 locale chunk 无需处理**：来自 `engine-render` 的断词 pattern，**已是动态 import、各自独立 chunk、不在 5.3MB 内**
- **大头全是必需品**：`engine-formula`(~2.7MB) + `engine-render`(~1.5MB) + `opentype.js`(~1MB) + `docs-ui`。要再降只能"放弃 Univer UI 只留 canvas"或"服务端出图" = 方案级变更
- **结论：先不动，把 gzip 1.53MB 记为"已知成本"**；等 P1 出现第二个 Univer 消费方时再考虑 `manualChunks`

**其他 Minor（多为 Task 4 整体重写时自然消失，仅登记）**：`BudgetWorkbook.jsx` 的 `cancelled` 守卫是死代码（`createUniverInstance` 是同步的）｜`createUniverInstance` 构造中途失败缺清理路径（Task 4 喂真实 snapshot 后概率上升）｜默认参数 `snapshot = SPIKE_SNAPSHOT` 会让"漏传"静默渲染假数据｜`export { SPIKE_SNAPSHOT }` 是死导出｜`Spin tip=` 在 antd 6.4.3 已 deprecated（`main.jsx`/`AgentChatPage` 同款，属既有风格；**Task 4 的 plan 代码块又复制了一次，复制前应统一改 `description`**）。

**M8（需用户决定）**：`package-lock.json` 被 git 跟踪，但本次只更新了 `pnpm-lock.yaml`，且该 `package-lock.json` 中 `univerjs` 命中数 **= 0** → 在此目录跑 `npm ci` 会直接失败。**双锁文件是既有问题，但本次把它从"理论漂移"变成"实际不可构建"**。建议删除或 gitignore `package-lock.json`，与"前端只用 pnpm"的约束一致。

> **流程层面的教训（值得记）**：本次两个真实缺陷（`Array.isArray` 守卫、`logLevel`）**都源自 plan 提供的代码块本身**，而执行者"照抄不发挥"在当时是正确的（Task 2 的验收就是逐字复现）。**plan 的代码块必须被当作"待验证的假设"而非"权威答案"** —— 派发后续任务时要明确要求执行者对照 `node_modules` 实际代码复核 plan 片段，而不是直接粘贴。

---

## Task 3 完成记录与审查遗留（2026-09-12）

**状态：完成** —— 四笔提交：
- `56a6433` feat(service): workbook_to_univer_snapshot 转换器（首版）
- `ef367c7` fix(xlsx_to_univer): 补 hidden/hd/单位换算/主题色解析, 并收紧网格口径（U1–U12）
- `e070fad` docs(plan): 同步 Task 3 代码块/测试与 spec 颜色映射至最终实现
- `1746f88` chore(xlsx_to_univer): 修正 U6 注释/补 bl 断言/rgb+tint/veryHidden/主题顺序可读性（F1–F7）

**交付物**：`backend/app/services/xlsx_to_univer.py`（**498 行**）、`backend/tests/test_xlsx_to_univer.py`（**17 个测试**）

**验收证据**
- 单文件 `17 passed`、全量 **`61 passed`**
- payload **576,691 B**（修复前首版 384,058 B）
- `hidden sheets = ['下拉表单', '信息填写表', '表三乙']`
- `cl` 黑字:白字 = **88 : 1**（主题色方向经**独立方法**验证未倒挂：若反了会成 1:88）
- `#BFBFBF` 背景格 = **2,097**（theme=0 + tint=-0.25 的 tint 验算：255×0.75=191.25→191=0xBF）
- `columnData` 键为 int、A 列 5.0 字符→`{'w':40}`、C 列 98.25→`{'w':693}`、max key 12 < columnCount 13（越界裁剪生效）
- spec 合规审查 **✅ 通过**（含独立验证主题色方向）；代码质量审查 **Approve（有条件）**，条件已由 F1–F7 收口

### ⚠️ 新增的「plan 缺陷」教训（本任务又两处）

1. **单位换算**：plan 原文写 `{"w": width}` 直接透传。实测 openpyxl 列宽是**字符数**、行高是**磅**，而 Univer 的 `w`/`h` 是**像素** → 不换算会把 `序号` 列渲染成 5px 被裁。**这是 plan 级错误，全靠执行者对照类型定义才发现。**
2. **测试计数**：plan 写"8 个测试"、"52 passed"，实际测试文件只有 **7 个** `test_` 函数、全量应为 **51**。已在 plan 内改正。
3. **U6 注释依据不实（F1 修正）**：我曾写"否则预留行会被裁掉"，但实测第 30–125 行**既无值也无可见样式** → `rowCount=125` 的真实效果是"与 Excel used range 一致（Excel 同样显示这些空行）"，**不是**保住预留行边框。注释已改为与事实相符。

### ⚠️ openpyxl ↔ Univer 的 5 个硬坑（已固化进实现与测试）

1. 列宽 **字符数 → 像素**（`chars*7+5`）
2. 行高 **磅 → 像素**（`pt*4/3`）
3. **theme 色索引方向相反**：Excel `theme="n"`（0=lt1, 1=dk1, 2=lt2, 3=dk2, 4..9=accent1..6）vs Univer `ThemeColorType`（DARK1=0/LIGHT1=1）→ 必须交换，否则**黑字变白字 → 白底白字不可见**。且 `IColorStyle` 只有 `{rgb, th}` **无 tint 字段** → tint 必须后端算成 rgb（`tint<0: c*(1+tint)`；`tint>0: c+(255-c)*tint`）
4. `ws.sheet_state` → `hidden: 1`（含 `veryHidden`）
5. 隐藏行列用 `hd: 1`（`BooleanNumber.TRUE=1`），**不要**误用 `CommonHideTypes.ON=0` 的反语义；隐藏行里**有值**且含 `{表三甲.定额编号}` 这类未替换令牌，不藏会把脏令牌当正文显示

另：`IWorkbookData` 的 **required** 顶层字段除 `sheetOrder`/`sheets`/`styles` 外还有 `id`/`name`/`appVersion`/`locale`。

### 遗留（不阻塞 Task 4）

| # | 级别 | 内容 |
|---|---|---|
| M6 | Minor | `_parse_theme` 是"全有或全无"：任一槽位缺失即整份调色板判失败（所有 theme 颜色一起丢）。已写进 docstring，建议再补一句"宁可整体降级也不猜单槽" |
| M7 | Minor | **plan 文档内嵌了完整 498 行实现**（Step 1/3 两个代码块与源码逐行一致）→ 以后改代码要双写，必然漂移。建议收缩为「只保留非显然片段（theme 交换表、两个单位换算公式、`_has_visible_style` 取舍）+ 指向 `backend/app/services/xlsx_to_univer.py`」 |
| F5b | Minor | `_THEME_XML` 测试 fixture 的注释仍写"色值与真实模板一致"，但它是合成 fixture；F5 选了补真实模板回归断言（`test_real_template_default_font_color_is_black`），该注释可再微调以免误导 |
| F2b | Minor | `_mini_wb()` 的 `Font(bold=True)` 的 `size` 为 `None`（openpyxl 默认），故该格不产出 `fs`；测试按实际行为断言 `"fs" not in ...`。若想钉住具体字号，需把 fixture 改成 `Font(bold=True, size=11)` |
| 拆分 | 决策 | **Task 3 内不拆**（498 行）。两位审查者一致判"Task 4 之后再说"：接口未冻结、只有单一消费方、现在拆会作废刚验证过的 diff。**拆分线已定**：新建 `backend/app/services/xlsx_colors.py`，迁入 `_INDEXED_PALETTE` / `_EXCEL_THEME_ORDER` / `_THEME_POS_BY_NAME` / `_apply_tint` / `_ColorResolver`（调色板数据表随模块走，它才是体量主因）。**重估触发条件**（任一满足即拆）：出现第二个消费方 / 新增第三类颜色维度 / 文件逼近 ~600 行 |

### Task 4 需带上的验收项

- **`表四主材` 冻结窗格体感风险**：`rowCount=197` 而 `freeze.ySplit=103` → 前 103 行被钉死，可滚动区仅约 94 行。模板 `C104` 的冻结点把近一半表体锁住，观感可能不如 Excel —— **需产品决策是否照搬**。
- **空区观感**：`表一`/`表二` `rowCount=125`、`表五` `133`，但内容只到 29/30 行 → 下方约 95–100 行是**只有网格线、无边框**的空区（与 Excel used range 一致，属有意决定）。需真实截图确认可接受。
