"""迁移包构建器：把「可运行工具 + 规则资产包」打成一个自包含、可拷贝分发的目录与 zip。

定位（承接 C 方案）：
  - 只收运行期必需资产：`cad/` 代码 + `run_demo.py` + `rulepack/`（规则/字典/golden/模板）
    + `web/`（可选页面）+ `requirements.txt` + `README.md` + 生成的 `selfcheck.py` / `迁移说明.md` / `PACKAGE_MANIFEST.yaml`；
  - **不收**：`hardware_manuals/`（3.7G 手册原页）、`work_extract/`、`output/`、`.backup_*`、
    `tests/`（依赖仓库原布局与 D 盘模板路径，不进包）、项目过程文档、`__pycache__`；
  - 宿主解压后设 `CAD_RULEPACK_DIR=<包>/rulepack` 即可运行，不依赖仓库散落 YAML 与外部模板目录；
  - 包里不含任何 LLM/网络调用；模型语义通道只在宿主主动喂 ConnectionRule JSON 并经人工确认后生效。

用法：
    python -m cad.migrate_pack                 # 生成 dist/通信工程设计辅助工具_迁移包_v1.0/ 与同名 .zip
    python -m cad.migrate_pack --out DIR       # 指定输出根目录
    python -m cad.migrate_pack --no-zip
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

BASE_DIR = Path(__file__).resolve().parent.parent
PACKAGE_NAME = "通信工程设计辅助工具_迁移包"
PACKAGE_VERSION = "1.0"
DIST_DIR = BASE_DIR / "dist"

# 白名单：仓库相对路径（目录递归收全部文件，文件原样拷贝）
COPY_TREES = ["cad", "web", "rulepack"]
COPY_FILES = ["run_demo.py", "requirements.txt", "README.md"]
EXCLUDE_PARTS = {"__pycache__", ".pytest_cache"}
EXCLUDE_SUFFIXES = {".pyc", ".pyo"}

SELFCHECK = '''"""迁移包自检：不依赖仓库散落文件与外部模板，仅用包内 rulepack 跑通全流程并核对基线数字。

用法： python selfcheck.py
"""
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.environ.setdefault("CAD_RULEPACK_DIR", str(HERE / "rulepack"))
sys.path.insert(0, str(HERE))

import cad.config as cfg  # noqa: E402
from cad.pipeline import run  # noqa: E402

EXPECT = {
    "devices": 29,
    "network_devices": 13,
    "links": 164,
    "cables": 128,
    "materials": 6,
    "blocking": 2,
    "warnings": 8,
}


def main() -> int:
    paths_ok = all(
        str(p).startswith(str(HERE))
        for p in (cfg.TEMPLATE_XLSX, cfg.TOPOLOGY_TXT, cfg.SPEC_LIB_YAML, cfg.MAPPING_YAML, cfg.GOLDEN_MANIFEST_YAML)
    )
    res = run()
    ports = sum(len(v) for v in res.port_tables.values())
    got = {k: res.stats.get(k) for k in EXPECT}
    ok = paths_ok and got == EXPECT and ports == 655 and res.topology_source == "offline_text"
    print(json.dumps({
        "ok": ok,
        "rulepack_active": str(cfg.RULEPACK_DIR),
        "template": str(cfg.TEMPLATE_XLSX),
        "assets_inside_package": paths_ok,
        "stats": res.stats,
        "physical_ports": ports,
        "topology_source": res.topology_source,
    }, ensure_ascii=False, indent=2))
    print("自检通过：29 台 / 13 网络设备 / 164 链路 / 128 布线 / 6 材料 / 655 端口" if ok else "自检失败")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
'''

MIGRATION_DOC = """# 迁移说明（<<pkg>> v<<ver>>）

> 打包时间：<<created_at>> · 对应规则版本：<<versions>>
> 本包是「<<name>>」的可迁移运行形态（C 方案：规则资产包 + 语义适配），自包含、离线、确定性。

## 一、包里有什么

| 路径 | 作用 | 备注 |
| --- | --- | --- |
| `run_demo.py` | 命令行入口：3 类输入 → 11 Sheet 完整设计表 | `python run_demo.py` |
| `cad/` | 确定性函数库（解析 / 规则 / 导出 / API / 语义适配） | 27+ 个 py，约 330 KB |
| `rulepack/` | **规则资产包**（20 个文件：8 YAML 库 + golden 8 件 + 4 模板 + 清单 + README） | 唯一规则/模板来源 |
| `selfcheck.py` | 自检：不设环境变量也能跑（自动指向包内 rulepack）并核对基线数字 | 先跑这个 |
| `web/` | 四模块前端页面（输入解析 / 数据模板 / 规则引擎 / 系统设置），可选 | 需 FastAPI 才用 |
| `requirements.txt` | 运行依赖（CLI 只需 openpyxl + PyYAML） | — |
| `README.md` | 完整业务说明与口径（仓库版） | 参考 |
| `PACKAGE_MANIFEST.yaml` | 本包逐文件 sha256、版本绑定、排除清单 | 校验锚点 |

