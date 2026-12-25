# -*- coding: utf-8 -*-
"""LibreOffice headless 重算服务（可选能力，不依赖、不改变原始产出图纸）。

- 查找本机 soffice（环境变量 DESIGN_AGENT_SOFFICE / LIBREOFFICE_PATH → PATH → 用户目录 → Program Files）
- recalc_workbook(src, out_path): 复制到临时目录 → soffice --headless --convert-to xlsx → 另存重算副本
  （副本里公式带 LibreOffice 计算后的缓存值，原始 openpyxl 产出文件保持不变）
- summarize_recalc(recalc_path, orig_path): 统计公式/已计算值数量与样例行，供 API/试点报告使用

Windows 下优先使用 soffice.com（控制台入口，便于拿到 stdout/退出码）；所有调用使用独立
UserInstallation profile（临时目录），避免与用户正在运行的 LibreOffice 抢锁。
"""
import os
import shutil
import subprocess
import tempfile
import time
from datetime import date, datetime
from pathlib import Path
from typing import Optional

import openpyxl
from openpyxl.worksheet.formula import ArrayFormula

KEY_SHEETS = ["引用表", "机柜正视图", "布线表", "耗材表", "带内管理交换机端口表", "风冷舱功耗表"]
_SAMPLE_COORDS = {
    "引用表": ["E3", "F3", "E4", "F4"],
    "机柜正视图": ["C6", "G6", "K19", "C14"],
    "布线表": ["A5", "E5", "F5", "G5", "I5", "V5", "Y5", "Z5"],
    "耗材表": ["E3", "E4", "E15", "E100"],
    "带内管理交换机端口表": [],
    "风冷舱功耗表": ["G4", "H4"],
}


def _exists(p) -> bool:
    return bool(p) and Path(p).is_file()


def find_soffice() -> Optional[str]:
    """返回可用的 soffice(.com/.exe) 路径；找不到返回 None。"""
    envs = [os.environ.get("DESIGN_AGENT_SOFFICE"), os.environ.get("LIBREOFFICE_PATH")]
    for raw in envs:
        if raw and _exists(raw):
            return str(Path(raw))
    names = ["soffice.com", "soffice.exe", "soffice"] if os.name == "nt" else ["soffice", "libreoffice"]
    for n in names:
        w = shutil.which(n)
        if w:
            return w
    candidates = []
    home = Path.home()
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA") or str(home / "AppData" / "Local")
        candidates += [
            Path(local) / "Programs" / "LibreOffice" / "program" / "soffice.com",
            Path(local) / "Programs" / "LibreOffice" / "program" / "soffice.exe",
            Path(r"C:\Program Files\LibreOffice\program\soffice.com"),
            Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
            Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.com"),
            Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
        ]
    else:
        candidates += [Path("/usr/bin/soffice"), Path("/usr/lib/libreoffice/program/soffice"),
                       Path("/opt/libreoffice/program/soffice")]
    for c in candidates:
        if c.is_file():
            return str(c)
    return None


def soffice_info() -> dict:
    path = find_soffice()
    info = {
        "available": bool(path), "soffice": path, "version": None,
        "role": "headless 公式重算 / PDF 导出 / 格式转换（只生成重算副本，不改原始图纸）",
        "install_note": None if path else "未找到 soffice；可设 DESIGN_AGENT_SOFFICE 或安装 LibreOffice",
    }
    if not path:
        return info
    try:
        t0 = time.time()
        proc = subprocess.run(
            [path, "--headless", "--norestore", "--nolockcheck", "--nodefault",
             "--nofirststartwizard", "--version"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        line = (proc.stdout or proc.stderr or "").strip().splitlines()
        info["version"] = line[0].strip() if line else None
        info["version_seconds"] = round(time.time() - t0, 2)
    except Exception as e:
        info["version_error"] = str(e)[:300]
    return info


def _profile_uri(directory: Path) -> str:
    # file:///C:/Users/... 形式（Windows 盘符前补 /）
    p = directory.resolve().as_posix()
    if not p.startswith("/"):
        p = "/" + p
    return "file://" + p


def _xlsx_filter() -> str:
    return "xlsx:Calc MS Excel 2007 XML"


def recalc_workbook(src: Path | str, out_path: Optional[Path | str] = None,
                    timeout: int = 240) -> dict:
    """用 LibreOffice headless 打开 src 并另存重算副本；返回运行信息（含 ok / elapsed / error）。"""
    src = Path(src)
    if not src.is_file():
        return {"ok": False, "error": f"源文件不存在：{src}"}
    soffice = find_soffice()
    if not soffice:
        return {"ok": False, "error": "未找到 LibreOffice soffice（可设 DESIGN_AGENT_SOFFICE）", "available": False}
    if out_path is None:
        out_path = src.parent / "recalc" / f"{src.stem}.recalc.xlsx"
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="lo_recalc_"))
    in_dir = tmp / "in"
    out_dir = tmp / "out"
    profile = tmp / "profile"
    in_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_in = in_dir / "workbook.xlsx"
    shutil.copy2(src, safe_in)
    cmd = [
        soffice, "--headless", "--norestore", "--nolockcheck", "--nodefault",
        "--nofirststartwizard", f"-env:UserInstallation={_profile_uri(profile)}",
        "--convert-to", _xlsx_filter(), "--outdir", str(out_dir), str(safe_in),
    ]
    t0 = time.time()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout)
        elapsed = round(time.time() - t0, 2)
        converted = out_dir / "workbook.xlsx"
        if not converted.exists():
            return {
                "ok": False, "error": f"LibreOffice 未生成输出（rc={proc.returncode}）",
                "stdout": (proc.stdout or "")[-500:], "stderr": (proc.stderr or "")[-1000:],
                "elapsed_seconds": elapsed, "soffice": soffice,
            }
        # 用唯一临时文件再替换，避免 Windows 下目标被占用时半写
        tmp_out = out_path.with_name(out_path.stem + ".tmp.xlsx")
        shutil.copy2(converted, tmp_out)
        os.replace(tmp_out, out_path)
        return {
            "ok": True, "soffice": soffice, "elapsed_seconds": elapsed,
            "output_path": str(out_path), "output_size": out_path.stat().st_size,
            "input_size": src.stat().st_size,
            "stdout": (proc.stdout or "").strip()[-300:],
            "stderr": (proc.stderr or "").strip()[-300:],
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"LibreOffice 重算超时（>{timeout}s）", "soffice": soffice}
    except Exception as e:
        return {"ok": False, "error": f"LibreOffice 重算失败：{e}", "soffice": soffice}
    finally:
        try:
            shutil.rmtree(tmp, ignore_errors=True)
        except Exception:
            pass


