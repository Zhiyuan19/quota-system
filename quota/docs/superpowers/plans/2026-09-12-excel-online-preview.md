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
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl import Workbook

from app.scripts.generate_budget import get_template_path
from app.services.xlsx_to_univer import workbook_to_univer_snapshot


def _mini_wb():
    wb = Workbook()
    ws = wb.active
    ws.title = "表三甲"
    ws["A1"] = "序号"
    ws["A1"].font = Font(bold=True)
    ws["B1"] = "项目名称"
    ws["A2"] = 1
    ws["B2"] = "TSY3-031"          # 字符串
    ws["C2"] = "=B2"               # 公式
    ws["D2"] = 11.0
    ws["D2"].number_format = "0.00"
    ws["A1"].fill = PatternFill(fill_type="solid", fgColor="FFFF00")
    ws["A1"].alignment = Alignment(horizontal="center")
    ws["A1"].border = Border(left=Side(style="thin"))
    ws.merge_cells("A1:B1")
    ws.column_dimensions["B"].width = 30
    ws.row_dimensions[2].height = 28
    return wb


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


def test_column_width_and_row_height():
    snap = workbook_to_univer_snapshot(_mini_wb())
    sid = snap["sheetOrder"][0]
    assert snap["sheets"][sid]["columnData"][1]["w"] == 30
    assert snap["sheets"][sid]["rowData"][1]["h"] == 28


def test_styles_are_deduplicated_and_referenced():
    snap = workbook_to_univer_snapshot(_mini_wb())
    sid = snap["sheetOrder"][0]
    assert snap["styles"], "应至少产生一个样式"
    a1 = snap["sheets"][sid]["cellData"][0][0]
    assert "s" in a1, "带样式的单元格应引用 styles key"
    style = snap["styles"][a1["s"]]
    assert style.get("bl") == 1, "加粗应映射为 bl=1"


def test_real_template_converts_without_error():
    wb = load_workbook(str(get_template_path()), data_only=False)
    snap = workbook_to_univer_snapshot(wb)
    wb.close()
    assert len(snap["sheetOrder"]) == 14
    names = [snap["sheets"][sid]["name"] for sid in snap["sheetOrder"]]
    assert names[0] == "下拉表单"
    assert "表三甲" in names
    assert "集成工作量细表" in names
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
读写两侧都由本模块与 openpyxl 承担。