**没进包的**（按需从原仓库另取）：`hardware_manuals/`（3.7 GB 手册原页）、`work_extract/`、`output/`、`.backup_*`、`tests/`（依赖仓库原布局与 D 盘模板路径）、过程文档 / 方案 MD。

## 二、环境要求

- Python 3.10+；`pip install -r requirements.txt`（离线环境装 `openpyxl PyYAML` 即可跑 CLI；FastAPI / uvicorn / pydantic 仅 Web 页面需要）
- 无需 LLM、无需网络、无需任何 API Key

## 三、30 秒验收

```bash
cd <<pkg>>
python selfcheck.py                       # 期望：自检通过：29 台 / 164 链路 / 128 布线 / 6 材料 / 655 端口
```

`selfcheck.py` 会自动把 `CAD_RULEPACK_DIR` 指向包内 `rulepack/`；手动运行 CLI 时需自己设：

```bash
# Windows: set CAD_RULEPACK_DIR=%CD%\\rulepack
export CAD_RULEPACK_DIR=$PWD/rulepack

python run_demo.py                        # 用包内模板（完整设计表 + 组网.txt）出 29 台版
python run_demo.py <设备清单.xlsx> <机架正视.xlsx> <组网.txt>   # 换项目输入
```

- 产物落在包内 `output/`：`设计输出_*.xlsx`、`校验清单*.json`；
- 29 台版预期：164 链路 / 128 布线 / 6 材料 / 655 端口，阻断 2（出口 25GE 实配不足，属输入冲突）；
- `python -m cad.rulepack verify --no-source` 校验规则包完整性（宿主无仓库源文件时加 `--no-source`）。

Web / 接口（可选）：

```bash
python -m uvicorn cad.api:app --port 8020     # http://127.0.0.1:8020/ 四模块页面 + 30 接口
```

## 四、语义适配通道（宿主 LLM / agent）

模型只做语义理解：把自由写法 / 拓扑图翻成 `ConnectionRule` JSON → 三道闸门（schema → 结构 → 人工确认）→ 与离线同构进入流水线：

```bash
python run_demo.py <设备清单.xlsx> rules.json                   # 草稿只审阅，退出码 3，不出表
python run_demo.py <设备清单.xlsx> rules.json --confirm-topology  # 人工确认后生效出表
```

```http
POST /api/topology/review   {"rules": [...], "confirmed": false|true}
POST /api/generate          {"use_semantic_rules": true}
```

契约与闸门细节见 `rulepack/README.md` §三；未确认的 JSON 送 `pipeline.run` 会抛 `TopologyGateError`，不会静默降级。

## 五、迁移到其他 agent 的最小步骤

1. 解压本包（或直接拷贝目录）到宿主工作目录；
2. `pip install openpyxl PyYAML`（要页面再装 `fastapi uvicorn pydantic`）；
3. `python selfcheck.py` 确认自检通过；
4. 设 `CAD_RULEPACK_DIR`（或始终先跑 `selfcheck.py` 让程序自己设）；
5. 宿主喂 3 类输入 → 取 `output/*.xlsx` 与 `校验清单*.json`；需要 LLM 语义层时喂 §四 JSON 并走确认闸门。

## 六、改规则 / 升级

