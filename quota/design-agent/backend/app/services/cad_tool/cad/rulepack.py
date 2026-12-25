"""规则资产包（rulepack）：把运行所需的规则 / 字典 / 模板资产打成一个自包含目录。

定位（C 方案：规则资产 + 语义适配）：
  - 规则包**只含数据**（YAML 库 + golden 真值 + 4 个模板文件 + 清单），不含任何可执行逻辑；
  - 宿主拿到 `rulepack/` 后，设环境变量 `CAD_RULEPACK_DIR=<rulepack 目录>`，`cad.config`
    在导入时把 YAML 库 / golden / 模板解析到包内，代码与规则分离、随包迁移；
  - 清单 `rulepack.yaml` 记录每个文件的 sha256 与版本绑定，`verify` 可校验完整性，
    并在仓库内运行时校验「包与仓库源文件是否一致（防漂移）」。

用法：
    python -m cad.rulepack build            # 从仓库源文件重建 rulepack/
    python -m cad.rulepack build --out DIR  # 生成到指定目录
    python -m cad.rulepack verify           # 校验 rulepack/ 完整性 + 与仓库一致
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

BASE_DIR = Path(__file__).resolve().parent.parent

# 包内直接放在根的文件（与仓库根同名，config 解析规则：包内同名文件优先）
LIB_FILES = [
    "template_mapping.yaml",
    "device_form_library.yaml",
    "device_spec_library.yaml",
    "optical_module_library.yaml",
    "cable_media_library.yaml",
    "high_availability_library.yaml",
    "network_topology_rules.yaml",
    "golden_standard_spec.yaml",
]
GOLDEN_DIR = "golden"
GOLDEN_RULES_DIR = "golden/rules"
TEMPLATE_SUBDIR = "templates"
TEMPLATE_FILES = [
    "完整设计表.xlsx",
    "组网.txt",
    "光模块技术参数.xlsx",
    "网络设备默认模板表格.xlsx",
]
PACK_NAME = "通信工程设计辅助工具 · 规则资产包"
PACK_VERSION = "1.0"
DEFAULT_PACK = BASE_DIR / "rulepack"
DEFAULT_TEMPLATE_SRC = Path(os.environ.get("CAD_TEMPLATE_DIR") or r"D:\AI\engineering\AI设计-模板")


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _golden_versions(manifest: dict[str, Any]) -> dict[str, str]:
    return dict(manifest.get("versions") or {})


def build(dest: str | Path = DEFAULT_PACK, template_dir: str | Path | None = None) -> dict[str, Any]:
    """从仓库与模板目录组装规则包，返回清单（同时写入 `<dest>/rulepack.yaml`）。"""
    dest = Path(dest).resolve()
    tpl_src = Path(template_dir).resolve() if template_dir else DEFAULT_TEMPLATE_SRC
    dest.mkdir(parents=True, exist_ok=True)
    files_meta: dict[str, dict[str, Any]] = {}

    def _copy(src: Path, rel: str) -> None:
        if not src.exists():
            raise FileNotFoundError(f"规则包源文件缺失：{src}")
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(src.read_bytes())
        files_meta[rel] = {"sha256": sha256_of(out), "bytes": out.stat().st_size, "role": _role(rel)}

    for name in LIB_FILES:
        _copy(BASE_DIR / name, name)

    golden_src = BASE_DIR / GOLDEN_DIR
    manifest_src = golden_src / "manifest.yaml"
    _copy(manifest_src, f"{GOLDEN_DIR}/manifest.yaml")
    rules_files = sorted(
        p for p in (golden_src / "rules").glob("*.yaml") if "待写" not in p.name
    )
    dest_rules = dest / GOLDEN_RULES_DIR
    if dest_rules.exists():
        # 清理上次构建残留的规则文件（例如已移除的草稿），保证包内容 = 源内容
        for stale in dest_rules.glob("*.yaml"):
            stale.unlink()
    for rule_file in rules_files:
        rel = f"{GOLDEN_RULES_DIR}/{rule_file.name}"
        _copy(rule_file, rel)

    for name in TEMPLATE_FILES:
        _copy(tpl_src / name, f"{TEMPLATE_SUBDIR}/{name}")

    manifest = yaml.safe_load(manifest_src.read_text(encoding="utf-8")) or {}
    pack_manifest = {
        "name": PACK_NAME,
        "rulepack_version": PACK_VERSION,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "engineering_release",
        "note": (
            "规则包只含数据（YAML 库 / golden 真值 / 模板文件），不含可执行代码；"
            "宿主设置 CAD_RULEPACK_DIR=<本目录> 即可让 cad.config 解析到包内资产。"
        ),
        "loader": {
            "env": "CAD_RULEPACK_DIR",
            "required_file": "rulepack.yaml",
            "template_env_override": "CAD_TEMPLATE_DIR",
            "contract": "cad.config / cad.pipeline.run / cad.generation.semantic",
        },
        "version_binding": _golden_versions(manifest),
        "signoff": {
            "engineering_release": True,
            "business_signoff_pending": bool(manifest.get("business_signoff_pending", True)),
            "note": "工程侧放行 ≠ 业务方已签；manifest 内 signer / sign_date 待业务方补录",
        },
        "files": dict(sorted(files_meta.items())),
        "counts": {
            "libraries": len(LIB_FILES),
            "golden_files": 1 + len(rules_files),
            "templates": len(TEMPLATE_FILES),
            "total": len(files_meta),
        },
    }
    (dest / "rulepack.yaml").write_text(
        yaml.safe_dump(pack_manifest, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    return pack_manifest


def _role(rel: str) -> str:
    if rel.startswith(f"{GOLDEN_RULES_DIR}/"):
        return "golden_rule_baseline"
    if rel.startswith(f"{GOLDEN_DIR}/"):
        return "golden_manifest"
    if rel.startswith(f"{TEMPLATE_SUBDIR}/"):
        return "template_asset"
    return "rule_library"


def verify(pack_dir: str | Path = DEFAULT_PACK, *, check_source: bool = True) -> dict[str, Any]:
    """校验规则包：清单存在、逐文件哈希一致；可选校验与仓库源文件一致（在仓库内运行时）。"""
    pack_dir = Path(pack_dir).resolve()
    manifest_path = pack_dir / "rulepack.yaml"
    if not manifest_path.exists():
        return {"ok": False, "error": f"缺少清单：{manifest_path}", "rows": []}
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
    rows: list[dict[str, Any]] = []
    for rel, meta in (manifest.get("files") or {}).items():
        path = pack_dir / rel
        actual = sha256_of(path) if path.exists() else ""
        ok = bool(actual) and actual == meta.get("sha256")
        row: dict[str, Any] = {"file": rel, "ok": ok, "sha256": actual, "recorded": meta.get("sha256")}
        if check_source:
            src = _source_path(rel)
            row["in_sync"] = bool(src and src.exists() and sha256_of(src) == actual) if src else None
        rows.append(row)
    files_ok = all(r["ok"] for r in rows) and bool(rows)
    sync_ok = all(r.get("in_sync", True) for r in rows) if check_source else True
    return {
        "ok": files_ok and sync_ok,
        "pack_dir": str(pack_dir),
        "version": manifest.get("rulepack_version", ""),
        "files_ok": files_ok,
        "in_sync_with_repo": sync_ok,
        "rows": rows,
    }


def _source_path(rel: str) -> Path | None:
    """在仓库内时，把包内相对路径映射回仓库源文件（用于漂移校验）。"""
    if rel.startswith(f"{TEMPLATE_SUBDIR}/"):
        return DEFAULT_TEMPLATE_SRC / Path(rel).name
    return BASE_DIR / rel


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m cad.rulepack", description="规则资产包构建 / 校验")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_build = sub.add_parser("build", help="从仓库与模板目录生成规则包")
    p_build.add_argument("--out", default=str(DEFAULT_PACK))
    p_build.add_argument("--templates", default="", help="模板源目录（缺省取 CAD_TEMPLATE_DIR 或内置路径）")
    p_verify = sub.add_parser("verify", help="校验规则包哈希与一致性")
    p_verify.add_argument("--dir", default=str(DEFAULT_PACK))
    p_verify.add_argument("--no-source", action="store_true", help="只校验包内哈希，不与仓库源比对")
    args = parser.parse_args(argv)

    if args.cmd == "build":
        manifest = build(args.out, template_dir=args.templates or None)
        print(f"[rulepack] 已生成：{Path(args.out).resolve()}")
        print(f"    文件数 {manifest['counts']['total']}（库 {manifest['counts']['libraries']} / "
              f"golden {manifest['counts']['golden_files']} / 模板 {manifest['counts']['templates']}）")
        print(f"    版本绑定 {manifest['version_binding']}")
        return 0
    report = verify(args.dir, check_source=not args.no_source)
    print(f"[rulepack] 校验：{'通过' if report['ok'] else '失败'}  {report.get('pack_dir', '')}")
    for row in report.get("rows", []):
        if not row["ok"]:
            print(f"    [哈希不符] {row['file']}")
        elif row.get("in_sync") is False:
            print(f"    [与仓库源不一致] {row['file']}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