def _fmt_val(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        if isinstance(v, float) and v.is_integer():
            return int(v)
        return round(v, 6) if isinstance(v, float) else v
    if isinstance(v, (datetime, date)):
        return v.isoformat(sep=" ", timespec="seconds")
    s = str(v)
    return s if len(s) <= 160 else s[:160] + "…"


def summarize_recalc(recalc_path: Path | str, max_samples_per_sheet: int = 8) -> dict:
    """读取重算副本，统计公式/缓存值数量与样例（只读，不改文件）。"""
    recalc_path = Path(recalc_path)
    if not recalc_path.is_file():
        return {"ok": False, "error": f"重算副本不存在：{recalc_path}"}
    t0 = time.time()
    wb_f = openpyxl.load_workbook(recalc_path, data_only=False)
    wb_v = openpyxl.load_workbook(recalc_path, data_only=True)
    total_formula = 0
    total_cached = 0
    total_empty = 0
    by_sheet = {}
    samples = []
    for ws_f in wb_f.worksheets:
        ws_v = wb_v[ws_f.title]
        f_count = 0
        v_count = 0
        e_count = 0
        max_r = min(ws_f.max_row, 600) if ws_f.title != "EU" else min(ws_f.max_row, 80)
        max_c = min(ws_f.max_column, 60) if ws_f.title != "EU" else 60
        coords = []
        for r in range(1, max_r + 1):
            for c in range(1, max_c + 1):
                v = ws_f.cell(r, c).value
                isf = isinstance(v, ArrayFormula) or (isinstance(v, str) and v.startswith("="))
                if not isf:
                    continue
                f_count += 1
                cv = ws_v.cell(r, c).value
                if cv is None:
                    e_count += 1
                else:
                    v_count += 1
                coords.append((r, c, cv))
        if f_count:
            by_sheet[ws_f.title] = {"formulas": f_count, "computed": v_count, "empty": e_count}
            total_formula += f_count
            total_cached += v_count
            total_empty += e_count
            picked = []
            for coord in _SAMPLE_COORDS.get(ws_f.title, []):
                try:
                    rr = int("".join(ch for ch in coord if ch.isdigit()))
                    cc = openpyxl.utils.column_index_from_string("".join(ch for ch in coord if ch.isalpha()))
                    cv = ws_v.cell(rr, cc).value
                    fv = ws_f.cell(rr, cc).value
                    picked.append({
                        "coord": coord,
                        "formula": (fv.text if isinstance(fv, ArrayFormula) else str(fv))[:100],
                        "value": _fmt_val(cv),
                    })
                except Exception:
                    pass
            if ws_f.title == "耗材表":
                # 耗材表固定坐标多为 0，改为抓取有非零重算值的前几行，直观看出耗材统计是否算对
                picked = []
                for r, c, cv in coords:
                    if c == 5 and cv not in (None, "", 0) and len(picked) < 6:
                        picked.append({
                            "coord": f"{openpyxl.utils.get_column_letter(c)}{r}",
                            "formula": None,
                            "value": _fmt_val(cv),
                        })
            elif not picked and coords:
                for r, c, cv in coords[:max_samples_per_sheet]:
                    picked.append({
                        "coord": f"{openpyxl.utils.get_column_letter(c)}{r}",
                        "formula": None,
                        "value": _fmt_val(cv),
                    })
            samples.extend([{"sheet": ws_f.title, **x} for x in picked[:max_samples_per_sheet]])
    wb_f.close()
    wb_v.close()
    return {
        "ok": True, "file": str(recalc_path), "size": recalc_path.stat().st_size,
        "formula_cells_scanned": total_formula, "computed_nonempty": total_cached,
        "computed_empty": total_empty, "by_sheet": by_sheet,
        "samples": samples, "summarize_seconds": round(time.time() - t0, 2),
    }