- 改 YAML 库：改 `rulepack/` 内文件后，在本包内跑 `python -m cad.rulepack build` 重建清单与哈希（或在原仓库改源文件后重新打迁移包，`python -m cad.migrate_pack`）；
- **边界**：`output/` 与 `project_input.json` 固定在工具根目录（多任务并发需任务级隔离，后续加 `--out`）；七份基线 / HA 库 / 组网规范库均为工程侧放行（`business_signoff_pending=true`），不等于业务方已签。
"""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _walk_copy(src: Path, dest: Path, rel_prefix: str, files: list[tuple[str, Path]]) -> None:
    for p in sorted(src.rglob("*")):
        if not p.is_file():
            continue
        if any(part in EXCLUDE_PARTS for part in p.parts):
            continue
        if p.suffix in EXCLUDE_SUFFIXES:
            continue
        rel = f"{rel_prefix}/{p.relative_to(src).as_posix()}"
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(p.read_bytes())
        files.append((rel, p))


def build(out_root: str | Path | None = None, *, make_zip: bool = True) -> dict[str, Any]:
    root = Path(out_root).resolve() if out_root else DIST_DIR
    pkg_dir = root / f"{PACKAGE_NAME}_v{PACKAGE_VERSION}"
    if pkg_dir.exists():
        shutil.rmtree(pkg_dir)  # 生成物，整包重建
    pkg_dir.mkdir(parents=True)

    copied: list[tuple[str, Path]] = []
    for name in COPY_FILES:
        src = BASE_DIR / name
        if not src.exists():
            raise FileNotFoundError(f"迁移包必需文件缺失：{src}")
        (pkg_dir / name).write_bytes(src.read_bytes())
        copied.append((name, src))
    for tree in COPY_TREES:
        src = BASE_DIR / tree
        if not src.is_dir():
            raise FileNotFoundError(f"迁移包必需目录缺失：{src}")
        _walk_copy(src, pkg_dir, tree, copied)

    rp_manifest = yaml.safe_load((BASE_DIR / "rulepack" / "rulepack.yaml").read_text(encoding="utf-8")) or {}
    versions = rp_manifest.get("version_binding", {})
    created = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 生成文件：自检 / 迁移说明
    (pkg_dir / "selfcheck.py").write_text(SELFCHECK, encoding="utf-8")
    (pkg_dir / "迁移说明.md").write_text(
        MIGRATION_DOC.replace("<<pkg>>", f"{PACKAGE_NAME}_v{PACKAGE_VERSION}")
        .replace("<<ver>>", PACKAGE_VERSION)
        .replace("<<created_at>>", created)
        .replace("<<versions>>", ", ".join(f"{k}={v}" for k, v in versions.items()))
        .replace("<<name>>", PACKAGE_NAME),
        encoding="utf-8",
    )

    file_rows = {rel: {"sha256": _sha256(pkg_dir / rel), "bytes": (pkg_dir / rel).stat().st_size}
                 for rel, _ in copied}
    for extra in ("selfcheck.py", "迁移说明.md"):
        p = pkg_dir / extra
        file_rows[extra] = {"sha256": _sha256(p), "bytes": p.stat().st_size}

    manifest = {
        "name": PACKAGE_NAME,
        "package_version": PACKAGE_VERSION,
        "created_at": created,
        "entrypoints": {
            "selfcheck": "python selfcheck.py",
            "cli": "python run_demo.py [设备清单.xlsx [机架正视.xlsx] [组网.txt|rules.json]] [--confirm-topology]",
            "web": "python -m uvicorn cad.api:app --port 8020",
            "rulepack_rebuild": "python -m cad.rulepack build",
            "rulepack_verify": "python -m cad.rulepack verify --no-source",
        },
        "requires": {"python": ">=3.10", "packages": ["openpyxl", "PyYAML"], "web_extra": ["fastapi", "uvicorn", "pydantic"]},
        "loader": {"env": "CAD_RULEPACK_DIR", "default_in_package": "rulepack"},
        "rule_versions": versions,
        "signoff": rp_manifest.get("signoff", {}),
        "excluded": ["hardware_manuals/", "work_extract/", "output/", ".backup_*", "tests/", "过程文档(*.md 除 README)", "__pycache__"],
        "expected_selfcheck": {"devices": 29, "links": 164, "cables": 128, "materials": 6, "physical_ports": 655},
        "file_count": len(file_rows),
        "files": dict(sorted(file_rows.items())),
    }
    (pkg_dir / "PACKAGE_MANIFEST.yaml").write_text(
        yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    manifest["dir"] = str(pkg_dir)
    manifest["zip"] = ""

    if make_zip:
        zip_path = root / f"{PACKAGE_NAME}_v{PACKAGE_VERSION}.zip"
        if zip_path.exists():
            zip_path.unlink()
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in sorted(pkg_dir.rglob("*")):
                if p.is_file():
                    zf.write(p, arcname=f"{pkg_dir.name}/{p.relative_to(pkg_dir).as_posix()}")
        manifest["zip"] = str(zip_path)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m cad.migrate_pack", description="构建可迁移工具包")
    parser.add_argument("--out", default="", help="输出根目录（缺省 dist/）")
    parser.add_argument("--no-zip", action="store_true", help="只生成目录，不压缩 zip")
    args = parser.parse_args(argv)
    info = build(args.out or None, make_zip=not args.no_zip)
    print(f"[migrate] 目录：{info['dir']}")
    if info["zip"]:
        print(f"[migrate] 压缩包：{info['zip']}")
    print(f"[migrate] 文件数 {info['file_count']}，规则版本 {info['rule_versions']}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
