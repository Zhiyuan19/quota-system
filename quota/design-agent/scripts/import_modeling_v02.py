# -*- coding: utf-8 -*-
"""将 H3C 型号命名/模板归并 v0.2 与锐捷交换机硬件建模 v0.2 增量并入规则包。

产物：
  1) rulepack/device_spec_library.yaml 追加 H3C 85(去重后84) + 锐捷30 个型号（默认填充/端口画像可直接用）
  2) rulepack/device_board_library.yaml 锐捷 59 块单板（LPU/MPU/SFU）
  3) rulepack/modeling/ 归档原始交付 JSON/YAML（模板映射、命名解析、中间模型、候选库、校验报告）
  4) rulepack/modeling_summary.yaml 汇总统计（规则库页展示）
  5) rulepack/rulepack.yaml 同步哈希/文件清单/计数
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
RP = ROOT / "backend" / "app" / "services" / "cad_tool" / "rulepack"
H3C_DIR = Path(r"C:/Users/linzy/tmp/h3c_v02/H3C型号命名与模板归并交付_v0.2")
RJ_DIR = Path(r"C:/Users/linzy/tmp/ruijie_v02/锐捷交换机硬件建模交付_v0.2_2026-12-25")
BACKUP = ROOT / "reports" / "test_out" / "device_spec_library_before_modeling_v02.yaml"

IMPORT_MARK = "# === 建模交付增量 v0.2（H3C 型号命名与模板归并 2026-12-25 + 锐捷硬件建模 v0.2 2026-12-25） ==="


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _norm(s: str) -> str:
    return re.sub(r"[\s\-_()（）/]+", "", str(s or "")).lower()


def _h3c_functional(items: list[dict]) -> list[dict]:
    out = []
    for f in items or []:
        role = str(f.get("role") or "").upper()
        if role not in ("CONSOLE", "MGMT", "COMBO"):
            continue
        conn = str(f.get("connector") or "RJ45")
        up = conn.upper()
        if "SFP" in up:
            pkg = up if up in ("SFP", "SFP+", "SFP28") else "SFP"
            port_type = "光口"
        else:
            pkg = "RJ45"
            port_type = "电口"
        name = str(f.get("name") or ("Console" if role == "CONSOLE" else "管理口"))
        if role == "MGMT" and pkg != "RJ45":
            name = f"管理口({pkg})"
        out.append({
            "role": role, "name": name, "count": int(f.get("count") or 1),
            "port_type": port_type, "package": pkg, "no_port_number": True,
        })
    return out


def _h3c_model(host: dict, tpl: dict) -> dict:
    groups = []
    for i, g in enumerate(tpl.get("port_groups") or [], 1):
        speed = str(g.get("speed") or "")
        pkg = str(g.get("package") or "")
        count = int(g.get("count") or 0)
        modes = [str(s) for s in (g.get("speed_modes") or [])]
        grp = {
            "seq": int(g.get("seq") or i),
            "name": str(g.get("name") or f"{count}*{speed} {pkg}"),
            "count": count,
            "speed": speed,
            "port_type": str(g.get("port_type") or "光口"),
            "package": pkg,
            "start_no": int(g.get("start_no") or (sum(x["count"] for x in groups) + 1)),
            "repeat": 1,
            "direction": "business",
            "module_speeds": modes,
            "speed_modes": modes,
        }
        sm = g.get("supported_modules")
        if isinstance(sm, list) and sm:
            grp["supported_modules"] = [
                {"speed": str(x.get("speed") or ""), "package": str(x.get("package") or "")}
                for x in sm if isinstance(x, dict)
            ]
        groups.append(grp)
    power = host.get("power") if isinstance(host.get("power"), dict) else {}
    fan = host.get("fan") if isinstance(host.get("fan"), dict) else {}
    out = {
        "vendor": "新华三",
        "model": str(host.get("model") or ""),
        "form": "cassette_fixed",  # H3C 模板全部使用 0/0/{n} 固定编号，按盒式固定展开
        "series": str(host.get("series") or ""),
        "category": str(host.get("category") or "交换机"),
        "functional_ports": _h3c_functional(tpl.get("functional_ports") or []),
        "groups": groups,
        "u_height": host.get("u_height"),
        "part_numbers": [str(x.get("code") or x.get("desc") or "") for x in (host.get("part_numbers") or []) if isinstance(x, dict)],
        "status": "pending_business_signoff",
        "source": "H3C_switch_model_v0.2_template_merged",
        "h3c_template_id": tpl.get("template_id", ""),
        "h3c_source_form": host.get("form", ""),
        "template_status": host.get("template_status", ""),
    }
    if power:
        out["power"] = {"slot_count": power.get("slot_count"), "power_modules_default": power.get("power_modules_default"),
                        "redundancy": power.get("redundancy", ""), "module_type": power.get("module_type", "")}
    if fan:
        out["fan"] = {"type": fan.get("type", ""), "slot_count": fan.get("count") or fan.get("slot_count"),
                      "fan_modules_default": fan.get("fan_modules_default")}
    return out


def main():
    # 备份一次
    spec_path = RP / "device_spec_library.yaml"
    if not BACKUP.exists():
        BACKUP.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(spec_path, BACKUP)

    # 读现有库与增量源
    spec_text = spec_path.read_text(encoding="utf-8")
    existing = yaml.safe_load(spec_text) or {}
    existing_keys = {(str(m.get("vendor") or ""), _norm(m.get("model") or "")) for m in (existing.get("models") or [])}
    existing_model_norm = {_norm(m.get("model") or "") for m in (existing.get("models") or [])}

    h3c_models = json.loads((H3C_DIR / "H3C_交换机模型_v0.2_含模板映射.json").read_text(encoding="utf-8"))
    h3c_tpls = json.loads((H3C_DIR / "H3C_交换机端口模板_v0.2.json").read_text(encoding="utf-8"))
    tpl_by_id = {t["template_id"]: t for t in (h3c_tpls.get("templates") or [])}
    h3c_hosts = [x for x in h3c_models if x.get("kind") == "host"]
    h3c_new = []
    h3c_dup = []
    for host in h3c_hosts:
        if host.get("template_status") != "shared_confirmed_shape":
            continue
        tpl = tpl_by_id.get(host.get("template_id"))
        if not tpl:
            continue
        model = str(host.get("model") or "")
        if _norm(model) in existing_model_norm:
            h3c_dup.append(model)
            continue
        h3c_new.append(_h3c_model(host, tpl))
        existing_model_norm.add(_norm(model))

    rj_cand = yaml.safe_load((RJ_DIR / "Ruijie_设备型号库增量候选_v0.2_未评审.yaml").read_text(encoding="utf-8")) or {}
    rj_new = []
    rj_dup = []
    for m in rj_cand.get("models") or []:
        model = str(m.get("model") or "")
        if _norm(model) in existing_model_norm:
            rj_dup.append(model)
            continue
        mm = dict(m)
        mm.setdefault("status", "pending_business_signoff")
        mm["vendor"] = mm.get("vendor") or "锐捷"
        mm.setdefault("source", "Ruijie_hardware_modeling_v0.2")
        rj_new.append(mm)
        existing_model_norm.add(_norm(model))

    # 追加到 device_spec_library.yaml（保留原文件注释/格式：插在 module_column 之前）
    if IMPORT_MARK not in spec_text:
        block_models = h3c_new + rj_new
        dumped = yaml.safe_dump(block_models, allow_unicode=True, sort_keys=False, default_flow_style=False)
        block = (
            "\n" + IMPORT_MARK + "\n"
            f"# 来源：H3C 型号命名与模板归并交付 v0.2（新增 {len(h3c_new)}，去重跳过 {h3c_dup}）；"
            f"锐捷交换机硬件建模交付 v0.2（新增 {len(rj_new)}，去重跳过 {rj_dup}）\n"
            "# 说明：H3C 85 个可归并型号按共享端口模板展开为独立型号；锐捷为 30 个固定盒式候选（未评审）。\n"
            "#       锐捷 22 个机箱/插卡主机需按实配板卡展开，暂不入静态型号库，见 device_board_library.yaml 与 modeling/。\n"
            + dumped.rstrip() + "\n"
        )
        idx = spec_text.index("\nmodule_column:")
        spec_text = spec_text[:idx] + "\n" + block + spec_text[idx:]
        spec_path.write_text(spec_text, encoding="utf-8")

    # 板卡规格库（锐捷 59 块单板）
    mb = yaml.safe_load((RJ_DIR / "Ruijie_board_library_manual_boards_v0.2.yaml").read_text(encoding="utf-8")) or {}
    board_doc = {
        "version": "0.2-board-lib-2026-12-25",
        "status": "pending_business_signoff",
        "updated_at": "2026-12-25",
        "source": "Ruijie交换机硬件建模交付_v0.2（34 本官方硬件安装手册）",
        "note": "锐捷单板 59 块（LPU 34 / MPU 7 / SFU 18）；其中 33 块 LPU 含 port_groups，M6220-08FC 双模待确认；机箱↔单板适配边 151 条见 modeling/Ruijie_交换机硬件中间模型_v0.2.json",
        "vendor": "锐捷",
        "count": len(mb.get("manual_boards") or []),
        "manual_boards": mb.get("manual_boards") or [],
    }
    board_path = RP / "device_board_library.yaml"
    board_path.write_text(yaml.safe_dump(board_doc, allow_unicode=True, sort_keys=False, default_flow_style=False), encoding="utf-8")

    # 归档原始交付资料
    md = RP / "modeling"
    md.mkdir(parents=True, exist_ok=True)
    copies = [
        (H3C_DIR / "H3C_交换机端口模板_v0.2.json", "H3C_交换机端口模板_v0.2.json"),
        (H3C_DIR / "H3C_型号命名逐段解析_v0.2.json", "H3C_型号命名逐段解析_v0.2.json"),
        (H3C_DIR / "H3C_交换机模型_v0.2_含模板映射.json", "H3C_交换机模型_v0.2_含模板映射.json"),
        (H3C_DIR / "H3C_模板归并校验报告_v0.2.json", "H3C_模板归并校验报告_v0.2.json"),
        (RJ_DIR / "Ruijie_交换机硬件中间模型_v0.2.json", "Ruijie_交换机硬件中间模型_v0.2.json"),
        (RJ_DIR / "Ruijie_设备型号库增量候选_v0.2_未评审.yaml", "Ruijie_设备型号库增量候选_v0.2_未评审.yaml"),
        (RJ_DIR / "Ruijie_board_library_manual_boards_v0.2.yaml", "Ruijie_board_library_manual_boards_v0.2.yaml"),
        (RJ_DIR / "Ruijie_建模统计摘要_v0.2.json", "Ruijie_建模统计摘要_v0.2.json"),
        (RJ_DIR / "板卡库补全校验.json", "板卡库补全校验.json"),
    ]
    for src, name in copies:
        if src.exists():
            shutil.copy2(src, md / name)

    rj_summary = json.loads((RJ_DIR / "Ruijie_建模统计摘要_v0.2.json").read_text(encoding="utf-8"))
    h3c_report = json.loads((H3C_DIR / "H3C_模板归并校验报告_v0.2.json").read_text(encoding="utf-8"))
    summary_doc = {
        "updated_at": "2026-12-25",
        "h3c": {
            "delivery": "H3C型号命名与模板归并交付_v0.2_2026-12-25",
            "hosts_total": h3c_report.get("hosts_total"),
            "modeled_hosts": h3c_report.get("models_with_template"),
            "pending_hosts": h3c_report.get("models_without_template"),
            "shared_templates": h3c_report.get("templates"),
            "naming_rules": h3c_report.get("naming_rule_count"),
            "imported_into_spec_library": len(h3c_new),
            "duplicates_skipped": h3c_dup,
            "boards_metadata": len([x for x in h3c_models if x.get("kind") == "board"]),
            "modules_metadata": len([x for x in h3c_models if x.get("kind") == "module"]),
        },
        "ruijie": {
            "delivery": "锐捷交换机硬件建模交付_v0.2_2026-12-25",
            "hosts_total": rj_summary.get("hosts"),
            "fixed_hosts_imported": len(rj_new),
            "modular_hosts_not_in_static_lib": rj_summary.get("modular_hosts"),
            "host_board_edges": rj_summary.get("host_board_edges"),
            "boards_total": rj_summary.get("boards"),
            "boards_in_board_library": len(mb.get("manual_boards") or []),
            "modules_metadata": rj_summary.get("modules"),
            "duplicates_skipped": rj_dup,
            "source_manuals": rj_summary.get("source_manuals"),
        },
    }
    (RP / "modeling_summary.yaml").write_text(
        yaml.safe_dump(summary_doc, allow_unicode=True, sort_keys=False, default_flow_style=False), encoding="utf-8"
    )

    # 同步 rulepack.yaml 清单哈希
    rp_path = RP / "rulepack.yaml"
    rp = yaml.safe_load(rp_path.read_text(encoding="utf-8")) or {}
    files = dict(rp.get("files") or {})

    def _put(rel: str, role: str):
        p = RP / rel
        if p.exists():
            files[rel] = {"sha256": _sha(p), "bytes": p.stat().st_size, "role": role}

    _put("device_spec_library.yaml", "rule_library")
    _put("device_board_library.yaml", "rule_library")
    _put("modeling_summary.yaml", "rule_library")
    for _src, name in copies:
        _put(f"modeling/{name}", "modeling_asset")
    rp["files"] = dict(sorted(files.items()))
    counts = dict(rp.get("counts") or {})
    counts["libraries"] = 10  # 原 8 + device_board_library + modeling_summary
    counts["modeling_files"] = len([k for k in rp["files"] if k.startswith("modeling/")])
    counts["total"] = len(rp["files"])
    rp["counts"] = counts
    rp_path.write_text(yaml.safe_dump(rp, allow_unicode=True, sort_keys=False, default_flow_style=False), encoding="utf-8")

    print(json.dumps({
        "h3c_added": len(h3c_new), "h3c_skipped_dup": h3c_dup,
        "ruijie_added": len(rj_new), "ruijie_skipped_dup": rj_dup,
        "total_models_now": len(existing.get("models") or []) + len(h3c_new) + len(rj_new),
        "boards": len(mb.get("manual_boards") or []),
        "rulepack_files": len(rp["files"]),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