索引基准转换：openpyxl 1 基 → Univer 0 基（cellData / mergeData / columnData / rowData）
"""
from __future__ import annotations

import re

from openpyxl.utils import column_index_from_string
from openpyxl.worksheet.worksheet import Worksheet

# 默认尺寸（与 Univer 默认一致，避免前端出现巨大空白）
DEFAULT_COL_WIDTH = 88
DEFAULT_ROW_HEIGHT = 24

# 每个 sheet 至少给这么多行列，防止空 sheet 渲染成 1x1
MIN_ROW_COUNT = 30
MIN_COL_COUNT = 12

_COORD_RE = re.compile(r"^([A-Z]+)(\d+)$")


def _split_coord(coord: str) -> tuple[int, int]:
    """'B3' → (row0, col0)，均为 0 基。"""
    m = _COORD_RE.match(coord)
    if not m:
        raise ValueError(f"非法坐标: {coord}")
    col_letters, row_digits = m.group(1), m.group(2)
    return int(row_digits) - 1, column_index_from_string(col_letters) - 1


def _style_key(cell) -> str | None:
    """把 openpyxl 单元格样式压成一个可复用的 key。无样式返回 None。"""
    parts: list[str] = []

    font = cell.font
    if font is not None:
        if font.bold:
            parts.append("bl")
        if font.italic:
            parts.append("it")
        if font.size is not None:
            parts.append(f"fs{font.size}")
        color = getattr(font.color, "rgb", None)
        if isinstance(color, str) and color and color not in ("00000000",):
            parts.append(f"cl{color}")

    fill = cell.fill
    if fill is not None and getattr(fill, "fill_type", None) == "solid":
        fg = getattr(fill.fgColor, "rgb", None)
        if isinstance(fg, str) and fg and fg != "00000000":
            parts.append(f"bg{fg}")

    border = cell.border
    if border is not None:
        for side_name in ("left", "right", "top", "bottom"):
            side = getattr(border, side_name, None)
            if side is not None and side.style:
                parts.append(f"bd{side_name}")

    alignment = cell.alignment
    if alignment is not None:
        if alignment.horizontal:
            parts.append(f"ht{alignment.horizontal}")
        if alignment.vertical:
            parts.append(f"vt{alignment.vertical}")
        if alignment.wrap_text:
            parts.append("tb")

    nf = cell.number_format
    if nf and nf != "General":
        parts.append(f"n{nf}")

    return "|".join(parts) if parts else None


def _style_payload(cell) -> dict:
    """把 openpyxl 样式转成 Univer IStyleData。"""
    out: dict = {}

    font = cell.font
    if font is not None:
        if font.bold:
            out["bl"] = 1
        if font.italic:
            out["it"] = 1
        if font.size is not None:
            out["fs"] = font.size
        color = getattr(font.color, "rgb", None)
        if isinstance(color, str) and color and color != "00000000":
            out["cl"] = {"rgb": f"#{color[-6:]}"}

    fill = cell.fill
    if fill is not None and getattr(fill, "fill_type", None) == "solid":
        fg = getattr(fill.fgColor, "rgb", None)
        if isinstance(fg, str) and fg and fg != "00000000":
            out["bg"] = {"rgb": f"#{fg[-6:]}"}

    border = cell.border
    if border is not None:
        bd: dict = {}
        for side_name, key in (("top", "t"), ("bottom", "b"), ("left", "l"), ("right", "r")):
            side = getattr(border, side_name, None)
            if side is not None and side.style:
                bd[key] = {"s": 1}
        if bd:
            out["bd"] = bd

    alignment = cell.alignment
    if alignment is not None:
        if alignment.horizontal:
            out["ht"] = {"center": 2, "right": 3, "left": 1}.get(alignment.horizontal, 1)
        if alignment.vertical:
            out["vt"] = {"center": 2, "top": 1, "bottom": 3}.get(alignment.vertical, 2)
        if alignment.wrap_text:
            out["tb"] = 1

    nf = cell.number_format
    if nf and nf != "General":
        out["n"] = {"pattern": nf}

    return out


def _worksheet_to_sheet(ws: Worksheet, sheet_id: str, styles: dict, style_ids: dict) -> dict:
    """单个 worksheet → Univer sheet 数据。"""
    cell_data: dict = {}
    max_row = 0
    max_col = 0

    for row in ws.iter_rows():
        for cell in row:
            if cell.value is None:
                continue
            r0, c0 = cell.row - 1, cell.column - 1
            max_row = max(max_row, r0)
            max_col = max(max_col, c0)

            payload: dict = {}
            value = cell.value
            if isinstance(value, str) and value.startswith("="):
                payload["f"] = value          # 交给 Univer 公式引擎
            else:
                payload["v"] = value

            key = _style_key(cell)
            if key:
                sid = style_ids.get(key)
                if sid is None:
                    sid = f"s{len(style_ids) + 1}"
                    style_ids[key] = sid
                    styles[sid] = _style_payload(cell)
                payload["s"] = sid

            cell_data.setdefault(r0, {})[c0] = payload

    merge_data = [
        {
            "startRow": rng.min_row - 1,
            "startColumn": rng.min_col - 1,
            "endRow": rng.max_row - 1,
            "endColumn": rng.max_col - 1,
        }
        for rng in ws.merged_cells.ranges
    ]

    # 保真：rowCount/columnCount 取「有值范围」与模板自身维度的较大者，否则预留行会被裁掉
    row_count = max(max_row + 1, ws.max_row or 0, MIN_ROW_COUNT)
    column_count = max(max_col + 1, ws.max_column or 0, MIN_COL_COUNT)

    # 单位换算：Univer 的 w/h 是像素，openpyxl 是字符数与磅，必须换算后写入
    column_data = {}
    for letter, dim in ws.column_dimensions.items():
        if not letter.isalpha():
            continue                       # 分组列键（如 "A:C"）无法转列号，跳过
        col_idx = column_index_from_string(letter) - 1
        if not 0 <= col_idx < column_count:
            continue                       # Excel 幽灵列：渲染不到，裁掉
        item = {}
        if dim.width is not None:
            item["w"] = _excel_col_width_to_px(dim.width)     # chars → px: chars*7+5
        if dim.hidden:
            item["hd"] = 1                 # BooleanNumber: 1 = 隐藏
        if item:
            column_data[col_idx] = item

    row_data = {}
    for row_idx, dim in ws.row_dimensions.items():
        r0 = row_idx - 1
        if not 0 <= r0 < row_count:
            continue
        item = {}
        if dim.height is not None:
            item["h"] = _excel_row_height_to_px(dim.height)   # points → px: points*4/3
        if dim.hidden:
            item["hd"] = 1
        if item:
            row_data[r0] = item

    return {
        "id": sheet_id,
        "name": ws.title,
        "rowCount": row_count,
        "columnCount": column_count,
        "defaultColumnWidth": DEFAULT_COL_WIDTH,
        "defaultRowHeight": DEFAULT_ROW_HEIGHT,
        "cellData": cell_data,
        "mergeData": merge_data,
        "columnData": column_data,
        "rowData": row_data,
        "hidden": 1 if ws.sheet_state == "hidden" else 0,
        "tabColor": "",
        "zoomRatio": 1,
        "freeze": {},
    }


def workbook_to_univer_snapshot(wb, workbook_id: str = "quota-budget", name: str = "预算表.xlsx") -> dict:
    """把 openpyxl Workbook 转成 Univer IWorkbookData。

    索引一律 0 基；公式写入 `f` 字段；样式去重后放进顶层 `styles`。
    """
    sheet_order: list[str] = []
    sheets: dict = {}
    styles: dict = {}
    style_ids: dict = {}

    for idx, ws in enumerate(wb.worksheets):
        sheet_id = f"sheet{idx + 1}"
        sheet_order.append(sheet_id)
        sheets[sheet_id] = _worksheet_to_sheet(ws, sheet_id, styles, style_ids)

    return {
        "id": workbook_id,
        "name": name,
        "sheetOrder": sheet_order,
        "sheets": sheets,
        "styles": styles,
    }
```

- [ ] **Step 4: 运行测试确认通过**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/test_xlsx_to_univer.py -q 2>&1 | tail -8
```
Expected: `7 passed`（本节给出的测试文件实为 **7** 个 `test_` 函数；原写 8 个是笔误）

- [ ] **Step 5: 全量测试**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python -m pytest tests/ -q 2>&1 | tail -3
```
Expected: `51 passed`（44 + 7）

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

- [ ] **Step 6: 浏览器验收 + 产出「丢失清单」（本 Task 的核心产出）**

访问 `http://localhost:5173/agent/13/workbook`，与用 Excel 打开 `/tmp/wb_after.xlsx` 逐项对照。

逐条记录结果到本节下方（这是 P1 的决策依据）：

| 检查项 | 结果 | 备注 |
|---|---|---|
| 14 个 sheet 全部出现且顺序与模板一致 | ☐ | |
| 合并单元格（表头/标题行）是否还原 | ☐ | |
| 列宽是否接近 Excel | ☐ | |
| 行高是否接近 Excel | ☐ | |
| 数字格式（千分位/两位小数）是否正确 | ☐ | |
| 加粗 / 字体颜色 | ☐ | |
| 背景填充色（表头灰底等） | ☐ | |
| 边框 | ☐ | |
| **公式是否算出值**（表三甲 H/I 列、表四设备 G/H/I 列） | ☐ | |
| **跨表公式**（参数表 → 表二 → 表五） | ☐ | 风险最高 |
| `HLOOKUP(集成定额, ...)` 是否显示 0 而非 #N/A | ☐ | 模板本就断链 |
| 中文是否正常（无方块） | ☐ | |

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
Expected: `51 passed`

- [ ] **Step 3: 前端构建 + 确认首屏未打包 Univer**

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && npx vite build 2>&1 | tail -15
```
Expected: `✓ built in ...`，且产物中出现独立的 `BudgetWorkbook-*.js` chunk；`index-*.js` 中不含 Univer。可用下面命令复验：

```bash
cd /home/clawhelper/telechat-latest/quota/frontend && grep -l "Univer" dist/assets/index-*.js 2>/dev/null && echo "❌ Univer 进了首屏" || echo "✅ Univer 未进首屏"
```
Expected: `✅ Univer 未进首屏`

- [ ] **Step 4: 预览与下载一致性（架构底线复验）**

```bash
cd /home/clawhelper/telechat-latest/quota/backend && ./.venv/bin/python - <<'PY'
import json, sys, urllib.request
sys.path.insert(0, '.')
from app.services.auth import create_access_token
tok = create_access_token({'sub': '4'})
H = {'Authorization': 'Bearer ' + tok}

req = urllib.request.Request('http://127.0.0.1:8000/api/agent/sessions/12/preview', headers=H)
snap = json.loads(urllib.request.urlopen(req, timeout=120).read())['snapshot']

req = urllib.request.Request('http://127.0.0.1:8000/api/agent/sessions/12/download', headers=H)
open('/tmp/wb_final.xlsx', 'wb').write(urllib.request.urlopen(req, timeout=90).read())

# 从 snapshot 里取表三甲的单元格，与下载文件逐格比对
from openpyxl import load_workbook
wb = load_workbook('/tmp/wb_final.xlsx')
ws = wb['表三甲']
sid = [s for s in snap['sheetOrder'] if snap['sheets'][s]['name'] == '表三甲'][0]
cd = snap['sheets'][sid]['cellData']
mismatch = 0
for r in range(1, ws.max_row + 1):
    for c in range(1, ws.max_column + 1):
        v = ws.cell(row=r, column=c).value
        if v is None:
            continue
        cell = cd.get(str(r - 1), {}).get(str(c - 1)) or cd.get(r - 1, {}).get(c - 1)
        if cell is None:
            continue
        if not (isinstance(v, str) and v.startswith('=')):
            if cell.get('v') != v:
                mismatch += 1
                if mismatch <= 5:
                    print(f'  MISMATCH {ws.cell(row=r, column=c).coordinate}: xlsx={v!r} snapshot={cell.get("v")!r}')
print('表三甲 值不一致数:', mismatch)
PY
```
Expected: `表三甲 值不一致数: 0`

> ⚠️ 若不为 0，说明 snapshot 与 xlsx 脱节，必须修复后才能收工。

- [ ] **Step 5: 人工验收清单**

| 项 | 结果 |
|---|---|
| `/agent/13/budget` 顶栏有两个按钮 | ☐ |
| 「在线预览」→ `/agent/13/workbook` 渲染出 14 sheet | ☐ |
| Univer 底部标签栏可切换 sheet，无"新建工作表" | ☐ |
| 「返回预算表编辑器」→ 结构化表格正常 | ☐ |
| 「下载预算表」仍可用 | ☐ |
| `/agent`（聊天页）首屏未加载 Univer | ☐ |
| 控制台无红色报错 | ☐ |

- [ ] **Step 6: 把 Task 4 Step 6 的「丢失清单」整理成结论**

写入本 plan 末尾的「P0 结论」小节，作为 P1 是否追加样式映射的依据。

- [ ] **Step 7: 最终提交**

```bash
cd /home/clawhelper/telechat-latest && git add -A quota/docs/superpowers && git commit -m "docs(plan): 记录 P0 验收结果与样式/公式丢失清单"
```

---

## Summary

| Task | 改动 | 新增文件 |
|------|------|----------|
| 0 | 分支 + pytest testpaths | - |
| 1 | 抽 `build_budget_workbook()` 单一建表真源 | `services/budget_workbook.py`、`tests/xlsx_diff.py`、`tests/test_budget_workbook.py` |
| 2 | Univer OSS spike（最高风险前置） | `lib/univer/setup.js`、`components/BudgetWorkbook.jsx`、`pages/BudgetWorkbookPage.jsx` |
| 3 | `workbook_to_univer_snapshot()` 转换器 | `services/xlsx_to_univer.py`、`tests/test_xlsx_to_univer.py` |
| 4 | `GET /preview` + 前端接真实数据 + 丢失清单 | `lib/api/preview.js` |
| 5 | 顶栏「在线预览」按钮 | - |
| 6 | 端到端验收 | - |

**共计 7 个任务，7 个新文件 / 6 个修改文件。**

---

## P0 结论

（Task 6 Step 6 填写）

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
